import base64
import difflib
import hashlib
import io
import json
import os
import re
import textwrap
import zipfile
from datetime import timedelta

import httpx
import jwt
from starlette.concurrency import run_in_threadpool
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
            "validationStatus": project.get("validationStatus", "none"),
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
            and not (p["status"] == "completed" and p["validationStatus"] in ("source_checked", "runtime_failed"))
            and os.getenv("VALIDATION_ALLOW_UNVALIDATED_DOWNLOAD", "false").lower()
            != "true"
        ):
            from fastapi.encoders import jsonable_encoder

            raise HTTPException(
                409,
                {
                    "error": "Check the current source before exporting",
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
        files = workflow.source(conn, pid) if kind != "logs" else []
        if kind == "deployment":
            bundle = deployment_bundle(p, files)
            if not bundle["files"]:
                raise HTTPException(409, "No deployment files. Download the source ZIP or add deployment configuration first.")
            return attachment(
                archive(bundle["files"]),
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


def deployment_bundle(project, files):
    """Package standalone HTML directly. Keep application secrets out of config exports."""
    configs = deploy_files(files)
    page = next((f for f in files if f["path"] == "index.html"), None)
    standalone = (page and not re.search(r"<(?:script|link)\b[^>]*\b(?:src|href)\s*=", page["content"], re.I)
                  and not any(f["path"].endswith(("package.json", ".py", ".go", ".php", ".java")) for f in files))
    checked = project["validated"] or project["validationStatus"] == "source_checked"
    if standalone and checked and project["status"] == "completed" and not configs:
        return {"files": [page], "kind": "static", "summary": "Static site with index.html at the ZIP root.", "analysis": {}}
    return {"files": configs, "kind": "config", "summary": f"{len(configs)} deployment files in generated source", "analysis": {}}


@router.get("/{pid}/deployment")
def deployment(pid: str, uid=Depends(user_id)):
    with database() as conn:
        project = owned(conn, pid, uid)
        return deployment_bundle(project, workflow.source(conn, pid))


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
        project = owned(conn, pid, uid, True)
        idle(project)
        v = version(conn, pid, vid)
        if workflow.source(conn, pid):
            workflow.snapshot(conn, project, notes="Before restoring " + v["version"])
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
        project = owned(conn, pid, uid)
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
        "status": {**runner.inspect(pid), "buildId": project["validationAttempts"]}
        if project["validated"] else {"state": "stopped", "running": False},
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
        output = runner.logs(pid)
    except RuntimeError:
        output = ""
    return {
        "logs": [
            {"id": i, "message": s, "text": s, "level": "info"}
            for i, s in enumerate(output.splitlines(), 1)
            if i > after
        ]
    }


@router.api_route("/{pid}/preview/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"], include_in_schema=False)
async def proxy(pid: str, request: Request, path: str, token: str = ""):
    content = await request.body()
    return await run_in_threadpool(forward_preview, pid, request, path, token, content)


def forward_preview(pid, request, path, token, content):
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
    headers = {k: v for k, v in request.headers.items() if k in ("content-type", "accept")}
    if "x-preview-app-authorization" in request.headers:
        headers["authorization"] = request.headers["x-preview-app-authorization"]
    try:
        result = runner.preview(
            pid, request.method, path, headers,
            [(k, v) for k, v in request.query_params.multi_items() if k not in ("token", "inspect")],
            base64.b64encode(content).decode(),
        )
        upstream = httpx.Response(result["status"], headers={"content-type": result["mime"]},
                                  content=base64.b64decode(result["body"]))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except httpx.HTTPError:
        raise HTTPException(502, "Preview is unavailable")
    mime = upstream.headers.get("content-type", "application/octet-stream")
    body = upstream.content
    if "text/html" in mime:
        body = re.sub(
            r"""(?i)\b(src|href|action)=(["'])/(?!/)""",
            lambda m: m[1] + "=" + m[2] + prefix,
            upstream.text,
        ).encode()
        # The sandbox has an opaque origin. Route local requests through the
        # project proxy without sending workspace cookies or credentials.
        bridge = b"""<script>
        (() => {
          const base = new URL('./', location.href);
          const token = new URL(location.href).searchParams.get('token');
          function local(input) {
            const url = new URL(input, location.href);
            if (url.origin !== base.origin) return input;
            if (!url.pathname.startsWith(base.pathname)) {
              url.pathname = base.pathname + url.pathname.slice(1);
            }
            if (token) url.searchParams.set('token', token);
            return url.href;
          }
          const fetchOriginal = window.fetch.bind(window);
          window.fetch = (input, init) => {
            if (input instanceof Request) {
              const target = local(input.url);
              return fetchOriginal(target === input.url ? input : new Request(target, input), init);
            }
            return fetchOriginal(local(input), init);
          };
          const open = XMLHttpRequest.prototype.open;
          XMLHttpRequest.prototype.open = function(method, url, ...args) {
            return open.call(this, method, local(url), ...args);
          };
          document.addEventListener('submit', event => {
            event.target.action = local(event.target.action);
          }, true);
        })();
        </script>"""
        head = re.search(br"(?i)<head(?:\s[^>]*)?>", body)
        offset = head.end() if head else 0
        body = body[:offset] + bridge + body[offset:]
        if request.query_params.get("inspect") == "1":
            body += b"""<script>
            document.addEventListener('click', function(event) {
              event.preventDefault();
              event.stopImmediatePropagation();
              const el = event.target;
              parent.postMessage({type:'devforge-element', tag:el.localName,
                label:(el.innerText || el.getAttribute('aria-label') || '').slice(0,120)}, '*');
            }, true);
            </script>"""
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
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": "null",
            "Content-Security-Policy": "sandbox allow-scripts allow-forms; frame-ancestors "
            + " ".join(ancestors),
            "X-Content-Type-Options": "nosniff",
        },
    )
    location = result["location"]
    if upstream.is_redirect and location.startswith("/") and not location.startswith("//"):
        response.headers["Location"] = prefix + location.lstrip("/")
    response.set_cookie(
        "devforge_preview",
        token,
        path=prefix,
        httponly=True,
        samesite="none" if secure else "lax",
        secure=secure,
    )
    return response


@router.post("/{pid}/render")
def render_service(pid: str, data: dict, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
    service = str(data.get("service", ""))
    token = str(data.get("token", ""))
    action = str(data.get("action", "status"))
    if not re.fullmatch(r"srv-[a-zA-Z0-9-]+", service) or not re.fullmatch(r"[!-~]{1,500}", token):
        raise HTTPException(400, "Enter a Render service ID and API key")
    if action not in ("status", "deploy", "logs") and not re.fullmatch(r"[a-f0-9]{40}", action):
        raise HTTPException(400, "Invalid deployment action")
    url = f"https://api.render.com/v1/services/{service}/deploys"
    try:
        with httpx.Client(headers={"Authorization": "Bearer " + token}, timeout=20) as client:
            if action == "logs":
                info = client.get(url.removesuffix("/deploys")).raise_for_status().json()
                logs = client.get("https://api.render.com/v1/logs", params={
                    "ownerId": info["ownerId"], "resource": service, "limit": 50
                }).raise_for_status().json()
                return {
                    "logs": [{"timestamp": row.get("timestamp"), "message": str(row.get("message", ""))[:2000]}
                             for row in logs["logs"][:50]],
                    "suspended": info.get("suspended"),
                    "healthPath": (info.get("serviceDetails") or {}).get("healthCheckPath"),
                }
            if action != "status":
                payload = {} if action == "deploy" else {"commitId": action}
                result = client.post(url, json=payload).raise_for_status()
                rows = [{"deploy": result.json()}]
            else:
                rows = client.get(url).raise_for_status().json()
            return {"deploys": [
                {"id": item["id"], "status": item["status"], "commit": (item.get("commit") or {}).get("id")}
                for row in rows for item in [row["deploy"]]
            ]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "Check the service history and Render credentials before retrying")
