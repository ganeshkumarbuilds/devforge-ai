import json
import os
import time
from contextlib import nullcontext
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
slots = BoundedSemaphore(max(1, int(os.getenv("OPENROUTER_MAX_CONCURRENCY", "2"))))

client_pool = None


def model_client():
    return httpx.Client(timeout=httpx.Timeout(180, connect=12), limits=httpx.Limits(
        max_connections=12, max_keepalive_connections=6, keepalive_expiry=45
    ))


CURATED_MODELS = [
    {
        "id": "openrouter/free",
        "name": "OpenRouter Free Router",
        "provider": "OpenRouter",
        "tier": "free",
        "bestFor": "Zero-cost prototyping & general tasks",
    },
    {
        "id": "deepseek/deepseek-chat-v3-0324",
        "name": "DeepSeek V3",
        "provider": "DeepSeek",
        "tier": "balanced",
        "bestFor": "Full-stack code generation & architecture",
    },
    {
        "id": "qwen/qwen-2.5-coder-32b-instruct",
        "name": "Qwen 2.5 Coder 32B",
        "provider": "Qwen",
        "tier": "coding",
        "bestFor": "Backend, SQL schemas & test suites",
    },
    {
        "id": "anthropic/claude-3.7-sonnet",
        "name": "Claude 3.7 Sonnet",
        "provider": "Anthropic",
        "tier": "flagship",
        "bestFor": "Complex reasoning, refactoring & security audits",
    },
    {
        "id": "openai/gpt-4o",
        "name": "GPT-4o",
        "provider": "OpenAI",
        "tier": "flagship",
        "bestFor": "Product specs, UI design & API contracts",
    },
    {
        "id": "google/gemini-2.5-pro-preview",
        "name": "Gemini 2.5 Pro",
        "provider": "Google",
        "tier": "flagship",
        "bestFor": "Large-context multi-file codebase analysis",
    },
    {
        "id": "meta-llama/llama-3.3-70b-instruct",
        "name": "Llama 3.3 70B",
        "provider": "Meta",
        "tier": "balanced",
        "bestFor": "Fast documentation, commit messages & chat",
    },
]


def status():
    return {
        "configured": bool(os.getenv("OPENROUTER_API_KEY")),
        "model": os.getenv("OPENROUTER_MODEL", "openrouter/free"),
    }


router.get("/ai/status")(status)


@router.get("/ai/models")
def list_models():
    default_model = status()["model"]
    models = list(CURATED_MODELS)
    if default_model and not any(m["id"] == default_model for m in models):
        models.insert(
            0,
            {
                "id": default_model,
                "name": default_model,
                "provider": "Configured Default",
                "tier": "default",
                "bestFor": "Server environment default model",
            },
        )
    return {
        "configured": status()["configured"],
        "defaultModel": default_model,
        "models": models,
    }


def user_default_model(uid, override=None):
    if isinstance(override, str) and override.strip():
        return override.strip()[:120]
    with database() as conn:
        row = conn.execute('SELECT settings FROM "User" WHERE id=%s', (uid,)).fetchone()
    model = ((row or {}).get("settings") or {}).get("defaultModel")
    if isinstance(model, str) and model.strip():
        return model.strip()[:120]
    return status()["model"]


def parse_json_payload(raw):
    decoder = json.JSONDecoder()
    text = raw.strip().lstrip("\ufeff")
    if text.startswith("```"):
        text = text.partition("\n")[2].rsplit("```", 1)[0].strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        if start < 0:
            raise ValueError("Model response did not contain a JSON object")
        try:
            parsed, _ = decoder.raw_decode(text[start:])
            return parsed
        except json.JSONDecodeError as exc:
            raise ValueError("Model response contained invalid JSON") from exc


class InterruptedGeneration(RuntimeError):
    """A partial agent response must be discarded before retrying."""


def deltas(messages, model=None, json_mode=False, *, token_limit=None):
    try:
        yield from _stream(messages, model, json_mode, token_limit)
    except (httpx.TransportError, json.JSONDecodeError) as exc:
        raise InterruptedGeneration("Model stream interrupted or timed out") from exc


def _stream(messages, model, json_mode, token_limit):
    if not status()["configured"]:
        raise RuntimeError("OpenRouter is not configured")
    headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]}
    payload = {
        "model": (model or status()["model"]).strip(),
        "messages": messages,
        "stream": True,
        "max_tokens": int(os.getenv("AGENT_MAX_TOKENS", "16384")),
    }
    if token_limit:
        payload["max_tokens"] = min(token_limit, payload["max_tokens"])
        payload["reasoning"] = {"enabled": False}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    with slots, (nullcontext(client_pool) if client_pool is not None else model_client()) as client:
        started = time.monotonic()
        for attempt in range(3):
            with client.stream(
                "POST",
                "https://openrouter.ai/api/v1/chat/completions",
                json=payload,
                headers=headers,
            ) as res:
                if res.status_code in (429, 500, 502, 503, 504, 529) and attempt < 1:
                    time.sleep(2**attempt)
                    continue
                # Some providers require reasoning or lack structured output support.
                if res.status_code in (400, 404, 422) and (json_mode or "reasoning" in payload) and attempt < 2:
                    payload.pop("reasoning", None)
                    payload.pop("response_format", None)
                    json_mode = False
                    continue
                if token_limit and res.status_code in (404, 429, 500, 502, 503, 504, 529):
                    raise InterruptedGeneration(f"Provider unavailable (HTTP {res.status_code})")
                if res.is_error:
                    raise RuntimeError(
                        f"Model provider returned HTTP {res.status_code}"
                    )
                finished = False
                for line in res.iter_lines():
                    if token_limit and time.monotonic() - started > 300:
                        raise InterruptedGeneration("Agent stream exceeded five minutes")
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        return
                    if raw:
                        chunk = json.loads(raw)
                        if chunk.get("error"):
                            raise InterruptedGeneration(
                                "The model provider interrupted the response"
                            )
                        for choice in chunk.get("choices", []):
                            if choice.get("finish_reason") == "stop":
                                finished = True
                            if choice.get("finish_reason") == "length":
                                raise InterruptedGeneration("Model reached its output limit")
                            text = (choice.get("delta") or {}).get("content")
                            if text:
                                yield text
                if not finished:
                    raise InterruptedGeneration("The provider closed the stream before completion")
                return


