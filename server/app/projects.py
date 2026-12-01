from collections import Counter
from datetime import timedelta
from time import sleep

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import ai, workflow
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
    return {"ai": ai.status(), "activeBuilds": [r["id"] for r in rows]}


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
    tasks.add_task(workflow.generate, p["id"])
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
        "ok": p["validated"],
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
            node = node.setdefault(
                part, {"name": part, "type": "folder", "children": {}}
            )["children"]
        node[parts[-1]] = {**f, "type": "file", "name": parts[-1]}

    def flatten(node):
        return [
            {**v, "children": flatten(v["children"])} if "children" in v else v
            for v in node.values()
        ]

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


@router.post("/{pid}/rebuild", status_code=202)
def rebuild(pid: str, tasks: BackgroundTasks, uid=Depends(user_id)):
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        for table in ("AgentRun", "ProjectFile", "ValidationRun", "BuildLog"):
            conn.execute(f'DELETE FROM "{table}" WHERE "projectId"=%s', (pid,))
        conn.execute(
            'UPDATE "Project" SET status=\'running\',validated=false,"validationStatus"=\'none\',"validationError"=NULL,error=NULL,"updatedAt"=now() WHERE id=%s',
            (pid,),
        )
    tasks.add_task(workflow.generate, pid)
    return {"ok": True, "projectId": pid}


@router.post("/{pid}/validate")
def validate(pid: str, uid=Depends(user_id)):
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        conn.execute(
            "UPDATE \"Project\" SET status='validating',validated=false WHERE id=%s",
            (pid,),
        )
    return workflow.validate(pid)


@router.post("/{pid}/repair", status_code=202)
def repair(pid: str, data: dict, tasks: BackgroundTasks, uid=Depends(user_id)):
    area = data.get("area", "all")
    if area not in ("all", "frontend", "backend", "database", "docs", "deployment"):
        raise HTTPException(400, "Unknown repair area")
    with database() as conn:
        idle(owned(conn, pid, uid, True))
        conn.execute(
            "UPDATE \"Project\" SET status='recovering',validated=false WHERE id=%s",
            (pid,),
        )
        row = insert(
            conn,
            "RepairRun",
            projectId=pid,
            area=area,
            status="running",
            model=ai.status()["model"],
            updatedAt=now(),
        )
    tasks.add_task(workflow.generate, pid, row)
    return {"ok": True, "repair": row}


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
            'SELECT * FROM "BuildLog" WHERE "projectId"=%s AND (%s=\'\' OR ("createdAt",id)>(SELECT "createdAt",id FROM "BuildLog" WHERE id=%s AND "projectId"=%s)) ORDER BY "createdAt",id LIMIT 500',
            (pid, after, after, pid),
        ).fetchall()
        return {"logs": rows}


@router.get("/{pid}/events")
def events(pid: str, uid=Depends(user_id)):
    with database() as conn:
        owned(conn, pid, uid)

    def stream():
        yield ai.frame({"type": "connected"})
        previous = {}
        for tick in range(120):
            with database() as conn:
                rows = conn.execute(
                    'SELECT * FROM "AgentRun" WHERE "projectId"=%s ORDER BY "createdAt"',
                    (pid,),
                ).fetchall()
            for row in rows:
                if previous.get(row["id"]) != row["updatedAt"]:
                    previous[row["id"]] = row["updatedAt"]
                    yield ai.frame({"type": "agent", "agent": row})
            if tick % 15 == 0:
                yield ": heartbeat\n\n"
            sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )
