import json
import os
import time
from pathlib import Path
from threading import BoundedSemaphore

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from .auth import user_id
from .db import database, insert, now

router = APIRouter(prefix="/api")
catalog = json.loads(Path(__file__).with_name("tool_catalog.json").read_text("utf8"))
public_tools = [
    {k: v for k, v in item.items() if k != "systemPrompt"} for item in catalog["tools"]
]
slots = BoundedSemaphore(max(1, int(os.getenv("OPENROUTER_MAX_CONCURRENCY", "1"))))


def status():
    return {
        "configured": bool(os.getenv("OPENROUTER_API_KEY")),
        "model": os.getenv("OPENROUTER_MODEL", "openrouter/free"),
    }


router.get("/ai/status")(status)


def deltas(messages):
    if not status()["configured"]:
        raise RuntimeError("OpenRouter is not configured")
    headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]}
    payload = {
        "model": status()["model"],
        "messages": messages,
        "stream": True,
        "max_tokens": int(os.getenv("AGENT_MAX_TOKENS", "16384")),
    }
    with slots, httpx.Client(timeout=httpx.Timeout(180, connect=15)) as client:
        for attempt in range(4):
            with client.stream(
                "POST",
                "https://openrouter.ai/api/v1/chat/completions",
                json=payload,
                headers=headers,
            ) as res:
                if res.status_code in (429, 529) and attempt < 3:
                    time.sleep(2**attempt)
                    continue
                if res.is_error:
                    raise RuntimeError(
                        f"Model provider returned HTTP {res.status_code}"
                    )
                for line in res.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        return
                    if raw:
                        chunk = json.loads(raw)
                        if chunk.get("error"):
                            raise RuntimeError(
                                "The model provider interrupted the response"
                            )
                        for choice in chunk.get("choices", []):
                            text = choice.get("delta", {}).get("content")
                            if text:
                                yield text
                return


def frame(payload):
    return "data: " + json.dumps(jsonable_encoder(payload), ensure_ascii=False) + "\n\n"


def reply(messages, save=None):
    def stream():
        try:
            parts = []
            for delta in deltas(messages):
                parts.append(delta)
                yield frame({"delta": delta})
            content = "".join(parts)
            if not content.strip():
                raise RuntimeError("The model returned an empty response")
            yield frame(
                {"done": True, **(save(content) if save else {"content": content})}
            )
        except Exception as exc:
            yield frame(
                {
                    "error": str(exc)
                    if isinstance(exc, RuntimeError)
                    else "Unable to complete the response"
                }
            )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/ai-tools")
def tools(uid=Depends(user_id)):
    return {"tools": public_tools, "categories": catalog["categories"]}


@router.post("/ai-tools/run")
def run_tool(data: dict, uid=Depends(user_id)):
    tool = next((t for t in catalog["tools"] if t["id"] == data.get("tool")), None)
    if not tool:
        raise HTTPException(400, "Unknown tool")
    messages = [
        {"role": m["role"], "content": str(m["content"])[:20000]}
        for m in data.get("messages", [])[-60:]
        if isinstance(m, dict)
        and m.get("role") in ("user", "assistant")
        and m.get("content")
    ]
    if not messages:
        raise HTTPException(400, "A message is required")
    return reply([{"role": "system", "content": tool["systemPrompt"]}, *messages])


def conversation(conn, cid, uid):
    row = conn.execute(
        'SELECT * FROM "Conversation" WHERE id=%s AND "userId"=%s', (cid, uid)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Conversation not found")
    return row


@router.get("/chat/conversations")
def conversations(uid=Depends(user_id)):
    with database() as conn:
        rows = conn.execute(
            'SELECT c.*, (SELECT count(*) FROM "ChatMessage" WHERE "conversationId"=c.id) AS "messageCount" FROM "Conversation" c WHERE "userId"=%s ORDER BY "updatedAt" DESC LIMIT 100',
            (uid,),
        ).fetchall()
        return {"conversations": rows}


@router.post("/chat/conversations", status_code=201)
def create(data: dict, uid=Depends(user_id)):
    with database() as conn:
        return {
            "conversation": insert(
                conn,
                "Conversation",
                userId=uid,
                title=str(data.get("title") or "New conversation")[:80],
                updatedAt=now(),
            )
        }


@router.get("/chat/conversations/{cid}")
def get(cid: str, uid=Depends(user_id)):
    with database() as conn:
        row = conversation(conn, cid, uid)
        messages = conn.execute(
            'SELECT * FROM "ChatMessage" WHERE "conversationId"=%s ORDER BY "createdAt",id',
            (cid,),
        ).fetchall()
        return {"conversation": row, "messages": messages}


@router.patch("/chat/conversations/{cid}")
def rename(cid: str, data: dict, uid=Depends(user_id)):
    title = str(data.get("title", "")).strip()[:80]
    if not title:
        raise HTTPException(400, "Title required")
    with database() as conn:
        conversation(conn, cid, uid)
        return {
            "conversation": conn.execute(
                'UPDATE "Conversation" SET title=%s,"updatedAt"=now() WHERE id=%s RETURNING *',
                (title, cid),
            ).fetchone()
        }


@router.delete("/chat/conversations/{cid}")
def remove(cid: str, uid=Depends(user_id)):
    with database() as conn:
        conversation(conn, cid, uid)
        conn.execute('DELETE FROM "Conversation" WHERE id=%s', (cid,))
    return {"ok": True}


@router.post("/chat/conversations/{cid}/messages")
def send(cid: str, data: dict, uid=Depends(user_id)):
    content = str(data.get("content", "")).strip()
    if not 0 < len(content) <= 20000:
        raise HTTPException(400, "Message must contain 1 to 20000 characters")
    with database() as conn:
        row = conversation(conn, cid, uid)
        insert(conn, "ChatMessage", conversationId=cid, role="user", content=content)
        conn.execute(
            'UPDATE "Conversation" SET title=%s,"updatedAt"=now() WHERE id=%s',
            (content[:70] if row["title"] == "New conversation" else row["title"], cid),
        )
        history = conn.execute(
            'SELECT role,content FROM "ChatMessage" WHERE "conversationId"=%s ORDER BY "createdAt" DESC,id DESC LIMIT 60',
            (cid,),
        ).fetchall()

    def save(answer):
        with database() as conn:
            message = insert(
                conn,
                "ChatMessage",
                conversationId=cid,
                role="assistant",
                content=answer,
            )
            conn.execute(
                'UPDATE "Conversation" SET "updatedAt"=now() WHERE id=%s', (cid,)
            )
            return {"message": message}

    return reply(
        [
            {
                "role": "system",
                "content": "You are DevForge, a software engineering assistant.",
            },
            *reversed(history),
        ],
        save,
    )