def frame(payload):
    return "data: " + json.dumps(jsonable_encoder(payload), ensure_ascii=False) + "\n\n"


def reply(messages, save=None, model=None):
    def stream():
        try:
            parts = []
            for delta in deltas(messages, model=model, token_limit=4096):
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


@router.post("/ai/enhance-prompt")
def enhance_prompt(data: dict, uid=Depends(user_id)):
    prompt = str(data.get("prompt", "")).strip()
    if len(prompt) < 5:
        raise HTTPException(400, "Enter at least 5 characters to generate a blueprint")
    if len(prompt) > 8000:
        raise HTTPException(400, "Prompt exceeds 8000 characters")
    stack = str(data.get("stack", "")).strip()[:100] or "Auto"
    chosen_model = user_default_model(uid, data.get("model"))
    system = (
        "You are a Principal Software Architect. Expand the user's app idea into a concrete engineering blueprint. "
        "Return ONLY one valid JSON object (no markdown fences) with keys: "
        '"title" (short app name), '
        '"enhancedPrompt" (detailed specification including core user flows, auth, validation, persistence, edge cases, and UI polish, max 2500 chars), '
        '"recommendedStack" (concise stack string, respecting the requested stack unless Auto), '
        '"architecture" ({"frontend": str, "backend": str, "database": str, "auth": str}), '
        '"entities" (array of {"name": str, "fields": [str]}), '
        '"apiEndpoints" (array of {"method": str, "path": str, "purpose": str}), '
        '"acceptanceCriteria" (array of 4-7 concise testable strings).'
    )
    user_payload = json.dumps({"idea": prompt, "requestedStack": stack})
    def build():
        chunks = []
        count = 0
        next_update = 0
        for delta in deltas(
            [{"role": "system", "content": system + " Stay concise. Omit infrastructure that the user does not request."},
             {"role": "user", "content": user_payload}],
            model=chosen_model, json_mode=True, token_limit=3072,
        ):
            chunks.append(delta)
            count += len(delta)
            if count >= next_update:
                yield {"received": count}
                next_update = count + 160
        blueprint = parse_json_payload("".join(chunks))
        if not isinstance(blueprint, dict) or not isinstance(blueprint.get("enhancedPrompt"), str) or not blueprint["enhancedPrompt"].strip():
            raise ValueError("Blueprint missing enhancedPrompt")
        for key in ("title", "recommendedStack"):
            if not isinstance(blueprint.get(key), str):
                blueprint.pop(key, None)
        architecture = blueprint.get("architecture")
        if isinstance(architecture, dict):
            blueprint["architecture"] = {k: str(v) for k, v in architecture.items() if v}
        else:
            blueprint.pop("architecture", None)
        for key in ("entities", "apiEndpoints"):
            items = blueprint.get(key, [])
            if not isinstance(items, list):
                items = []
            blueprint[key] = [
                {k: ([str(f) for f in v] if isinstance(v, list) else []) if k == "fields" else str(v)
                 for k, v in item.items()} for item in items if isinstance(item, dict)
            ]
        yield {"done": True, "blueprint": blueprint, "model": chosen_model}

    if data.get("stream") is True:
        def progress():
            yield frame({"received": 0})
            try:
                for event in build():
                    yield frame(event)
            except (RuntimeError, ValueError) as exc:
                yield frame({"error": str(exc)})
        return StreamingResponse(progress(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
    try:
        for event in build():
            if event.get("done"):
                return {"blueprint": event["blueprint"], "model": chosen_model}
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/ai-tools")
def tools(uid=Depends(user_id)):
    return {"tools": public_tools, "categories": catalog["categories"]}


@router.post("/ai-tools/run")
def run_tool(data: dict, uid=Depends(user_id)):
    tool = next((t for t in catalog["tools"] if t["id"] == data.get("tool")), None)
    if not tool:
        raise HTTPException(400, "Unknown tool")
    if not isinstance(data.get("messages"), list):
        raise HTTPException(400, "Provide a list of messages")
    messages = [
        {"role": m["role"], "content": str(m["content"])[:20000]}
        for m in data.get("messages", [])[-60:]
        if isinstance(m, dict)
        and m.get("role") in ("user", "assistant")
        and m.get("content")
    ]
    if not messages or messages[-1]["role"] != "user" or not messages[-1]["content"].strip():
        raise HTTPException(400, "A message is required")
    messages = recent_context(messages)
    chosen_model = user_default_model(uid, data.get("model"))
    return reply(
        [{"role": "system", "content": tool["systemPrompt"]}, *messages],
        model=chosen_model,
    )


def recent_context(messages, limit=48000):
    """Include complete recent turns up to a bounded prompt size."""
    size = 0
    for index in range(len(messages) - 1, -1, -1):
        size += len(messages[index]["content"])
        if size > limit:
            return messages[index + 1:]
    return messages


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

    chosen_model = user_default_model(uid, data.get("model"))
    return reply(
        [
            {
                "role": "system",
                "content": "You are DevForge, a software engineering assistant.",
            },
            *recent_context(list(reversed(history))),
        ],
        save,
        model=chosen_model,
    )
