from collections import Counter
from datetime import timedelta
from pathlib import PurePosixPath
from time import sleep

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import ai, analyzer, workflow
from .auth import user_id
from .db import database, insert, now, owned

router = APIRouter(prefix="/api/projects")
STATES = (
    "running",
    "validating",
    "recovering",
    "completed",
    "failed",
    "validation_failed",
)
BUSY = STATES[:3]
SUMMARY = 'SELECT p.*, (SELECT count(*) FROM "ProjectFile" WHERE "projectId"=p.id) AS "fileCount", (SELECT count(*) FROM "AgentRun" WHERE "projectId"=p.id) AS "agentCount" FROM "Project" p'


class BuildRequest(BaseModel):
    prompt: str = Field(min_length=10, max_length=8000)
    stack: str = Field(default="Auto", max_length=100)
    model: str = Field(default="", max_length=120)
    blueprint: dict | None = None


def recover_interrupted(conn, uid, pid=None):
    """Release abandoned jobs after two hours without any project or run activity."""
    reason = "Work stopped after two hours without activity. Saved files are intact."
    rows = conn.execute(
        """
        UPDATE "Project" p SET status='failed', error=%s, validated=false,
            "validationStatus"='none', "validationError"=NULL, "updatedAt"=now()
        WHERE p."ownerId"=%s AND p.id=coalesce(%s, p.id)
          AND p.status IN ('running', 'recovering', 'validating')
          AND p."updatedAt" < now() - interval '2 hours'
          AND NOT EXISTS (SELECT FROM "AgentRun" a WHERE a."projectId"=p.id
                          AND a."updatedAt" >= now() - interval '2 hours')
          AND NOT EXISTS (SELECT FROM "BuildLog" b WHERE b."projectId"=p.id
                          AND b."createdAt" >= now() - interval '2 hours')
          AND NOT EXISTS (SELECT FROM "RepairRun" r WHERE r."projectId"=p.id
                          AND r."updatedAt" >= now() - interval '2 hours')
          AND NOT EXISTS (SELECT FROM "ValidationRun" v WHERE v."projectId"=p.id
                          AND v."startedAt" >= now() - interval '2 hours')
        RETURNING p.id
        """, (reason, uid, pid)
    ).fetchall()
    for row in rows:
        args = (reason, row["id"])
        conn.execute("""UPDATE "AgentRun" SET status='failed',error=%s,"updatedAt"=now(),"completedAt"=now()
                        WHERE "projectId"=%s AND status IN ('queued','running')""", args)
        conn.execute("""UPDATE "RepairRun" SET status='failed',error=%s,"updatedAt"=now()
                        WHERE "projectId"=%s AND status='running'""", args)
        conn.execute("""UPDATE "ValidationRun" SET status='failed',error=%s,"completedAt"=now()
                        WHERE "projectId"=%s AND status='running'""", args)
        workflow.log(conn, row["id"], reason, level="warn")


def idle(project):
    if project["status"] in BUSY:
        raise HTTPException(409, "Another build operation is in progress")


def counts(rows):
    grouped = Counter(row["status"] for row in rows)
    return {s: grouped[s] for s in STATES}


@router.get("/status")
def status(uid=Depends(user_id)):
    with database() as conn:
        rows = conn.execute(
            'SELECT id FROM "Project" WHERE "ownerId"=%s AND status=\'running\'', (uid,)
        ).fetchall()
    return {"validationMode": "source", "ai": ai.status(), "activeBuilds": [r["id"] for r in rows]}


@router.get("/stats")
def stats(uid=Depends(user_id)):
    with database() as conn:
        projects = conn.execute(
            'SELECT status,favorite,"createdAt" FROM "Project" WHERE "ownerId"=%s',
            (uid,),
        ).fetchall()
        usage = conn.execute(
            'SELECT count(*) AS runs,coalesce(sum(length(output)),0) AS chars FROM "AgentRun" a JOIN "Project" p ON p.id=a."projectId" WHERE p."ownerId"=%s AND a.status=\'completed\'',
            (uid,),
        ).fetchone()
        duration = conn.execute(
            'SELECT avg(ms) AS ms FROM (SELECT sum(extract(epoch from (a."completedAt"-a."startedAt"))*1000) AS ms FROM "AgentRun" a JOIN "Project" p ON p.id=a."projectId" WHERE p."ownerId"=%s GROUP BY p.id) t',
            (uid,),
        ).fetchone()["ms"]
        size = conn.execute(
            'SELECT coalesce(sum(octet_length(content)),0) AS n FROM "ProjectFile" f JOIN "Project" p ON p.id=f."projectId" WHERE p."ownerId"=%s',
            (uid,),
        ).fetchone()["n"]
    c = counts(projects)
    finished = sum(c[s] for s in STATES[3:])
    history = []
    for offset in reversed(range(14)):
        day = now().date() - timedelta(days=offset)
        rows = [p for p in projects if p["createdAt"].date() == day]
        daily = counts(rows)
        history.append(
            {
                "date": day.isoformat(),
                "total": len(rows),
                "failed": daily["failed"] + daily["validation_failed"],
                "completed": daily["completed"],
            }
        )
    return {
        "counts": c,
        "totalProjects": len(projects),
        "successRate": round(100 * c["completed"] / finished) if finished else None,
        "avgBuildTimeMs": round(duration) if duration is not None else None,
        "aiUsage": {"tokens": round(usage["chars"] / 4), "agentRuns": usage["runs"]},
        "storage": {"value": round(size / 1024, 1), "unit": "KB"},
        "storageBytes": size,
        "favorites": sum(p["favorite"] for p in projects),
        "history": history,
    }


