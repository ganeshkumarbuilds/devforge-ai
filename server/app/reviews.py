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

from .ai import deltas
from .artifacts import attachment, pdf
from .auth import user_id
from .db import database, insert, now

router = APIRouter(prefix="/api/reviews")
LIMIT = 5 * 1024 * 1024


def analyze(rid, files):
    try:
        result = "".join(
            deltas(
                [
                    {
                        "role": "system",
                        "content": "Perform a defensive source review. Return only JSON with summary, scores and findings. Recommend fixes for correctness, security and maintainability.",
                    },
                    {"role": "user", "content": json.dumps(files)[:120000]},
                ]
            )
        ).strip()
        if result.startswith("```"):
            result = result.partition("\n")[2].rsplit("```", 1)[0]
        data = json.loads(result)
        with database() as conn:
            conn.execute(
                'UPDATE "CodeReview" SET status=\'completed\',summary=%s,scores=%s,results=%s,"updatedAt"=now() WHERE id=%s',
                (
                    str(data["summary"]),
                    Jsonb(data.get("scores", {})),
                    Jsonb(data.get("findings", [])),
                    rid,
                ),
            )
    except Exception:
        with database() as conn:
            conn.execute(
                "UPDATE \"CodeReview\" SET status='failed',error='Could not complete review',\"updatedAt\"=now() WHERE id=%s",
                (rid,),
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
    tasks.add_task(analyze, row["id"], entries)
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
    return attachment(
        pdf(
            row["name"]
            + "\n"
            + (row["summary"] or "")
            + "\n"
            + json.dumps(row["results"], indent=2)
        ),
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
