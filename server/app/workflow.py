from concurrent.futures import ThreadPoolExecutor
import re
import json
import os
from pathlib import PurePosixPath
from time import monotonic

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

from . import analyzer, runner, source_checks
from .source_checks import syntax as check_source
from .ai import InterruptedGeneration, deltas, parse_json_payload, status
from .db import database, insert, now

ROLES = [
    (
        "product-manager",
        "Product Manager",
        "Produce the product requirements, scope and acceptance criteria.",
    ),
    (
        "architect",
        "Architect",
        "Design the application architecture, contracts and directory layout.",
    ),
    (
        "database-engineer",
        "Database Engineer",
        "Implement storage and data models for the selected stack.",
    ),
    (
        "backend-engineer",
        "Backend Engineer",
        "Implement the complete backend and its dependency manifests.",
    ),
    (
        "frontend-engineer",
        "Frontend Engineer",
        "Implement a responsive, accessible interface integrated with the actual backend routes.",
    ),
    (
        "qa-engineer",
        "QA Engineer",
        "Review the implementation, fix integration defects and write runnable unit and integration tests. Add root devforge.tests.json with unit and integration keys, each an argv array executable offline from the repository root, for example {\"unit\":[\"python\",\"-m\",\"unittest\",\"tests.test_unit\"]}.",
    ),
    (
        "documentation-engineer",
        "Documentation Engineer",
        "Write README.md with local setup, dependency installation, environment variables, testing and usage instructions that work without Docker.",
    ),
    (
        "deployment-engineer",
        "Deployment Engineer",
        "Use npm ci only when a lockfile is present and copied. Match Python imports to the image working directory. Use explicit SQLAlchemy drivers matching installed dependencies. Support offline tests and standalone startup without external services. Provide a root Dockerfile that builds and tests the project and serves the full application on port 8080. The root URL must return HTTP 200. Include test files and all dependencies for devforge.tests.json in the final image.",
    ),
]


def stack_contract(stack):
    """Give agents an explicit, conventional destination for each stack."""
    value = (stack or "").lower()
    if "fastapi" in value and any(token in value for token in ("react", "vite", "next")):
        return {"layout": "client/ web app, server/ FastAPI service", "required": ["client/package.json", "client/src/", "server/requirements.txt", "server/app/main.py", "README.md"]}
    if "next" in value:
        return {"layout": "Next.js application at repository root", "required": ["package.json", "app/", "README.md"]}
    if "fastapi" in value or "python" in value:
        return {"layout": "FastAPI application at repository root", "required": ["requirements.txt", "app/main.py", "README.md"]}
    if any(token in value for token in ("react", "vite", "typescript", "javascript")):
        return {"layout": "web application at repository root", "required": ["package.json", "src/", "README.md"]}
    return {"layout": "conventional requested-stack repository", "required": ["README.md"]}


def source(conn, pid):
    return conn.execute(
        'SELECT path,content,language FROM "ProjectFile" WHERE "projectId"=%s ORDER BY path',
        (pid,),
    ).fetchall()


def log(conn, pid, message, role="system", level="info", aid=None):
    insert(
        conn,
        "BuildLog",
        projectId=pid,
        agentRunId=aid,
        source=role,
        level=level,
        message=message[:4000],
    )


def normalize_ai_path(name):
    cleaned = str(name or "").strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("/")
    return runner.source_path(cleaned)


def save_file(conn, pid, name, content):
    from uuid import uuid4

    name = runner.source_path(name)
    conn.execute(
        'INSERT INTO "ProjectFile" (id,"projectId",path,content,language) VALUES (%s,%s,%s,%s,%s) ON CONFLICT ("projectId",path) DO UPDATE SET content=excluded.content,language=excluded.language',
        (uuid4().hex, pid, name, content, PurePosixPath(name).suffix.lstrip(".")),
    )
    return name


def snapshot(conn, project, notes=None, model=None):
    pid = project["id"]
    conn.execute('SELECT id FROM "Project" WHERE id=%s FOR UPDATE', (pid,))
    files = source(conn, pid)
    if not files:
        raise HTTPException(409, "There are no source files to snapshot")
    number = conn.execute(
        'SELECT coalesce(max(number),0)+1 AS n FROM "ProjectVersion" WHERE "projectId"=%s',
        (pid,),
    ).fetchone()["n"]
    logs = conn.execute(
        'SELECT level,source,message,"createdAt" FROM "BuildLog" WHERE "projectId"=%s ORDER BY "createdAt" DESC LIMIT 2000',
        (pid,),
    ).fetchall()
    return insert(
        conn,
        "ProjectVersion",
        projectId=pid,
        number=number,
        version=f"v{number}",
        prompt=project["description"],
        model=model or status()["model"],
        files=Jsonb(files),
        logs=Jsonb(jsonable_encoder(list(reversed(logs)))),
        summary=f"Snapshot of {len(files)} files",
        notes=notes,
        updatedAt=now(),
    )


def parse_agent_result(raw):
    result = parse_json_payload(raw)
    if not isinstance(result, dict):
        raise ValueError("Agent response must be a JSON object")
    files = result.get("files")
    if not isinstance(files, list):
        raise ValueError("Agent response must include a files array")
    for file in files:
        if (
            not isinstance(file, dict)
            or not isinstance(file.get("path"), str)
            or not isinstance(file.get("content"), str)
        ):
            raise ValueError("Each generated file must include a path and content")
    return result


TOKEN_LIMITS = {
    "product-manager": 2048,
    "architect": 3072,
    "database-engineer": 5000,
    "qa-engineer": 6000,
    "documentation-engineer": 3000,
    "deployment-engineer": 4000,
}


def parse_page(raw):
    """Raw HTML avoids asking an agent to escape an entire app inside JSON."""
    page = re.sub(r"^\s*```(?:html)?\s*|\s*```\s*$", "", raw, flags=re.I).strip()
    if page.startswith("{"):
        return parse_agent_result(page)
    if not re.match(r"(?i)(?:<!doctype\s+html[^>]*>\s*)?<html\b", page) or not page.lower().endswith("</html>"):
        raise ValueError("Incomplete HTML document")
    title = re.search(r"(?is)<title>(.*?)</title>", page)
    return {"summary": "Created a standalone HTML application.",
            "title": title[1].strip() if title else "",
            "files": [{"path": "index.html", "content": page}]}


def run_agent(messages, on_delta=None, on_retry=None, model=None, *, role=None, required=None, page_only=False):
    max_attempts = max(2, min(4, int(os.getenv("AGENT_FORMAT_MAX_ATTEMPTS", "3"))))
    options = {"token_limit": TOKEN_LIMITS.get(role, 16384)} if role else {}
    for attempt in range(max_attempts):
        chunks = []
        try:
            for delta in deltas(messages, model=model, json_mode=not page_only and bool(role or attempt), **options):
                chunks.append(delta)
                if on_delta:
                    on_delta(delta, attempt)
            result = (parse_page if page_only else parse_agent_result)("".join(chunks))
            paths = {normalize_ai_path(f["path"]) for f in result["files"] if f["content"].strip()}
            if role in ("frontend-engineer", "backend-engineer") and not paths:
                raise ValueError("Missing implementation files")
            if page_only:
                for item in result["files"]:
                    if normalize_ai_path(item["path"]) == "index.html":
                        source_checks.check_generated_page(item["content"])
            if required and required not in paths:
                raise ValueError(f"Missing nonempty {required}")
            return result
        except (ValueError, InterruptedGeneration) as exc:
            latest_error = str(exc)
            fallback = os.getenv("OPENROUTER_FALLBACK_MODEL", "openrouter/free").strip()
            if role and isinstance(exc, InterruptedGeneration) and fallback and fallback != model:
                model = fallback
                latest_error += f". Switching to {model}"
            if role and "output limit" in latest_error:
                options["token_limit"] *= 2
            if attempt + 1 >= max_attempts:
                break
            if on_retry:
                on_retry(attempt + 1, latest_error, "".join(chunks))
            messages = [
                *messages,
                {
                    "role": "user",
                    "content": (f"{latest_error}. Return the full HTML document only, with no fences." if page_only else
                                f"Your previous response was not a valid agent result: {latest_error}. "
                    "Return a shorter complete replacement. Only include essential changed files. "
                    'Return one JSON object with summary, title and files (path and content strings).'),
                },
            ]
    raise ValueError(
        f"Agent failed after {max_attempts} attempts: {latest_error}"
    )


def context_files(files, role, error=None):
    """Keep agent prompts below a reliable model context size."""
    prefixes = {
        "database-engineer": ("database/", "db/", "prisma/", "schema"),
        "backend-engineer": ("database/", "db/", "prisma/", "server/", "backend/", "api/"),
        "frontend-engineer": ("server/", "backend/", "api/", "client/", "frontend/"),
        "qa-engineer": (),
        "documentation-engineer": (),
        "deployment-engineer": (),
    }
    wanted = prefixes.get(role, ())
    manifests = {"dockerfile", "devforge.tests.json", "package.json", "requirements.txt", "pyproject.toml",
                 "pom.xml", "go.mod", "main.py", "server.js", "vite.config.js", "nginx.conf"}

    def priority(path):
        lower = path.lower()
        if error and path in error:
            return -1
        if PurePosixPath(lower).name in manifests:
            return 0
        return 1 if lower.startswith(wanted) else 2

    limit = {"qa-engineer": 16, "documentation-engineer": 6, "deployment-engineer": 10}.get(role, 12)
    if "index.html" in files and len(files) <= 3:
        return {k: v for k, v in files.items() if len(v) <= 64000}
    ordered = sorted(files, key=lambda path: (priority(path), path))
    return {path: files[path][:2800] for path in ordered[:limit]}


def align_test_files(files):
    """Resolve Python test paths against the generated source before packaging."""
    manifest = files.get("devforge.tests.json")
    if not manifest or not any(p.startswith("tests/") and p.endswith(".py") for p in files):
        return {}
    try:
        suites = json.loads(manifest)
    except ValueError:
        return {}
    if not isinstance(suites, dict):
        return {}
    changes = {}
    for key in ("unit", "integration"):
        args = suites.get(key)
        if not isinstance(args, list) or "pytest" not in args:
            continue
        for index, arg in enumerate(args):
            if isinstance(arg, str) and arg.startswith("tests."):
                target = arg.replace(".", "/") + ".py"
                if target in files:
                    args[index] = target
                    changes["devforge.tests.json"] = json.dumps(suites, indent=2) + "\n"
    dockerfile = files.get("Dockerfile", "")
    if (re.search(r"(?im)^FROM\s+python:", dockerfile)
            and len(re.findall(r"(?im)^FROM\s+", dockerfile)) == 1
            and not re.search(r"(?im)^(COPY|ADD)\s+(?:\./)?(?:tests/?|\./?)\s", dockerfile)):
        changes["Dockerfile"] = dockerfile.rstrip() + "\nCOPY tests/ ./tests/\n"
    return changes


def validation_checks(pid, files, runtime=False):
    imports = []
    yield "Application files", lambda: source_checks.check_files(files)
    yield "Source syntax and manifests", lambda: check_source(files, imports)
    yield "Relative imports", lambda: source_checks.check_imports(files, imports)
    if not runtime:
        return
    yield "Isolated image build", lambda: runner.build(pid, files)
    manifest = next((f["content"] for f in files if f["path"] == "devforge.tests.json"), "{}")
    for suite in ("unit", "integration"):
        def run_suite(key=suite):
            command = json.loads(manifest).get(key)
            if command is None:
                return "skipped"
            runner.test_command(pid, command)
        yield suite.title() + " tests", run_suite
    yield "Application startup and HTTP check", lambda: runner.restart(pid)


def repair_role(message):
    lower = message.lower()
    if "no module named 'tests'" in lower or "not importable: 'tests'" in lower:
        return "deployment-engineer"
    if any(x in lower for x in ("npm err", "vite", ".tsx", ".jsx", "client/src/")):
        return "frontend-engineer"
    if any(x in lower for x in ("requirements.txt", ".py", "pip install", "distribution found")):
        return "backend-engineer"
    if "dockerfile" in lower or "port 8080" in lower:
        return "deployment-engineer"
    return "qa-engineer"


def validate(pid, runtime=False):
    with database() as conn:
        project = conn.execute(
            'UPDATE "Project" SET status=\'validating\',validated=false,error=NULL,"validationStatus"=\'running\',"validationAttempts"="validationAttempts"+1,"updatedAt"=now() WHERE id=%s RETURNING *',
            (pid,),
        ).fetchone()
        files = source(conn, pid)
        run = insert(
            conn,
            "ValidationRun",
            projectId=pid,
            attempt=project["validationAttempts"],
            status="running",
        )
    error = None
    steps = []
    for name, action in validation_checks(pid, files, runtime):
        skipped = False
        started = monotonic()
        try:
            skipped = action() == "skipped"
        except Exception as exc:
            error = (name + ": " + (str(exc) or type(exc).__name__))[:3500]
        detail = error or ("No command configured in devforge.tests.json" if skipped else "Passed")
        with database() as conn:
            step = insert(
                conn,
                "ValidationStep",
                runId=run["id"],
                name=name,
                status="failed" if error else "skipped" if skipped else "passed",
                message=detail,
                durationMs=round((monotonic() - started) * 1000),
            )
            steps.append(step)
            log(
                conn,
                pid,
                name + ": " + detail,
                "validator",
                "error" if error else "info" if skipped else "success",
            )
        if error:
            break
    with database() as conn:
        # Only a real image build and HTTP startup can authorize runtime previews.
        verified = runtime and not error
        state = "failed" if error else "passed" if verified else "source_checked"
        if error and runtime and any(step["name"] == "Isolated image build" for step in steps):
            state = "runtime_failed"
        conn.execute(
            'UPDATE "ValidationRun" SET status=%s,error=%s,"completedAt"=now() WHERE id=%s',
            (state, error, run["id"]),
        )
        conn.execute(
            'UPDATE "Project" SET status=%s,validated=%s,"validationStatus"=%s,"validationError"=%s,"updatedAt"=now() WHERE id=%s',
            (
                "validation_failed" if state == "failed" else "completed",
                verified,
                state,
                error,
                pid,
            ),
        )
    return {
        "ok": not error,
        "validated": verified,
        "validationStatus": state,
        "attempts": run["attempt"],
        "issues": [{"title": "Validation failed", "detail": error}] if error else [],
        "logs": [s["message"] for s in steps],
    }


def resolve_role_model(settings, role, override=None):
    role_models = (settings or {}).get("roleModels") or {}
    chosen = role_models.get(role) or override or (settings or {}).get("defaultModel")
    if isinstance(chosen, str) and chosen.strip():
        return chosen.strip()[:120]
    return status()["model"]


def standalone_html(project):
    if project["stack"].lower() == "single html":
        return True
    text = project["description"].lower()
    return bool(project["stack"].lower() in ("auto", "html", "html/css/js")
            and re.search(r"\b(?:single[- ]file html|(?:one|single|standalone) (?:index\.)?html file)\b", text)
            and not re.search(r"\b(?:docker|fastapi|express|react|angular|vue|django)\b", text))


def planned_roles(project):
    if standalone_html(project):
        return ["frontend-engineer"]
    scope = (project["stack"] + " " + project["description"]).lower()
    skip = set()
    if not re.search(r"\bdocker(?:file)?\b", scope) or re.search(r"\b(?:no|without) docker", scope):
        skip.add("deployment-engineer")
    if any(t in scope for t in ("frontend only", "frontend-only", "static site", "static landing page")):
        skip.update(("database-engineer", "backend-engineer"))
    elif any(t in scope for t in ("backend only", "backend-only", "api only", "api-only")):
        skip.add("frontend-engineer")
    if "no database" in scope or "no db" in scope:
        skip.add("database-engineer")
    return [role for role, _, _ in ROLES if role not in skip]


def generate(pid, repair=None, retries=None, model=None, blueprint=None):
    if retries is None:
        retries = max(0, int(os.getenv("VALIDATION_AUTO_REPAIR_MAX_RETRIES", "2")))
    try:
        with database() as conn:
            project = conn.execute(
                'SELECT p.*, u.settings FROM "Project" p JOIN "User" u ON u.id=p."ownerId" WHERE p.id=%s',
                (pid,),
            ).fetchone()
            files = {f["path"]: f["content"] for f in source(conn, pid)}
            original = dict(files)
        user_settings = project.get("settings") or {}
        base_model = resolve_role_model(user_settings, "default", model)
        stack = project["stack"]
        if (stack or "auto").lower() == "auto" and re.search(r"\bfastapi\b", project["description"], re.I) and re.search(r"\breact\b", project["description"], re.I):
            stack = "React + FastAPI"
        contract = stack_contract(stack)
        if standalone_html(project):
            contract = {"layout": "One self-contained index.html with inline CSS and JavaScript, offline, no external assets, no network or storage required.", "required": ["index.html"]}
        summaries = []
        selected = {
            "backend": "backend-engineer",
            "frontend": "frontend-engineer",
            "docs": "documentation-engineer",
            "deployment": "deployment-engineer",
            "database": "database-engineer",
        }
        planned = planned_roles(project)
        roles = [r for r in ROLES if r[0] in planned or (repair and selected.get(repair["area"]) == r[0])]
        if repair and repair.get("automatic"):
            roles = [("frontend-engineer" if standalone_html(project) else repair_role(project.get("validationError") or ""), "Build repair",
                      "Fix the reported validation error. Preserve all existing test assertions and expected behavior. Change only affected files. Keep setup simple and runnable locally.")]
        if repair and repair["area"] in selected:
            roles = [item for item in roles if item[0] == selected[repair["area"]]]
        elif not repair:
            plan = project.get("buildPlan")
            with database() as conn:
                if not plan:
                    plan = {"model": model, "blueprint": blueprint, "roles": planned}
                    conn.execute('UPDATE "Project" SET "buildPlan"=%s WHERE id=%s', (Jsonb(plan), pid))
                done = conn.execute(
                    """SELECT role,output FROM "AgentRun" WHERE "projectId"=%s
                       AND status='completed' ORDER BY "createdAt" """, (pid,)
                ).fetchall()
            blueprint = plan["blueprint"]
            summaries.extend((r["output"] or "")[:1200] for r in done)
            completed = {r["role"] for r in done}
            roles = [r for r in roles if r[0] in plan["roles"] and r[0] not in completed]

        def execute_role(item):
            role, title, task = item
            agent_id = None
            try:
                role_model = resolve_role_model(user_settings, role, model)
                with database() as conn:
                    row = insert(
                        conn,
                        "AgentRun",
                        projectId=pid,
                        role=role,
                        displayName=title,
                        status="running",
                        progress=5,
                        startedAt=now(),
                        updatedAt=now(),
                    )
                    agent_id = row["id"]
                    log(
                        conn,
                        pid,
                        f"{title} started ({role_model})",
                        role,
                        aid=agent_id,
                    )
                if role in ("product-manager", "architect"):
                    task += " Put the concise plan and API contracts in summary. Return files: []."
                if role == "documentation-engineer":
                    task += " Only return README.md."
                if role in ("frontend-engineer", "backend-engineer", "database-engineer"):
                    task += " Return working implementation files, not a plan. Match the actual API paths, data types and package names. Include all imports and dependencies. Do not generate Docker files."
                if standalone_html(project):
                    task += (
                        " Preview has a sandboxed origin. Use inline controls for confirmation, errors and input. "
                        "Do not use alert(), confirm() or prompt(). Keep state in memory. If persistence is "
                        "requested, guard all storage access in try/catch and provide an in-memory fallback. "
                        "Render user input with textContent, never innerHTML. Implement time periods using their real dates. "
                        "Trace every requested interaction from the input to a visible result before responding. "
                        "For any target, budget or limit, show the remaining amount and an over-limit state. "
                        "Recompute derived values after inputs, additions and deletions."
                    )
                if role == "deployment-engineer":
                    task += " Leave README.md to the documentation agent."
                spec = {
                    "request": project["description"],
                    "stack": project["stack"],
                    "projectDecisions": project.get("memory", ""),
                    "preferredAppTheme": user_settings.get("theme", "light"),
                    "priorDecisions": summaries,
                    "validationError": project.get("validationError"),
                    "existingPaths": list(files),
                    "source": context_files(files, role, project.get("validationError")),
                    "fileContract": contract,
                }
                if blueprint and isinstance(blueprint, dict):
                    spec["blueprint"] = blueprint
                messages = [
                    {
                        "role": "system",
                        "content": task
                        + ' Return only JSON {"summary":"...", "title":"...", "files":[{"path":"relative/path","content":"full file text"}]}. Planning roles may return an empty file list. Respect fileContract exactly, preserve compatible existing files, and return complete content only for files you own or change. Keep the summary under 1200 characters. Do not wrap the JSON in markdown.',
                    },
                    {"role": "user", "content": json.dumps(spec)},
                ]
                page_only = standalone_html(project) and role == "frontend-engineer" and not repair
                if page_only:
                    messages[0]["content"] = task + (
                        " Return one complete compact HTML document from <!doctype html> through </html> "
                        "with a meaningful title, inline CSS and JS. No JSON, markdown or explanations. "
                        "Make every control work. Avoid repetitive markup and unnecessary libraries."
                    )
                last = monotonic()
                size = 0
                progress_attempt = 0
                progress_tail = ""

                def save_progress(delta, attempt):
                    nonlocal last, size, progress_attempt, progress_tail
                    if attempt != progress_attempt:
                        progress_attempt = attempt
                        progress_tail = ""
                        size = 0
                        with database() as conn:
                            conn.execute(
                                'UPDATE "AgentRun" SET status=\'running\',"updatedAt"=now() WHERE id=%s',
                                (agent_id,),
                            )
                    progress_tail = (progress_tail + delta)[-2000:]
                    size += len(delta)
                    if monotonic() - last >= 3:
                        with database() as conn:
                            conn.execute(
                                'UPDATE "AgentRun" SET progress=%s,output=%s,"updatedAt"=now() WHERE id=%s',
                                (
                                    min(90, 10 + size // 180),
                                    progress_tail,
                                    agent_id,
                                ),
                            )
                        last = monotonic()

                def save_format_retry(attempt, error, raw):
                    detail = (
                        f"Agent retry {attempt + 1}: {error}. "
                        "Requesting a shorter structured response."
                    )
                    with database() as conn:
                        conn.execute(
                            'UPDATE "AgentRun" SET status=\'queued\',progress=%s,output=%s,"updatedAt"=now() WHERE id=%s',
                            (min(95, 20 + attempt * 25), detail, agent_id),
                        )
                        log(conn, pid, detail, role, "warn", agent_id)

                required = {"deployment-engineer": "Dockerfile", "documentation-engineer": "README.md"}.get(role)
                if standalone_html(project) and role == "frontend-engineer":
                    required = "index.html"
                result = run_agent(
                    messages, save_progress, save_format_retry, model=role_model, role=role,
                    required=required if not files.get(required, "").strip() else None, page_only=page_only,
                )
                changes = {}
                summary = str(result.get("summary", ""))[:3000]
                with database() as conn:
                    for f in result.get("files", []):
                        try:
                            normalized = normalize_ai_path(f["path"])
                        except ValueError:
                            log(
                                conn,
                                pid,
                                f"Skipped invalid generated path: {f['path'][:120]}",
                                role,
                                "warn",
                                agent_id,
                            )
                            continue
                        if role == "documentation-engineer" and normalized != "README.md":
                            continue
                        if role == "deployment-engineer" and normalized == "README.md":
                            continue
                        save_file(conn, pid, normalized, f["content"])
                        changes[normalized] = f["content"]
                    if (role == "product-manager" or (standalone_html(project) and not repair)) and result.get("title"):
                        conn.execute(
                            'UPDATE "Project" SET title=%s WHERE id=%s',
                            (str(result["title"])[:80], pid),
                        )
                    conn.execute(
                        'UPDATE "AgentRun" SET status=\'completed\',progress=100,output=%s,"completedAt"=now(),"updatedAt"=now() WHERE id=%s',
                        (summary, agent_id),
                    )
                    log(
                        conn,
                        pid,
                        summary or title + " completed",
                        role,
                        "success",
                        agent_id,
                    )
                return summary[:1200], changes
            except Exception as exc:
                if agent_id:
                    detail = str(exc)[:2000] if isinstance(exc, (RuntimeError, ValueError)) else "Agent failed"
                    with database() as conn:
                        conn.execute(
                            """UPDATE "AgentRun" SET status='failed',error=%s,"updatedAt"=now(),
                               "completedAt"=now() WHERE id=%s""", (detail, agent_id)
                        )
                raise

        final_roles = []
        for item in roles:
            if item[0] in ("documentation-engineer", "deployment-engineer"):
                final_roles.append(item)
                continue
            summary, changes = execute_role(item)
            summaries.append(summary)
            files.update(changes)
        if final_roles:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(execute_role, final_roles))
            for _, changes in results:
                files.update(changes)
        with database() as conn:
            if standalone_html(project) and "index.html" in files and "README.md" not in files:
                files["README.md"] = "# Local preview\n\nOpen index.html in a browser. No installation is required.\n"
                save_file(conn, pid, "README.md", files["README.md"])
            conn.execute(
                """UPDATE "Project" SET title=%s WHERE id=%s AND title='Generating project'""",
                (project["description"].strip()[:80], pid),
            )
            for path, content in align_test_files(files).items():
                save_file(conn, pid, path, content)
                files[path] = content
                log(conn, pid, f"Aligned generated test paths in {path}", "validator")
            conn.execute('UPDATE "Project" SET "buildPlan"=NULL WHERE id=%s', (pid,))
            snapshot(conn, project, model=base_model)
        report = validate(pid)
        if repair:
            changed = sorted(
                path for path in files if files[path] != original.get(path)
            )
            with database() as conn:
                conn.execute(
                    'UPDATE "RepairRun" SET status=%s,"validationResult"=%s,"filesModified"=%s,"updatedAt"=now() WHERE id=%s',
                    (
                        "passed" if report["ok"] else "failed",
                        Jsonb(report),
                        Jsonb(changed),
                        repair["id"],
                    ),
                )
        if not report["ok"] and retries:
            message = (report.get("issues") or [{}])[0].get("detail", "")
            if any(
                marker in message.lower()
                for marker in (
                    "runner unavailable",
                    "timed out after",
                    "docker daemon",
                    "docker api",
                    "docker_engine",
                    "docker.sock",
                )
            ):
                return
            with database() as conn:
                claimed = conn.execute(
                    """UPDATE "Project" SET status='recovering' WHERE id=%s AND status='validation_failed' RETURNING id""",
                    (pid,),
                ).fetchone()
                if not claimed:
                    return
                next_repair = insert(
                    conn,
                    "RepairRun",
                    projectId=pid,
                    area="all",
                    model=base_model,
                    status="running",
                    updatedAt=now(),
                )
            next_repair["automatic"] = True
            generate(pid, next_repair, retries - 1, model=model)
    except Exception as exc:
        error = (
            str(exc)[:2000]
            if isinstance(exc, (RuntimeError, ValueError))
            else "Build failed while processing the project"
        )
        with database() as conn:
            conn.execute(
                'UPDATE "Project" SET status=\'failed\',error=%s,"updatedAt"=now() WHERE id=%s',
                (error, pid),
            )
            if repair:
                conn.execute(
                    'UPDATE "RepairRun" SET status=\'failed\',error=%s,"updatedAt"=now() WHERE id=%s',
                    (error, repair["id"]),
                )
            log(conn, pid, error, "system", "error")


