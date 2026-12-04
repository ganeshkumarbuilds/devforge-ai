import io
import json
import zipfile
from pathlib import PurePosixPath

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from psycopg.types.json import Jsonb

from . import workflow
from .ai import deltas, parse_json_payload, status, user_default_model
from .artifacts import attachment, pdf
from .auth import user_id
from .db import database, insert, now, owned

router = APIRouter(prefix="/api/reviews")
LIMIT = 5 * 1024 * 1024


def analyze(rid, files, model=None):
    try:
        result = "".join(
            deltas(
                [
                    {
                        "role": "system",
                        "content": (
                            "Perform a thorough defensive security, correctness, performance, and maintainability source review. "
                            "Return ONLY one valid JSON object (no markdown fences) with keys: "
                            '"summary" (concise executive summary string), '
                            '"scores" ({"overall": int, "security": int, "correctness": int, "maintainability": int, "performance": int} each 0-100), '
                            '"findings" (array of {"severity": "critical"|"high"|"medium"|"low"|"info", "category": str, "title": str, "file": str, "line": int|null, "description": str, "recommendation": str, "fixedSnippet": str|null}).'
                        ),
                    },
                    {"role": "user", "content": json.dumps(files)[:120000]},
                ],
                model=model,
            )
        ).strip()
        data = parse_json_payload(result)
        with database() as conn:
            conn.execute(
                'UPDATE "CodeReview" SET status=\'completed\',summary=%s,scores=%s,results=%s,"updatedAt"=now() WHERE id=%s',
                (
                    str(data.get("summary") or "Review completed"),
                    Jsonb(data.get("scores", {})),
                    Jsonb(data.get("findings", [])),
                    rid,
                ),
            )
    except Exception as exc:
        err_msg = (
            str(exc)[:300]
            if isinstance(exc, (RuntimeError, ValueError))
            else "Could not complete review"
        )
        with database() as conn:
            conn.execute(
                'UPDATE "CodeReview" SET status=\'failed\',error=%s,"updatedAt"=now() WHERE id=%s',
                (err_msg, rid),
            )


@router.post("/upload", status_code=202)
def upload(
    tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    name: str = Form("Code review"),
    paths: list[str] = Form(default=[]),
    uid=Depends(user_id),
):
    entries = []
    total = 0
    if len(files) > 200:
        raise HTTPException(413, "Too many files")

    def add(path, content):
        nonlocal total
        total += len(content)
        if total > LIMIT or len(entries) >= 200:
            raise HTTPException(413, "Review source exceeds size limit")
        try:
            entries.append({"path": path, "content": content.decode("utf8")})
        except UnicodeDecodeError:
            pass

    for i, item in enumerate(files):
        raw = item.file.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise HTTPException(413, "File exceeds size limit")
        if (item.filename or "").lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    for info in z.infolist():
                        if info.is_dir():
                            continue
                        if info.file_size > LIMIT - total:
                            raise HTTPException(
                                413, "Archive exceeds review size limit"
                            )
                        add(info.filename, z.read(info))
            except zipfile.BadZipFile:
                raise HTTPException(400, "Invalid ZIP")
        else:
            add(paths[i] if i < len(paths) else item.filename or "source", raw)
    if not entries:
        raise HTTPException(400, "No text source files found")
    metadata = [
        {
            "path": f["path"],
            "language": PurePosixPath(f["path"]).suffix.lstrip("."),
            "size": len(f["content"]),
        }
        for f in entries
    ]
    chosen_model = user_default_model(uid)
    with database() as conn:
        row = insert(
            conn,
            "CodeReview",
            userId=uid,
            name=name[:120],
            status="processing",
            files=Jsonb(metadata),
            updatedAt=now(),
        )
    tasks.add_task(analyze, row["id"], entries, chosen_model)
    return {"review": {**row, "fileCount": len(entries)}}


@router.post("/project/{pid}", status_code=202)
def audit_project(pid: str, tasks: BackgroundTasks, uid=Depends(user_id)):
    if not status()["configured"]:
        raise HTTPException(503, "OpenRouter is not configured")
    with database() as conn:
        p = owned(conn, pid, uid)
        files = workflow.source(conn, pid)
        if not files:
            raise HTTPException(409, "Project has no files to audit yet")
        entries = [{"path": f["path"], "content": f["content"]} for f in files[:200]]
        metadata = [
            {
                "path": f["path"],
                "language": f["language"] or PurePosixPath(f["path"]).suffix.lstrip("."),
                "size": len(f["content"]),
            }
            for f in entries
        ]
        chosen_model = user_default_model(uid)
        row = insert(
            conn,
            "CodeReview",
            userId=uid,
            name=f"{p['title']} — Security & Quality Audit"[:120],
            status="processing",
            files=Jsonb(metadata),
            updatedAt=now(),
        )
    tasks.add_task(analyze, row["id"], entries, chosen_model)
    return {"review": {**row, "fileCount": len(entries)}}


@router.get("")
def reviews(uid=Depends(user_id)):
    with database() as conn:
        rows = conn.execute(
            'SELECT *,jsonb_array_length(files) AS "fileCount" FROM "CodeReview" WHERE "userId"=%s ORDER BY "createdAt" DESC',
            (uid,),
        ).fetchall()
    return {"reviews": rows}


@router.get("/{rid}")
def review(rid: str, uid=Depends(user_id)):
    with database() as conn:
        row = conn.execute(
            'SELECT *,jsonb_array_length(files) AS "fileCount" FROM "CodeReview" WHERE id=%s AND "userId"=%s',
            (rid, uid),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Review not found")
    return {"review": row}


@router.get("/{rid}/export/pdf")
def export(rid: str, uid=Depends(user_id)):
    row = review(rid, uid)["review"]
    lines = [row["name"], "=" * min(60, len(row["name"]))]
    if row.get("summary"):
        lines.extend(["", "Summary", row["summary"]])
    if isinstance(row.get("scores"), dict) and row["scores"]:
        lines.extend(["", "Scores"])
        for k, v in row["scores"].items():
            lines.append(f"- {k.title()}: {v}/100")
    findings = row.get("results") or []
    if findings:
        lines.extend(["", f"Findings ({len(findings)})"])
        for idx, item in enumerate(findings, 1):
            sev = str(item.get("severity") or "info").upper()
            loc = f" ({item['file']}{':' + str(item['line']) if item.get('line') else ''})" if item.get("file") else ""
            lines.append(f"{idx}. [{sev}] {item.get('title') or 'Finding'}{loc}")
            if item.get("description"):
                lines.append(f"   {item['description']}")
            if item.get("recommendation"):
                lines.append(f"   Fix: {item['recommendation']}")
    return attachment(
        pdf("\n".join(lines)),
        "code-review.pdf",
        "application/pdf",
    )


@router.delete("/{rid}")
def remove(rid: str, uid=Depends(user_id)):
    with database() as conn:
        if not conn.execute(
            'DELETE FROM "CodeReview" WHERE id=%s AND "userId"=%s', (rid, uid)
        ).rowcount:
            raise HTTPException(404, "Review not found")
    return {"ok": True}