@router.get("")
def projects(search: str = "", status: str = "", stack: str = "", uid=Depends(user_id)):
    with database() as conn:
        recover_interrupted(conn, uid)
        all_status = conn.execute(
            'SELECT status FROM "Project" WHERE "ownerId"=%s', (uid,)
        ).fetchall()
        conditions = ['p."ownerId"=%s']
        args = [uid]
        if status:
            conditions.append("p.status=%s")
            args.append(status)
        if stack:
            conditions.append("p.stack=%s")
            args.append(stack)
        if search:
            conditions.append("concat_ws(' ',p.title,p.description,p.stack) ILIKE %s")
            args.append("%" + search + "%")
        rows = conn.execute(
            SUMMARY
            + " WHERE "
            + " AND ".join(conditions)
            + ' ORDER BY p."createdAt" DESC LIMIT 100',
            args,
        ).fetchall()
    return {"projects": rows, "counts": counts(all_status), "total": len(rows)}


@router.post("/generate", status_code=202)
def create(data: BuildRequest, tasks: BackgroundTasks, uid=Depends(user_id)):
    if len(data.prompt.strip()) < 10:
        raise HTTPException(400, "Describe your project in at least ten characters")
    if not ai.status()["configured"]:
        raise HTTPException(503, "OpenRouter is not configured")
    with database() as conn:
        p = insert(
            conn,
            "Project",
            ownerId=uid,
            title="Generating project",
            description=data.prompt.strip(),
            stack=data.stack.strip() or "Auto",
            status="running",
            updatedAt=now(),
        )
    tasks.add_task(
        workflow.generate,
        p["id"],
        None,
        None,
        data.model.strip() or None,
        data.blueprint,
    )
    return {"project": p}


def report(conn, p):
    run = conn.execute(
        'SELECT * FROM "ValidationRun" WHERE "projectId"=%s ORDER BY "startedAt" DESC LIMIT 1',
        (p["id"],),
    ).fetchone()
    if run:
        run["steps"] = conn.execute(
            'SELECT * FROM "ValidationStep" WHERE "runId"=%s ORDER BY "createdAt"',
            (run["id"],),
        ).fetchall()
    return {
        "project": {
            "validated": p["validated"],
            "validationStatus": p["validationStatus"],
        },
        "latestRun": run,
        "ok": p["validated"] or p["validationStatus"] == "source_checked",
        "attempts": p["validationAttempts"],
        "issues": [{"title": "Validation failed", "detail": p["validationError"]}]
        if p["validationError"]
        else [],
        "logs": [s["message"] for s in run["steps"] if s["message"]] if run else [],
    }


@router.get("/{pid}")
def project(pid: str, uid=Depends(user_id)):
    with database() as conn:
        p = owned(conn, pid, uid)
        if p["status"] in BUSY and p["updatedAt"] < (now() - timedelta(hours=2)).replace(tzinfo=None):
            recover_interrupted(conn, uid, pid)
            p = owned(conn, pid, uid)
        files = workflow.source(conn, pid)
        agents = conn.execute(
            'SELECT * FROM "AgentRun" WHERE "projectId"=%s ORDER BY "createdAt"', (pid,)
        ).fetchall()
        totals = conn.execute(
            'SELECT (SELECT count(*) FROM "Download" WHERE "projectId"=%s) AS downloads,(SELECT count(*) FROM "BuildLog" WHERE "projectId"=%s) AS logs',
            (pid, pid),
        ).fetchone()
        validation = report(conn, p)
    tree = {}
    for f in files:
        node = tree
        parts = f["path"].split("/")
        for part in parts[:-1]:
            existing = node.get(part)
            if not existing or "children" not in existing:
                existing = {"name": part, "type": "folder", "children": {}}
                node[part] = existing
            node = existing["children"]
        node[parts[-1]] = {"path": f["path"], "language": f["language"], "type": "file", "name": parts[-1]}

    def flatten(node):
        items = [
            {**v, "children": flatten(v["children"])} if "children" in v else v
            for v in node.values()
        ]
        return sorted(items, key=lambda item: (item["type"] != "folder", item["name"].lower()))

    return {
        "project": p,
        "files": files,
        "agents": agents,
        "fileTree": flatten(tree),
        "counts": totals,
        "validation": validation,
        "isBuilding": p["status"] == "running",
        "repairRunning": p["status"] == "recovering",
        "validationRunning": p["status"] == "validating",
    }