def iterate_project(pid, instruction, target_area="all", model=None):
    """Apply an incremental feature/change request to existing project files."""
    try:
        with database() as conn:
            project = conn.execute(
                'SELECT p.*, u.settings FROM "Project" p JOIN "User" u ON u.id=p."ownerId" WHERE p.id=%s',
                (pid,),
            ).fetchone()
            if not project:
                return
            user_settings = project.get("settings") or {}
            role = {"frontend": "frontend-engineer", "database": "database-engineer",
                    "docs": "documentation-engineer", "deployment": "deployment-engineer"}.get(
                        target_area, "frontend-engineer" if standalone_html(project) else "backend-engineer")
            chosen_model = resolve_role_model(user_settings, role, model)
            files = {f["path"]: f["content"] for f in source(conn, pid)}
            if files:
                snapshot(
                    conn,
                    project,
                    notes=f"Pre-iteration: {instruction[:160]}",
                    model=chosen_model,
                )
            log(
                conn,
                pid,
                f"Incremental AI iteration started ({target_area}): {instruction[:240]}",
                "iterator",
            )
        context = {}
        remaining = 90000
        for name in sorted(files, key=lambda k: (k not in instruction, analyzer.classify_layer(k) != target_area, k)):
            if len(files[name]) <= remaining:
                context[name] = files[name]
                remaining -= len(files[name])
        spec = {
            "projectTitle": project["title"],
            "originalPrompt": project["description"],
            "projectDecisions": project.get("memory", ""),
            "stack": project["stack"],
            "targetArea": target_area,
            "changeRequest": instruction,
            "existingPaths": list(files),
            "source": context,
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a Senior Full-Stack Engineer applying an incremental change to an existing codebase. "
                    "Modify ONLY the files needed (and add new files if required) to fulfill the changeRequest cleanly "
                    "while preserving existing functionality. Return ONLY JSON: "
                    '{"summary":"...", "title":"...", "files":[{"path":"relative/path","content":"full updated file text"}]}. '
                    "Do not wrap the JSON in markdown."
                ),
            },
            {"role": "user", "content": json.dumps(spec)},
        ]
        result = run_agent(messages, model=chosen_model)
        updated_files = result.get("files", [])
        for f in updated_files:
            name = normalize_ai_path(f["path"])
            if name in files and name not in context:
                raise ValueError(f"Cannot replace {name} without its full contents. Edit it in Files.")
            if files.get(name) and not f["content"].strip():
                raise ValueError(f"Refusing to empty {name} during iteration.")
        saved_count = 0
        with database() as conn:
            for f in updated_files:
                try:
                    normalized = normalize_ai_path(f["path"])
                except ValueError:
                    log(
                        conn,
                        pid,
                        f"Skipped invalid path from iterator: {f['path'][:120]}",
                        "iterator",
                        "warn",
                    )
                    continue
                if files.get(normalized) == f["content"]:
                    continue
                save_file(conn, pid, normalized, f["content"])
                saved_count += 1
            if not saved_count:
                raise ValueError("The model returned no changes. Your files were preserved.")
            if saved_count:
                snapshot(
                    conn,
                    project,
                    notes=f"Iteration: {instruction[:160]}",
                    model=chosen_model,
                )
            conn.execute(
                'UPDATE "Project" SET status=\'validating\',validated=false,"validationStatus"=\'none\',"updatedAt"=now() WHERE id=%s',
                (pid,),
            )
            log(
                conn,
                pid,
                f"AI iteration updated {saved_count} file(s): {result.get('summary', '')[:300]}",
                "iterator",
                "success",
            )
        validate(pid)
    except Exception as exc:
        error = (
            str(exc)[:2000]
            if isinstance(exc, (RuntimeError, ValueError))
            else "Incremental AI iteration failed"
        )
        with database() as conn:
            conn.execute(
                'UPDATE "Project" SET status=\'failed\',error=%s,"updatedAt"=now() WHERE id=%s',
                (error, pid),
            )
            log(conn, pid, error, "iterator", "error")


