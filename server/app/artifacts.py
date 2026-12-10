import difflib
import hashlib
import io
import json
import os
import re
import textwrap
import zipfile
from datetime import timedelta
from urllib.parse import quote

import httpx
import jwt
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)
from reportlab.pdfgen.canvas import Canvas

from . import ai, runner, workflow
from .auth import user_id
from .db import database, insert, now, owned
from .projects import idle, report

router = APIRouter(prefix="/api/projects")


def attachment(data, filename, mime):
    return Response(
        data,
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def slug(project):
    return (
        re.sub(r"[^a-z0-9]+", "-", project["title"].lower()).strip("-")[:60]
        or "project"
    )


def archive(files, project=None):
    output = io.BytesIO()
    seen = set()
    root = slug(project) + "/" if project else ""
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for f in files:
            path = runner.source_path(f["path"])
            if path in seen:
                raise HTTPException(409, "Duplicate archive path")
            seen.add(path)
            z.writestr(root + path, f["content"].encode())
    if not seen:
        raise HTTPException(404, "No generated files yet")
    if project:
        manifest = {
            "format": "devforge-project-handoff/v1",
            "project": {"title": project["title"], "stack": project["stack"]},
            "validated": bool(project["validated"]),
            "files": [
                {"path": f["path"], "sha256": hashlib.sha256(f["content"].encode()).hexdigest()}
                for f in files
            ],
        }
        with zipfile.ZipFile(output, "a", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr(root + "DEVFORGE_MANIFEST.json", json.dumps(manifest, indent=2))
    return output.getvalue()


def pdf(text):
    output = io.BytesIO()
    page = Canvas(output)
    y = 790
    safe_text = (text or "").encode("latin-1", "replace").decode("latin-1")
    for line in safe_text.splitlines():
        for part in textwrap.wrap(line, 90) or [""]:
            if y < 50:
                page.showPage()
                y = 790
            page.drawString(45, y, part)
            y -= 14
    page.save()
    return output.getvalue()


@router.get("/{pid}/download")
def download(pid: str, uid=Depends(user_id)):
    with database() as conn:
        p = owned(conn, pid, uid, True)
        idle(p)
        if (
            not p["validated"]
            and os.getenv("VALIDATION_ALLOW_UNVALIDATED_DOWNLOAD", "false").lower()
            != "true"
        ):
            from fastapi.encoders import jsonable_encoder

            raise HTTPException(
                409,
                {
                    "error": "Run validation before exporting source",
                    "details": {
                        "kind": "validation",
                        "report": jsonable_encoder(report(conn, p)),
                    },
                },
            )
        data = archive(workflow.source(conn, pid), p)
        insert(conn, "Download", projectId=pid, userId=uid, kind="zip", size=len(data))
    response = attachment(data, slug(p) + ".zip", "application/zip")
    response.headers["X-Archive-SHA256"] = hashlib.sha256(data).hexdigest()
    return response


@router.get("/{pid}/export/{kind}")
def export(pid: str, kind: str, format: str = "markdown", uid=Depends(user_id)):
    with database() as conn:
        p = owned(conn, pid, uid)
        files = workflow.source(conn, pid)
        if kind == "deployment":
            return attachment(
                archive(deploy_files(files)),
                slug(p) + "-deployment.zip",
                "application/zip",
            )
        if kind == "logs":
            logs = conn.execute(
                'SELECT * FROM "BuildLog" WHERE "projectId"=%s ORDER BY "createdAt"',
                (pid,),
            ).fetchall()
            text = "\n".join(
                f"{r['createdAt']} [{r['source']}] {r['message']}" for r in logs
            )
        elif kind == "docs":
            text = next(
                (f["content"] for f in files if f["path"].lower() == "readme.md"),
                p["description"],
            )
            text += "\n\n## Project files\n" + "\n".join(f["path"] for f in files)
        else:
            raise HTTPException(404, "Unknown export type")
    if format == "pdf":
        return attachment(pdf(text), slug(p) + "-" + kind + ".pdf", "application/pdf")
    return attachment(text, slug(p) + "-" + kind + ".md", "text/markdown")


def deploy_files(files):
    return [
        f
        for f in files
        if f["path"].split("/")[-1].lower()
        in (
            "dockerfile",
            "compose.yml",
            "compose.yaml",
            "docker-compose.yml",
            ".dockerignore",
            ".env.example",
            "render.yaml",
            "nixpacks.toml",
            "vercel.json",
            "netlify.toml",
            "deployment.md",
        )
        or f["path"].startswith((".github/workflows/", "nginx/", "scripts/"))
    ]


@router.get("/{pid}/deployment")
def deployment(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
        files = deploy_files(workflow.source(conn, pid))
    return {
        "files": files,
        "summary": f"{len(files)} deployment files in generated source",
        "analysis": {},
    }


def version(conn, pid, vid):
    row = conn.execute(
        'SELECT * FROM "ProjectVersion" WHERE id=%s AND "projectId"=%s', (vid, pid)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Version not found")
    row.update(fileCount=len(row["files"] or []), logCount=len(row["logs"] or []))
    return row


@router.get("/{pid}/versions")
def versions(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
        rows = conn.execute(
            'SELECT id,number,version,prompt,model,summary,status,notes,"createdAt","updatedAt",jsonb_array_length(coalesce(files,\'[]\')) AS "fileCount",jsonb_array_length(coalesce(logs,\'[]\')) AS "logCount" FROM "ProjectVersion" WHERE "projectId"=%s ORDER BY number DESC',
            (pid,),
        ).fetchall()
        return {"versions": rows}


@router.post("/{pid}/versions", status_code=201)
def create_version(pid: str, data: dict, uid=Depends(user_id)):
    with database() as conn:
        p = owned(conn, pid, uid, True)
        idle(p)
        return {
            "version": workflow.snapshot(conn, p, str(data.get("notes", ""))[:2000])
        }


@router.get("/{pid}/versions/{vid}")
def get_version(pid: str, vid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
        return {"version": version(conn, pid, vid)}


@router.post("/{pid}/versions/{vid}/restore")
def restore(pid: str, vid: str, tasks: BackgroundTasks, uid=Depends(user_id)):
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        v = version(conn, pid, vid)
        conn.execute('DELETE FROM "ProjectFile" WHERE "projectId"=%s', (pid,))
        for f in v["files"]:
            workflow.save_file(conn, pid, f["path"], f["content"])
        conn.execute(
            'UPDATE "Project" SET validated=false,status=\'validating\',"validationStatus"=\'none\',"updatedAt"=now() WHERE id=%s',
            (pid,),
        )
    tasks.add_task(workflow.validate, pid)
    return {"ok": True, "restored": v["version"], "files": len(v["files"])}


@router.get("/{pid}/versions/{vid}/diff/{other}")
def diff(pid: str, vid: str, other: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
        a, b = version(conn, pid, vid), version(conn, pid, other)
    left, right = ({f["path"]: f["content"] for f in v["files"]} for v in (a, b))
    changes = []
    stats = {"added": 0, "removed": 0, "modified": 0}
    for path in sorted(left.keys() | right.keys()):
        if left.get(path) == right.get(path):
            continue
        state = (
            "added"
            if path not in left
            else "removed"
            if path not in right
            else "modified"
        )
        stats[state] += 1
        hunks = []
        for line in difflib.ndiff(
            left.get(path, "").splitlines()[:1500],
            right.get(path, "").splitlines()[:1500],
        ):
            if line[0] != "?":
                hunks.append(
                    {
                        "type": {"+": "added", "-": "removed", " ": "context"}[line[0]],
                        "text": line[2:],
                        "line": line[2:],
                    }
                )
        changes.append({"path": path, "status": state, "hunks": hunks})
    return {
        "aVersion": {"version": a["version"]},
        "bVersion": {"version": b["version"]},
        "changes": changes,
        "stats": {**stats, "total": len(changes)},
    }


@router.get("/{pid}/versions/{vid}/migration")
def migration(pid: str, vid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
        v = version(conn, pid, vid)
    schemas = [f for f in v["files"] if f["path"].endswith((".sql", ".prisma"))]
    if not schemas:
        raise HTTPException(404, "Version contains no database schema")
    sql = "".join(
        ai.deltas(
            [
                {
                    "role": "system",
                    "content": "Draft SQL migration from the supplied schema. Return SQL only.",
                },
                {"role": "user", "content": json.dumps(schemas)[:80000]},
            ]
        )
    ).strip()
    if sql.startswith("```"):
        sql = sql.partition("\n")[2].rsplit("```", 1)[0].strip()
    return {
        "filename": v["version"] + "_migration.sql",
        "sql": sql,
        "version": v["version"],
        "schemaFiles": [f["path"] for f in schemas],
    }


@router.get("/{pid}/preview/status")
def preview_status(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
    token = jwt.encode(
        {
            "sub": uid,
            "project": pid,
            "aud": "devforge-preview",
            "exp": now() + timedelta(hours=1),
        },
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )
    return {
        "status": runner.inspect(pid),
        "token": token,
        "url": f"/api/projects/{pid}/preview",
    }


@router.post("/{pid}/preview/start")
def preview_start(pid: str, uid=Depends(user_id)):
    with database() as conn:
        p = owned(conn, pid, uid)
        if not p["validated"]:
            raise HTTPException(409, "Validate the project before starting its preview")
    try:
        return {"ok": True, **runner.start(pid)}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))


@router.post("/{pid}/preview/stop")
def preview_stop(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
    try:
        runner.stop(pid)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    return {"ok": True}


@router.get("/{pid}/preview/logs")
def preview_logs(pid: str, after: int = 0, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
    try:
        output = runner.docker("logs", "--tail", "500", runner.resource(pid))
    except RuntimeError:
        output = ""
    return {
        "logs": [
            {"id": i, "message": s, "text": s, "level": "info"}
            for i, s in enumerate(output.splitlines(), 1)
            if i > after
        ]
    }


@router.get("/{pid}/preview/")
@router.get("/{pid}/preview/{path:path}")
def proxy(pid: str, request: Request, path: str = "", token: str = ""):
    prefix = f"/api/projects/{pid}/preview/"
    token = token or request.cookies.get("devforge_preview", "")
    try:
        claims = jwt.decode(
            token,
            os.environ["JWT_SECRET"],
            algorithms=["HS256"],
            audience="devforge-preview",
        )
        if claims["project"] != pid:
            raise ValueError()
    except (ValueError, KeyError, jwt.PyJWTError):
        raise HTTPException(403, "Invalid preview token")
    with database() as conn:
        p = owned(conn, pid, claims["sub"])
        if not p["validated"]:
            raise HTTPException(409, "Preview requires a validated build")
    runtime = runner.inspect(pid)
    if not runtime["running"]:
        raise HTTPException(503, "Preview is stopped")
    try:
        upstream = httpx.get(
            f"http://127.0.0.1:{runtime['port']}/" + quote(path, safe="/"),
            params=[
                (k, v) for k, v in request.query_params.multi_items() if k != "token"
            ],
            timeout=15,
            trust_env=False,
        )
    except httpx.HTTPError:
        raise HTTPException(502, "Preview is unavailable")
    mime = upstream.headers.get("content-type", "application/octet-stream")
    body = upstream.content
    if "text/html" in mime:
        body = re.sub(
            r"""(src|href)=(["'])/(?!/)""",
            lambda m: m[1] + "=" + m[2] + prefix,
            upstream.text,
        ).encode()
    origins = [origin.strip() for origin in os.getenv("CORS_ORIGIN", "").split(",")]
    ancestors = ["'self'", "http://localhost:5173", "http://127.0.0.1:5173"]
    ancestors.extend(
        origin
        for origin in origins
        if re.fullmatch(r"https?://[a-zA-Z0-9.-]+(?::[0-9]+)?", origin)
    )
    secure = request.url.scheme == "https"
    response = Response(
        body,
        status_code=upstream.status_code,
        headers={
            "Content-Type": mime,
            "Content-Security-Policy": "sandbox allow-scripts allow-forms; frame-ancestors "
            + " ".join(ancestors),
            "X-Content-Type-Options": "nosniff",
        },
    )
    response.set_cookie(
        "devforge_preview",
        token,
        path=prefix,
        httponly=True,
        samesite="none" if secure else "lax",
        secure=secure,
    )
    return response