@router.patch("/{pid}")
def edit(pid: str, data: dict, uid=Depends(user_id)):
    with database() as conn:
        p = owned(conn, pid, uid, True)
        for key, limit in (("title", 80), ("description", 8000), ("stack", 100)):
            if key in data:
                if (
                    not isinstance(data[key], str)
                    or not 0 < len(data[key].strip()) <= limit
                ):
                    raise HTTPException(400, "Invalid " + key)
                p[key] = data[key].strip()
        row = conn.execute(
            'UPDATE "Project" SET title=%s,description=%s,stack=%s,"updatedAt"=now() WHERE id=%s RETURNING *',
            (p["title"], p["description"], p["stack"], pid),
        ).fetchone()
    return {"project": row}


@router.patch("/{pid}/favorite")
def favorite(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid, True)
        row = conn.execute(
            'UPDATE "Project" SET favorite=NOT favorite WHERE id=%s RETURNING id,favorite',
            (pid,),
        ).fetchone()
        return {"project": row, **row}


@router.delete("/{pid}")
def remove(pid: str, uid=Depends(user_id)):
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        conn.execute('DELETE FROM "Project" WHERE id=%s', (pid,))
    from .runner import stop

    try:
        stop(pid)
    except RuntimeError:
        pass
    return {"ok": True}


@router.post("/{pid}/resume", status_code=202)
def resume(pid: str, tasks: BackgroundTasks, uid=Depends(user_id)):
    with database() as conn:
        project = owned(conn, pid, uid, True)
        if project["status"] != "failed" or not project.get("buildPlan"):
            raise HTTPException(409, "No interrupted generation to resume")
        conn.execute("""UPDATE "Project" SET status='running',error=NULL,"updatedAt"=now() WHERE id=%s""", (pid,))
    tasks.add_task(workflow.generate, pid, model=project["buildPlan"]["model"])
    return {"ok": True}


@router.post("/{pid}/rebuild", status_code=202)
def rebuild(pid: str, tasks: BackgroundTasks, uid=Depends(user_id)):
    with database() as conn:
        project = owned(conn, pid, uid, True)
        idle(project)
        if workflow.source(conn, pid):
            workflow.snapshot(conn, project, notes="Automatic backup before rebuild")
        for table in ("AgentRun", "ProjectFile", "ValidationRun", "BuildLog"):
            conn.execute(f'DELETE FROM "{table}" WHERE "projectId"=%s', (pid,))
        conn.execute(
            'UPDATE "Project" SET "buildPlan"=NULL,status=\'running\',validated=false,"validationStatus"=\'none\',"validationError"=NULL,error=NULL,"updatedAt"=now() WHERE id=%s',
            (pid,),
        )
    tasks.add_task(workflow.generate, pid)
    return {"ok": True, "projectId": pid}


@router.post("/{pid}/validate")
def validate(pid: str, runtime: bool = False, uid=Depends(user_id)):
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        if runtime:
            if not any(f["path"] == "Dockerfile" for f in workflow.source(conn, pid)):
                raise HTTPException(409, "Runtime checks need a root Dockerfile. Source checks and ZIP export work without it.")
            if not workflow.runner.available():
                raise HTTPException(503, "Runtime preview is unavailable. You can still check and download source.")
        conn.execute(
            "UPDATE \"Project\" SET status='validating',validated=false,\"updatedAt\"=now() WHERE id=%s",
            (pid,),
        )
    return workflow.validate(pid, runtime=runtime)


@router.post("/{pid}/repair", status_code=202)
def repair(pid: str, data: dict, tasks: BackgroundTasks, uid=Depends(user_id)):
    area = data.get("area", "all")
    if area not in ("all", "frontend", "backend", "database", "docs", "deployment"):
        raise HTTPException(400, "Unknown repair area")
    chosen_model = ai.user_default_model(uid, data.get("model"))
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        conn.execute(
            "UPDATE \"Project\" SET \"buildPlan\"=NULL,status='recovering',validated=false,\"updatedAt\"=now() WHERE id=%s",
            (pid,),
        )
        row = insert(
            conn,
            "RepairRun",
            projectId=pid,
            area=area,
            status="running",
            model=chosen_model,
            updatedAt=now(),
        )
    tasks.add_task(workflow.generate, pid, row, None, chosen_model)
    return {"ok": True, "repair": row}


@router.post("/{pid}/iterate", status_code=202)
def iterate(pid: str, data: dict, tasks: BackgroundTasks, uid=Depends(user_id)):
    prompt = str(data.get("prompt", "")).strip()
    if len(prompt) < 5 or len(prompt) > 4000:
        raise HTTPException(400, "Change request must contain 5 to 4000 characters")
    area = str(data.get("area", "all"))
    if area not in ("all", "frontend", "backend", "database", "docs", "deployment"):
        raise HTTPException(400, "Unknown target area")
    if not ai.status()["configured"]:
        raise HTTPException(503, "OpenRouter is not configured")
    chosen_model = ai.user_default_model(uid, data.get("model"))
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        conn.execute(
            "UPDATE \"Project\" SET status='running',error=NULL,\"updatedAt\"=now() WHERE id=%s",
            (pid,),
        )
    tasks.add_task(workflow.iterate_project, pid, prompt, area, chosen_model)
    return {"ok": True, "projectId": pid, "model": chosen_model}


@router.put("/{pid}/files")
def upsert_file(pid: str, data: dict, uid=Depends(user_id)):
    raw_path = str(data.get("path", "")).strip()
    content = data.get("content")
    if not raw_path or not isinstance(content, str):
        raise HTTPException(400, "File path and string content are required")
    if len(content.encode("utf8")) > 500_000:
        raise HTTPException(413, "File exceeds 500 KB limit")
    try:
        safe_path = workflow.normalize_ai_path(raw_path)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    with database() as conn:
        project = owned(conn, pid, uid, True)
        idle(project)
        if "base" in data:
            previous = conn.execute(
                'SELECT content FROM "ProjectFile" WHERE "projectId"=%s AND path=%s',
                (pid, safe_path),
            ).fetchone()
            if (previous or {}).get("content") != data["base"]:
                raise HTTPException(409, "File changed. Reload and review the latest version.")
            if previous or workflow.source(conn, pid):
                workflow.snapshot(conn, project, notes=f"Before editing {safe_path}")
        workflow.save_file(conn, pid, safe_path, content)
        conn.execute(
            'UPDATE "Project" SET validated=false,"validationStatus"=\'none\',"validationError"=NULL,"updatedAt"=now() WHERE id=%s',
            (pid,),
        )
        workflow.log(conn, pid, f"Saved file {safe_path}", "editor", "info")
    return {
        "ok": True,
        "file": {
            "path": safe_path,
            "content": content,
            "language": PurePosixPath(safe_path).suffix.lstrip("."),
        },
    }


@router.delete("/{pid}/files")
def delete_file(pid: str, path: str = Query(..., min_length=1), uid=Depends(user_id)):
    try:
        safe_path = workflow.normalize_ai_path(path.strip())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    with database() as conn:
        project = owned(conn, pid, uid, True)
        idle(project)
        if workflow.source(conn, pid):
            workflow.snapshot(conn, project, notes=f"Before deleting {safe_path}")
        res = conn.execute(
            'DELETE FROM "ProjectFile" WHERE "projectId"=%s AND path=%s',
            (pid, safe_path),
        )
        if not res.rowcount:
            raise HTTPException(404, "File not found")
        conn.execute(
            'UPDATE "Project" SET validated=false,"validationStatus"=\'none\',"validationError"=NULL,"updatedAt"=now() WHERE id=%s',
            (pid,),
        )
        workflow.log(conn, pid, f"Deleted file {safe_path}", "editor", "warn")
    return {"ok": True, "path": safe_path}