def ai_assist_file(project, files, path, content, instruction, action="custom", model=None):
    """Propose an AI edit or companion test/doc file for a single file."""
    action_prompts = {
        "refactor": "Refactor this file for clarity, modularity, and best practices while preserving behavior.",
        "fix": "Find and fix bugs, edge cases, and potential runtime or security issues in this file.",
        "tests": "Generate a thorough, runnable unit/integration test file for this module.",
        "document": "Add clear docstrings/JSDoc comments and inline explanations for non-obvious logic.",
        "custom": "Follow the user's instruction accurately while preserving project conventions.",
    }
    layer_roles = {
        "frontend": "frontend-engineer",
        "database": "database-engineer",
        "tests": "qa-engineer",
        "docs": "documentation-engineer",
        "devops": "deployment-engineer",
    }
    role = layer_roles.get(analyzer.classify_layer(path), "backend-engineer")
    chosen_model = resolve_role_model(project.get("settings"), role, model)
    if len(content) > 90000:
        raise ValueError("File too large to edit safely. Split the file before requesting AI changes.")
    payload = {
        "projectTitle": project["title"],
        "stack": project["stack"],
        "targetPath": path,
        "projectDecisions": project.get("memory", ""),
        "action": action,
        "instruction": instruction or action_prompts.get(action, action_prompts["custom"]),
        "existingPaths": [f["path"] for f in files][:60],
        "fileContent": content,
    }
    messages = [
        {
            "role": "system",
            "content": (
                "You are an expert software engineer assistant. "
                + action_prompts.get(action, action_prompts["custom"])
                + " Return ONLY one JSON object (no markdown fences) with keys: "
                '"explanation" (concise summary of changes), '
                '"suggestedPath" (relative file path — keep targetPath unless action is "tests" where a test path is better), '
                '"updatedContent" (the complete file text).'
            ),
        },
        {"role": "user", "content": json.dumps(payload)},
    ]
    raw = "".join(deltas(messages, model=chosen_model, json_mode=True, token_limit=16384))
    parsed = parse_json_payload(raw)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("updatedContent"), str):
        raise ValueError("AI copilot did not return updatedContent")
    if len(parsed["updatedContent"].encode("utf8")) > 500_000:
        raise ValueError("Generated file exceeds 500 KB limit")
    suggested_path = normalize_ai_path(str(parsed.get("suggestedPath") or path))
    return {
        "explanation": str(parsed.get("explanation") or "Proposed update ready."),
        "suggestedPath": suggested_path,
        "updatedContent": parsed["updatedContent"],
        "model": chosen_model,
    }
