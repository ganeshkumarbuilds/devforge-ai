"""Run with python -m unittest discover -s tests from the server directory.

Set DEVFORGE_TEST_DATABASE_URL to a disposable PostgreSQL database. Each test
run creates its own isolated schema. Model replies and Docker are test doubles.
"""

import hashlib
import io
import json
import os
import unittest
import zipfile
from unittest.mock import patch
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql


@unittest.skipUnless(
    os.getenv("DEVFORGE_TEST_DATABASE_URL"), "Requires disposable PostgreSQL"
)
class ApiContractTest(unittest.TestCase):
    def setUp(self):
        url = os.environ["DEVFORGE_TEST_DATABASE_URL"]
        schema = "devforge_test_" + uuid4().hex
        conn = psycopg.connect(url, autocommit=True)
        self.addCleanup(conn.close)
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        self.addCleanup(
            conn.execute,
            sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)),
        )
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query), schema=schema)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DATABASE_URL": urlunsplit(parts._replace(query=urlencode(query))),
                    "OPENROUTER_API_KEY": "test-only",
                    "JWT_SECRET": "local-test-key-with-at-least-32-characters",
                },
            )
        )
        from app.main import app
        from app.migrate import migrate

        self.client = self.enterContext(TestClient(app))
        migrate()
        migrate()

    def register(self, name):
        r = self.client.post(
            "/api/auth/register",
            json={
                "email": f"{name}@example.test",
                "name": name,
                "password": "test-only-password",
            },
        )
        self.assertEqual(r.status_code, 201, r.text)
        return {
            "Authorization": "Bearer " + r.json()["token"],
            "X-Session-Token": r.headers["X-Session-Token"],
        }

    def test_authentication_field_errors(self):
        self.register("existing")
        credentials = {"email": "existing@example.test", "password": "wrong-password"}
        for route, payload, status, field in [
            ("register", {**credentials, "name": "Duplicate"}, 409, "email"),
            ("login", {**credentials, "email": "missing@example.test"}, 404, "email"),
            ("login", credentials, 401, "password"),
        ]:
            with self.subTest(route=route, status=status):
                response = self.client.post("/api/auth/" + route, json=payload)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["details"]["field"], field)
                self.assertTrue(response.json()["error"])

    def test_agent_format_recovery_and_context_budget(self):
        from app import workflow

        responses = iter(
            [
                ["I cannot format that response."],
                [
                    '{"title":"Recovered","summary":"Valid JSON",'
                    '"files":[{"path":"client/App.jsx","content":"export default null"}]}'
                ],
            ]
        )
        retries = []

        def model(messages, model=None, json_mode=False):
            self.assertEqual(json_mode, len(retries) > 0)
            yield from next(responses)

        with patch.object(workflow, "deltas", model):
            result = workflow.run_agent(
                [{"role": "user", "content": "Generate source"}],
                on_retry=lambda attempt, error, raw: retries.append((attempt, error)),
            )
        self.assertEqual(result["title"], "Recovered")
        self.assertEqual(len(retries), 1)

        source = {f"client/src/component-{index}.jsx": "x" * 5000 for index in range(40)}
        compact = workflow.context_files(source, "frontend-engineer")
        self.assertLessEqual(len(compact), 12)
        self.assertLessEqual(sum(map(len, compact.values())), 12 * 2800)

    @unittest.skipUnless(os.getenv("DEVFORGE_DOCKER_TESTS") == "1", "Requires Docker")
    def test_docker_preview_edits_and_recovery(self):
        from app import runner, workflow
        owner = self.register("preview")
        server = """from http.server import BaseHTTPRequestHandler, HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b'<html><head></head><body><form action="/echo" method="post"></form></body></html>')
    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)
HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
"""
        files = {
            "app/main.py": server,
            "README.md": "Echo forms",
            "Dockerfile": 'FROM python:3.11-slim\nWORKDIR /web\nCOPY app ./app\nCMD ["python","app/main.py"]',
            "devforge.tests.json": json.dumps({
                "unit": ["python", "-m", "py_compile", "app/main.py"],
                "integration": ["python", "-c", "import pathlib; assert pathlib.Path('app/main.py').exists()"],
            }),
        }
        response = json.dumps({"title": "Echo", "files": [
            {"path": path, "content": content} for path, content in files.items()
        ]})
        with patch.object(workflow, "deltas", return_value=[response]):
            created = self.client.post("/api/projects/generate", headers=owner,
                json={"stack": "Python", "prompt": "Build a form echo service with no database"})
        pid = created.json()["project"]["id"]
        path = "/api/projects/" + pid

        def clean():
            runner.stop(pid)
            try:
                runner.docker("image", "rm", runner.resource(pid))
            except RuntimeError:
                pass
        self.addCleanup(clean)
        state = self.client.get(path, headers=owner).json()
        self.assertTrue(state["validation"]["ok"], state["validation"]["issues"])
        self.assertFalse(state["project"]["validated"])
        with patch.object(runner, "available", return_value=False):
            self.assertEqual(self.client.post(path + "/validate?runtime=true", headers=owner).status_code, 503)
            self.assertEqual(self.client.get(path + "/download", headers=owner).status_code, 200)
        checked = self.client.post(path + "/validate?runtime=true", headers=owner).json()
        self.assertTrue(checked["validated"], checked)
        state = self.client.get(path, headers=owner).json()
        self.assertEqual([step["status"] for step in state["validation"]["latestRun"]["steps"]], ["passed"] * 7)
        status = self.client.get(path + "/preview/status", headers=owner).json()
        preview = status["url"] + "/"
        self.assertEqual(self.client.get(preview).status_code, 403)
        page = self.client.get(preview, params={"token": status["token"], "inspect": 1})
        self.assertIn("devforge-element", page.text)
        self.assertIn(preview + "echo", page.text)
        check = self.client.options(preview + "echo", headers={
            "Origin": "null", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        self.assertEqual(check.status_code, 204)
        body = {"example": "hello"}
        echo = self.client.post(preview + "echo", params={"token": status["token"]},
                                headers={"Origin": "null"}, json=body)
        self.assertEqual(echo.json(), body)
        self.assertEqual(echo.headers["access-control-allow-origin"], "null")
        self.assertEqual(self.client.post(path + "/preview/stop", headers=owner).status_code, 200)
        self.assertEqual(self.client.post(path + "/preview/start", headers=owner).status_code, 200)
        for endpoint in ("download", "export/logs", "export/docs?format=pdf", "export/deployment",
                         "preview/logs", "logs", "architecture", "repairs"):
            self.assertEqual(self.client.get(path + "/" + endpoint, headers=owner).status_code, 200, endpoint)
        edit = {"path": "app/main.py", "content": "def broken(:", "base": server}
        self.assertEqual(self.client.put(path + "/files", headers=owner, json=edit).status_code, 200)
        self.assertEqual(self.client.get(path + "/download", headers=owner).status_code, 409)
        self.assertFalse(self.client.post(path + "/validate", headers=owner).json()["ok"])
        versions = self.client.get(path + "/versions", headers=owner).json()["versions"]
        self.assertGreaterEqual(len(versions), 2)
        restore = path + "/versions/" + versions[0]["id"] + "/restore"
        self.assertEqual(self.client.post(restore, headers=owner).status_code, 200)
        self.assertEqual(self.client.get(path + "/download", headers=owner).status_code, 200)

    def test_account_chat_tools_and_review(self):
        from app import ai, reviews
        headers = self.register("alice")
        client = self.client
        for route in ("auth/me", "auth/sessions", "ai/status", "ai/models", "ai-tools",
                      "projects/stats", "projects/status", "health"):
            self.assertEqual(client.get("/api/" + route, headers=headers).status_code, 200, route)
        result = client.patch("/api/auth/profile", headers=headers, json={"name": "Alice Example"})
        self.assertEqual(result.json()["user"]["name"], "Alice Example")
        result = client.patch("/api/auth/settings", headers=headers, json={"theme": "dark"})
        self.assertEqual(result.json()["settings"]["theme"], "dark")
        with patch.object(ai, "deltas", return_value=['{"enhancedPrompt":"Build a calendar"}']):
            result = client.post("/api/ai/enhance-prompt", headers=headers, json={"prompt": "Calendar app"})
            self.assertEqual(result.json()["blueprint"]["enhancedPrompt"], "Build a calendar")
            streamed = client.post("/api/ai/enhance-prompt", headers=headers, json={"prompt": "Calendar app", "stream": True})
            events = [json.loads(line[6:]) for line in streamed.text.splitlines() if line.startswith("data: ")]
            self.assertEqual(events[0]["received"], 0)
            self.assertTrue(events[-1]["done"])
            self.assertEqual(events[-1]["blueprint"], result.json()["blueprint"])
        with patch.object(ai, "deltas", return_value=['{"enhancedPrompt":false}']):
            failed = client.post("/api/ai/enhance-prompt", headers=headers, json={"prompt": "Calendar app", "stream": True})
            self.assertIn("error", json.loads(failed.text.strip().splitlines()[-1][6:]))
        chat = "/api/chat/conversations"
        cid = client.post(chat, headers=headers, json={"title": "Example"}).json()["conversation"]["id"]
        path = chat + "/" + cid
        with patch.object(ai, "deltas", return_value=["Hello", " world"]):
            result = client.post(path + "/messages", headers=headers, json={"content": "Hi"})
            self.assertIn("Hello world", result.text)
            tool = client.get("/api/ai-tools", headers=headers).json()["tools"][0]["id"]
            result = client.post("/api/ai-tools/run", headers=headers,
                json={"tool": tool, "messages": [{"role": "user", "content": "Example"}]})
            self.assertIn("Hello world", result.text)
        self.assertEqual(len(client.get(path, headers=headers).json()["messages"]), 2)
        self.assertEqual(client.patch(path, headers=headers, json={"title": "Renamed"}).status_code, 200)
        self.assertEqual(client.delete(path, headers=headers).status_code, 200)
        with patch.object(reviews, "deltas", return_value=['{"summary":"Reviewed","findings":[]}']):
            upload = client.post("/api/reviews/upload", headers=headers,
                                 files={"files": ("example.py", b"print(42)")})
        review = "/api/reviews/" + upload.json()["review"]["id"]
        self.assertEqual(client.get(review, headers=headers).json()["review"]["status"], "completed")
        self.assertTrue(client.get(review + "/export/pdf", headers=headers).content.startswith(b"%PDF"))
        self.assertEqual(client.delete(review, headers=headers).status_code, 200)
        self.assertEqual(client.post("/api/auth/logout", headers=headers).status_code, 200)
        self.assertEqual(client.get("/api/auth/me", headers=headers).status_code, 401)

    def test_dashboard_iteration_and_version_diff(self):
        from app import workflow, runner
        owner = self.register("iteration")
        files = [{"path": "index.html", "content": "<h1>Test</h1>"},
                 {"path": "README.md", "content": "First version"}]
        with patch.object(workflow, "deltas", return_value=[json.dumps({"files": files})]), patch.object(
            runner, "build"
        ), patch.object(runner, "restart"):
            created = self.client.post("/api/projects/generate", headers=owner,
                json={"prompt": "Build a static site", "stack": "React"})
        path = "/api/projects/" + created.json()["project"]["id"]
        self.client.patch(path, headers=owner, json={"title": "Atlas"})
        self.assertTrue(self.client.patch(path + "/favorite", headers=owner).json()["favorite"])
        self.assertEqual(self.client.get("/api/projects?search=Atlas", headers=owner).json()["total"], 1)
        self.client.put(path + "/memory", headers=owner, json={"previous": "", "memory": "Use React"})
        files[1]["content"] = "Second version"
        with patch.object(workflow, "deltas", return_value=[json.dumps({"files": files})]) as model:
            result = self.client.post(path + "/iterate", headers=owner,
                                      json={"prompt": "Update the readme", "area": "docs"})
            self.assertEqual(result.status_code, 202, result.text)
            self.assertIn("Use React", model.call_args.args[0][1]["content"])
        versions = self.client.get(path + "/versions", headers=owner).json()["versions"]
        diff = path + "/versions/" + versions[-1]["id"] + "/diff/" + versions[0]["id"]
        self.assertEqual(self.client.get(diff, headers=owner).json()["stats"]["modified"], 1)
        with patch.object(runner, "stop"):
            self.assertEqual(self.client.delete(path, headers=owner).status_code, 200)
        self.assertEqual(self.client.get(path, headers=owner).status_code, 404)

    def test_memory_editor_and_deployment(self):
        from app import workflow, artifacts
        owner = self.register("workspace")
        with patch.object(workflow, "generate"):
            created = self.client.post("/api/projects/generate", headers=owner,
                json={"prompt": "Create a small example", "stack": "Python"})
        pid = created.json()["project"]["id"]
        path = "/api/projects/" + pid
        from app.db import database
        with database() as conn:
            conn.execute("""UPDATE "Project" SET status='completed' WHERE id=%s""", (pid,))
        decision = {"memory": "Keep the API versioned", "previous": ""}
        self.assertEqual(self.client.put(path + "/memory", headers=owner, json=decision).status_code, 200)
        self.assertEqual(self.client.put(path + "/memory", headers=owner, json=decision).status_code, 409)
        graph = self.client.get(path + "/architecture", headers=owner).json()
        self.assertEqual(graph["memory"], decision["memory"])
        edit = {"path": "main.py", "content": "x = 1", "base": None}
        self.assertEqual(self.client.put(path + "/files", headers=owner, json=edit).status_code, 200)
        self.assertEqual(self.client.put(path + "/files", headers=owner, json=edit).status_code, 409)
        with patch.object(workflow, "ai_assist_file", return_value={
            "suggestedPath": "main.py", "updatedContent": "x = 2"
        }):
            proposal = self.client.post(path + "/files/ai-assist", headers=owner,
                json={**edit, "base": edit["content"], "action": "fix"}).json()
        self.assertIn("+x = 2", proposal["diff"])
        self.assertEqual(proposal["base"], edit["content"])
        with patch.object(artifacts.httpx, "Client") as mock_client:
            client = mock_client.return_value.__enter__.return_value
            client.get.return_value.raise_for_status.return_value.json.return_value = [
                {"deploy": {"id": "dep-test", "status": "live"}}
            ]
            result = self.client.post(path + "/render", headers=owner,
                json={"token": "test-only", "service": "srv-test", "action": "status"})
            self.assertEqual(result.json()["deploys"][0]["status"], "live")
            client.post.assert_not_called()
            client.post.return_value.raise_for_status.return_value.json.return_value = {
                "id": "dep-sample", "status": "created"
            }
            for action in ("deploy", "a" * 40):
                result = self.client.post(path + "/render", headers=owner,
                    json={"token": "test-only", "service": "srv-test", "action": action})
                self.assertEqual(result.json()["deploys"][0]["status"], "created")
                self.assertEqual(client.post.call_args.kwargs["json"],
                                 {} if action == "deploy" else {"commitId": action})
            client.get.return_value.raise_for_status.return_value.json.side_effect = [
                {"ownerId": "owner-test", "serviceDetails": {"healthCheckPath": "/health"}},
                {"logs": [{"timestamp": "now", "message": "Ready"}]},
            ]
            result = self.client.post(path + "/render", headers=owner,
                json={"token": "test-only", "service": "srv-test", "action": "logs"})
            self.assertEqual(result.json()["healthPath"], "/health")
            self.assertEqual(result.json()["logs"][0]["message"], "Ready")

    def test_abandoned_projects_unlock_without_interrupting_active_jobs(self):
        from app import db, workflow
        owner = self.register("abandoned")
        other = self.register("unrelated")
        with patch.object(workflow, "generate"):
            created = self.client.post("/api/projects/generate", headers=owner,
                                       json={"prompt": "Build an app"})
        pid = created.json()["project"]["id"]
        path = "/api/projects/" + pid
        with db.database() as conn:
            workflow.save_file(conn, pid, "index.html", "<p>saved</p>")
            conn.execute("""UPDATE "Project" SET status='recovering',"updatedAt"=now()-interval '3 hours'
                            WHERE id=%s""", (pid,))
            workflow.log(conn, pid, "active")
        self.assertEqual(self.client.get(path, headers=owner).json()["project"]["status"], "recovering")
        self.assertEqual(self.client.delete(path, headers=owner).status_code, 409)
        with db.database() as conn:
            conn.execute("""UPDATE "BuildLog" SET "createdAt"=now()-interval '3 hours'
                            WHERE "projectId"=%s""", (pid,))
        self.client.get("/api/projects", headers=other)
        with db.database() as conn:
            self.assertEqual(conn.execute('SELECT status FROM "Project" WHERE id=%s', (pid,)).fetchone()["status"], "recovering")
        result = self.client.get("/api/projects", headers=owner).json()
        self.assertEqual(result["projects"][0]["status"], "failed")
        self.assertTrue(self.client.post(path + "/validate", headers=owner).json()["ok"])
        self.assertEqual(self.client.get(path, headers=owner).json()["files"][0]["content"], "<p>saved</p>")

    def test_source_to_review_and_static_delivery(self):
        from app import workflow, reviews, runner
        owner = self.register("delivery")
        other = self.register("outsider")
        html = "<!doctype html><html><title>Launch</title><button>Add</button></html>"
        with patch.object(workflow, "deltas", return_value=[html]) as model, patch.object(
            runner, "docker", side_effect=AssertionError("Unexpected Docker")
        ):
            created = self.client.post("/api/projects/generate", headers=owner,
                json={"prompt": "Build a simple launcher", "stack": "Single HTML"})
            pid = created.json()["project"]["id"]
            path = "/api/projects/" + pid
            self.assertEqual(model.call_count, 1)
            workspace = self.client.get(path, headers=owner).json()
            self.assertEqual(workspace["project"]["title"], "Launch")
            self.assertNotIn("content", workspace["fileTree"][0])
            self.assertIn(html, [f["content"] for f in workspace["files"]])
            stream = self.client.get(path + "/events", headers=owner).text
            self.assertIn('"finished"', stream)
            self.assertIn('"frontend-engineer"', stream)
            self.assertEqual(self.client.get(path + "/deployment", headers=owner).json()["kind"], "static")
            pack = self.client.get(path + "/export/deployment", headers=owner)
            with zipfile.ZipFile(io.BytesIO(pack.content)) as archive:
                self.assertEqual(archive.namelist(), ["index.html"])
                self.assertEqual(archive.read("index.html").decode(), html)
            audit = "/api/reviews/project/" + pid
            self.assertEqual(self.client.post(audit, headers=other).status_code, 404)
            with patch.object(reviews, "deltas", return_value=['{"summary":"Review", "findings":[]}']):
                result = self.client.post(audit, headers=owner)
            self.assertEqual(result.status_code, 202, result.text)
            review = "/api/reviews/" + result.json()["review"]["id"]
            detail = self.client.get(review, headers=owner).json()["review"]
            self.assertEqual(detail["status"], "completed", detail.get("error"))
            self.assertEqual(len(detail["files"]), 2)
            self.assertEqual(self.client.get(review, headers=other).status_code, 404)
            listing = self.client.get("/api/reviews", headers=owner).json()["reviews"][0]
            self.assertNotIn("results", listing)
            self.assertEqual(listing["fileCount"], 2)
            self.assertTrue(self.client.get(review + "/export/pdf", headers=owner).content.startswith(b"%PDF"))
            self.assertEqual(self.client.post(path + "/rebuild", headers=owner).status_code, 202)
            versions = self.client.get(path + "/versions", headers=owner).json()["versions"]
            self.assertTrue(any("before rebuild" in (v["notes"] or "") for v in versions))

    def test_account_preferences_and_session_lifecycle(self):
        owner = self.register("prefs")
        api = "/api/auth"
        result = self.client.patch(api + "/profile", headers=owner, json={"name":"Test User"})
        self.assertEqual(result.json()["user"]["name"], "Test User")
        prefs = {"defaultStack":"Single HTML", "theme":"dark", "roleModels":{"frontend-engineer":"demo"}}
        self.client.patch(api + "/settings", headers=owner, json={"settings":prefs})
        self.assertEqual(self.client.get(api + "/me", headers=owner).json()["user"]["settings"], prefs)
        sessions = self.client.get(api + "/sessions", headers=owner).json()
        self.assertEqual(sessions["currentId"], sessions["sessions"][0]["id"])
        change = {"currentPassword":"incorrect","newPassword":"example-password-2"}
        self.assertEqual(self.client.post(api + "/change-password", headers=owner,json=change).status_code, 400)
        self.assertEqual(self.client.get(api + "/me", headers=owner).status_code, 200)
        change["currentPassword"] = "test-only-password"
        self.assertEqual(self.client.post(api + "/change-password", headers=owner,json=change).status_code, 200)
        self.assertEqual(self.client.get(api + "/me", headers=owner).status_code, 401)
        auth = self.client.post(api + "/login", json={"email":"prefs@example.test","password":change["newPassword"]}).json()
        headers = {"Authorization":"Bearer " + auth["token"], "X-Session-Token":auth["sessionToken"]}
        active = self.client.get(api + "/sessions", headers=headers).json()
        self.assertEqual(len(active["sessions"]), 1)
        self.client.delete(api + "/sessions/" + active["currentId"], headers=headers)
        self.assertEqual(self.client.get(api + "/me", headers=headers).status_code, 401)

    def test_tool_catalog_and_bad_stream(self):
        from app import ai
        owner = self.register("tools")
        tools = self.client.get("/api/ai-tools", headers=owner).json()["tools"]
        self.assertGreater(len(tools), 0)
        for tool in tools:
            self.assertNotIn("systemPrompt", tool)
            with patch.object(ai, "deltas", return_value=["First", " second"]) as model:
                r = self.client.post("/api/ai-tools/run", headers=owner,
                    json={"tool":tool["id"],"messages":[{"role":"user","content":"Example"}]})
                self.assertIn("First second",r.text,tool["id"])
                self.assertEqual(model.call_args.args[0][0]["role"], "system")
        with patch.object(ai, "deltas", side_effect=RuntimeError("provider unavailable")):
            r = self.client.post("/api/ai-tools/run", headers=owner,
                json={"tool":tools[0]["id"],"messages":[{"role":"user","content":"test"}]})
            self.assertIn("provider unavailable",r.text)
            self.assertNotIn('"done": true',r.text)

    def test_standalone_html_without_docker(self):
        from app import workflow, runner
        owner = self.register("counter")
        html = "<button>Count</button><script>let count = 0</script>"
        payload = {"title": "Counter", "files": [{"path": "index.html", "content": html}]}
        with patch.object(runner, "docker", side_effect=AssertionError("Docker called")), patch.object(
            workflow, "deltas", return_value=[json.dumps(payload)]
        ) as model:
            self.assertEqual(self.client.get("/api/projects/status", headers=owner).json()["validationMode"], "source")
            created = self.client.post("/api/projects/generate", headers=owner,
                json={"prompt": "Build a counter in a single HTML file"})
            path = "/api/projects/" + created.json()["project"]["id"]
            data = self.client.get(path, headers=owner).json()
            self.assertEqual(data["project"]["title"], "Counter")
            self.assertEqual(data["project"]["validationStatus"], "source_checked")
            self.assertEqual(model.call_count, 1)
            self.assertEqual(len(data["validation"]["latestRun"]["steps"]), 3)
            result = self.client.get(path + "/download", headers=owner)
            with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
                self.assertEqual(archive.read("counter/index.html").decode(), html)
            edit = {"path": "index.html", "content": "<script>let = ;</script>", "base": html}
            self.assertEqual(self.client.put(path + "/files", headers=owner, json=edit).status_code, 200)
            self.assertFalse(self.client.post(path + "/validate", headers=owner).json()["ok"])
            self.assertEqual(self.client.get(path + "/download", headers=owner).status_code, 409)

    def test_resume_keeps_completed_work(self):
        from app import runner, workflow
        owner = self.register("resume")
        payload = json.dumps({"summary": "Plan", "files": [
            {"path": "README.md", "content": "Read me"},
            {"path": "index.html", "content": "<h1>Test</h1>"},
        ]})
        with patch.object(workflow, "deltas", side_effect=[[payload], RuntimeError("offline")]):
            created = self.client.post("/api/projects/generate", headers=owner,
                json={"prompt": "Create a static site", "stack": "React"})
        path = "/api/projects/" + created.json()["project"]["id"]
        with patch.object(workflow, "deltas", return_value=[payload]) as model, patch.object(
            runner, "build"
        ), patch.object(runner, "restart"):
            response = self.client.post(path + "/resume", headers=owner)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(model.call_count, 4)
        self.assertEqual(self.client.post(path + "/resume", headers=owner).status_code, 409)
        self.assertTrue(self.client.get(path, headers=owner).json()["validation"]["ok"])

    def test_automatic_repair_runs_one_agent_and_revalidates(self):
        from app import runner, workflow

        owner = self.register("repair")
        def source(content):
            return [json.dumps({"files": [{"path": "app.py", "content": content},
                                          {"path": "README.md", "content": "Example"}]})]
        responses = [source("def broken(:")] * 7 + [source("print(42)")]
        with patch.object(workflow, "deltas", side_effect=responses) as model, patch.object(
            runner, "build", side_effect=AssertionError("No image expected")
        ) as build:
            created = self.client.post(
                "/api/projects/generate", headers=owner,
                json={"prompt": "Generate a test app", "stack": "Python"},
            )
        pid = created.json()["project"]["id"]
        data = self.client.get(f"/api/projects/{pid}", headers=owner).json()
        self.assertEqual(model.call_count, 8)
        build.assert_not_called()
        self.assertIn("app.py", model.call_args.args[0][-1]["content"])
        self.assertTrue(data["validation"]["ok"])

    def test_project_lifecycle_and_ownership(self):
        from app import runner, workflow

        owner = self.register("owner")
        other = self.register("other")

        def model(messages, **_kwargs):
            yield json.dumps(
                {
                    "title": "Fixture",
                    "summary": "Done",
                    "files": [
                        {"path": "README.md", "content": "source bytes"},
                        {"path": "index.html", "content": "<h1>Test</h1>"},
                    ],
                }
            )

        with patch.object(workflow, "deltas", model), patch.object(
            runner, "build"
        ), patch.object(runner, "restart"):
            created = self.client.post(
                "/api/projects/generate",
                headers=owner,
                json={"prompt": "Generate a fixture project", "stack": "Python"},
            )
        self.assertEqual(created.status_code, 202, created.text)
        path = "/api/projects/" + created.json()["project"]["id"]
        project = self.client.get(path, headers=owner).json()
        self.assertEqual(
            project["project"]["status"], "completed", project["project"]["error"]
        )
        self.assertEqual(len(project["agents"]), 7)
        self.assertFalse(project["project"]["validated"])
        self.assertEqual(project["project"]["validationStatus"], "source_checked")
        self.assertEqual(self.client.post(path + "/preview/start", headers=owner).status_code, 409)
        self.assertEqual(self.client.post(path + "/validate?runtime=true", headers=owner).status_code, 409)
        self.assertTrue(project["validation"]["ok"])
        response = self.client.get(path + "/download", headers=owner)
        self.assertEqual(
            response.status_code, 200, response.text[:100] if response.is_error else ""
        )
        self.assertEqual(
            response.headers["X-Archive-SHA256"],
            hashlib.sha256(response.content).hexdigest(),
        )
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            root = "fixture/"
            self.assertEqual(archive.read(root + "README.md"), b"source bytes")
            manifest = json.loads(archive.read(root + "DEVFORGE_MANIFEST.json"))
            self.assertEqual(manifest["project"]["stack"], "Python")
            self.assertFalse(manifest["validated"])
            self.assertEqual(manifest["validationStatus"], "source_checked")
            self.assertIn("README.md", [f["path"] for f in manifest["files"]])
        self.assertEqual(
            self.client.get(path + "/download", headers=other).status_code, 404
        )
        self.assertEqual(
            self.client.get("/api/public/overview").json()["counts"]["projects"], 1
        )
        self.client.post("/api/auth/logout", headers=owner)
        self.assertEqual(
            self.client.get("/api/auth/me", headers=owner).status_code, 401
        )