@router.post("/{pid}/files/ai-assist")
def file_ai_assist(pid: str, data: dict, uid=Depends(user_id)):
    raw_path = str(data.get("path", "")).strip()
    content = data.get("content")
    if not raw_path or not isinstance(content, str):
        raise HTTPException(400, "File path and content are required")
    action = str(data.get("action", "custom")).strip()
    if action not in ("refactor", "fix", "tests", "document", "custom"):
        raise HTTPException(400, "Unsupported AI assist action")
    instruction = str(data.get("instruction", "")).strip()[:2000]
    if action == "custom" and not instruction:
        raise HTTPException(400, "Instruction is required for custom edits")
    if not ai.status()["configured"]:
        raise HTTPException(503, "OpenRouter is not configured")
    with database() as conn:
        p = conn.execute(
            'SELECT p.*, u.settings FROM "Project" p JOIN "User" u ON u.id=p."ownerId" WHERE p.id=%s AND p."ownerId"=%s',
            (pid, uid),
        ).fetchone()
        if not p:
            raise HTTPException(404, "Project not found")
        files = workflow.source(conn, pid)
        current = next((f["content"] for f in files if f["path"] == raw_path), None)
        if "base" in data and data["base"] != current:
            raise HTTPException(409, "The file changed. Review the latest version before requesting an edit.")
    try:
        proposal = workflow.ai_assist_file(
            p,
            files,
            raw_path,
            content,
            instruction,
            action=action,
            model=data.get("model"),
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, str(exc))
    from difflib import unified_diff
    target = proposal["suggestedPath"]
    before = content if target == raw_path else next(
        (f["content"] for f in files if f["path"] == target), ""
    )
    proposal["diff"] = "\n".join(unified_diff(
        before.splitlines(), proposal["updatedContent"].splitlines(),
        fromfile=target, tofile=target, lineterm=""
    ))
    proposal["base"] = next((f["content"] for f in files if f["path"] == target), None)
    return proposal


@router.put("/{pid}/memory")
def memory(pid: str, data: dict, uid=Depends(user_id)):
    value = data.get("memory")
    if not isinstance(value, str) or len(value) > 4000:
        raise HTTPException(400, "Provide up to 4000 characters of project decisions")
    with database() as conn:
        project = owned(conn, pid, uid, True)
        idle(project)
        if project["memory"] != data.get("previous"):
            raise HTTPException(409, "Decisions changed. Refresh before saving.")
        conn.execute('UPDATE "Project" SET memory=%s WHERE id=%s', (value, pid))
    return {"memory": value}


@router.get("/{pid}/architecture")
def architecture(pid: str, uid=Depends(user_id)):
    with database() as conn:
        project = owned(conn, pid, uid)
        files = workflow.source(conn, pid)
    return {**analyzer.analyze_architecture(files), "memory": project["memory"]}


@router.get("/{pid}/repairs")
def repairs(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
        return {
            "repairs": conn.execute(
                'SELECT * FROM "RepairRun" WHERE "projectId"=%s ORDER BY "createdAt" DESC',
                (pid,),
            ).fetchall()
        }


@router.get("/{pid}/logs")
def logs(pid: str, after: str = "", uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)
        rows = conn.execute(
            'SELECT * FROM "BuildLog" WHERE "projectId"=%s AND (%s=\'\' OR NOT EXISTS (SELECT 1 FROM "BuildLog" WHERE id=%s AND "projectId"=%s) OR ("createdAt",id)>(SELECT "createdAt",id FROM "BuildLog" WHERE id=%s AND "projectId"=%s)) ORDER BY "createdAt",id LIMIT 500',
            (pid, after, after, pid, after, pid),
        ).fetchall()
        return {"logs": rows}


@router.get("/{pid}/events")
def events(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)

    def stream():
        yield ai.frame({"type": "connected"})
        previous = {}
        for tick in range(100):
            with database() as conn:
                changes = conn.execute(
                    """SELECT p.status, a.* FROM "Project" p
                       LEFT JOIN LATERAL (
                         SELECT id,role,"displayName",progress,output,error,"createdAt","updatedAt",
                                "startedAt","completedAt",status AS agent_status
                         FROM "AgentRun" WHERE "projectId"=p.id AND "updatedAt">=%s
                       ) a ON true
                       WHERE p.id=%s AND p."ownerId"=%s ORDER BY a."createdAt" """,
                    (max(previous.values()) - timedelta(seconds=5) if previous else "1970-01-01", pid, uid),
                ).fetchall()
            if not changes:
                return
            state = changes[0]["status"]
            rows = [row for row in changes if row["id"]]
            for row in rows:
                if previous.get(row["id"]) != row["updatedAt"]:
                    previous[row["id"]] = row["updatedAt"]
                    row["status"] = row.pop("agent_status")
                    yield ai.frame({"type": "agent", "agent": row})
            if state not in BUSY:
                yield ai.frame({"type": "finished", "status": state})
                return
            if tick % 15 == 0:
                yield ": heartbeat\n\n"
            sleep(1.5)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )
