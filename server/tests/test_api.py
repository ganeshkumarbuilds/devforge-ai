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

    def test_automatic_repair_runs_one_agent_and_revalidates(self):
        from app import runner, workflow

        owner = self.register("repair")
        response = json.dumps({"files": [
            {"path": "Dockerfile", "content": "FROM scratch"},
            {"path": "README.md", "content": "Example"},
        ]})
        with patch.object(workflow, "deltas", return_value=[response]) as model, patch.object(
            runner, "build", side_effect=[RuntimeError("broken Dockerfile"), None]
        ) as build, patch.object(runner, "restart"):
            created = self.client.post(
                "/api/projects/generate", headers=owner,
                json={"prompt": "Generate a test app", "stack": "Python"},
            )
        pid = created.json()["project"]["id"]
        data = self.client.get(f"/api/projects/{pid}", headers=owner).json()
        self.assertEqual(model.call_count, 9)
        self.assertEqual(build.call_count, 2)
        self.assertIn("broken Dockerfile", model.call_args.args[0][-1]["content"])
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
                        {"path": "Dockerfile", "content": "FROM scratch"},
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
        self.assertEqual(len(project["agents"]), 8)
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
