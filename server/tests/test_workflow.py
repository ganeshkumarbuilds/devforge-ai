import json
import unittest
from unittest.mock import patch

from app import workflow


class AgentResponseTest(unittest.TestCase):
    def test_generated_control_retry(self):
        broken = """<html><input id="budget"><script>
        const budgetInput = document.getElementById('budget');
        </script></html>"""
        fixed = broken.replace("</script>", "budgetInput.oninput = () => document.title = budgetInput.value;</script>")
        with patch.object(workflow, "deltas", side_effect=[[broken], [fixed]]) as model:
            result = workflow.run_agent([], page_only=True, role="frontend-engineer")
        self.assertIn("Unused control #budget", model.call_args.args[0][-1]["content"])
        self.assertEqual(result["files"][0]["content"], fixed)
        for page in [broken.replace("<input", '<input name="amount"'),
                     broken.replace("</script>", "document.querySelectorAll('input');</script>"),
                     broken.replace("<script>", '<script src="app.js"></script><script>')]:
            workflow.source_checks.check_generated_page(page)

    def test_stack_contract_uses_conventional_fastapi_react_layout(self):
        contract = workflow.stack_contract("React + Vite, FastAPI, PostgreSQL")
        self.assertIn("client/package.json", contract["required"])
        self.assertIn("server/app/main.py", contract["required"])
        self.assertNotIn("Dockerfile", contract["required"])

    def test_parses_fenced_json_and_json_with_leading_commentary(self):
        result = {
            "summary": "Created a page",
            "title": "Sample",
            "files": [{"path": "index.html", "content": "<h1>Hi</h1>"}],
        }

        self.assertEqual(
            workflow.parse_agent_result(
                "```json\n" + json.dumps(result) + "\n```"
            ),
            result,
        )
        self.assertEqual(
            workflow.parse_agent_result("Here is the result:\n" + json.dumps(result)),
            result,
        )

    def test_rejects_invalid_file_entries(self):
        with self.assertRaisesRegex(ValueError, "path and content"):
            workflow.parse_agent_result('{"files":[{"path":"index.html"}]}')

    def test_interrupted_output_is_discarded_and_missing_dockerfile_retried(self):
        def interrupted():
            yield '{"files":'
            raise workflow.InterruptedGeneration("connection lost")

        result = {"files": [{"path": "./Dockerfile", "content": "FROM scratch"}]}
        replies = [interrupted(), iter(['{"files":[]}']), iter([json.dumps(result)])]
        with patch.dict(workflow.os.environ, AGENT_FORMAT_MAX_ATTEMPTS="3"), patch.object(
            workflow, "deltas", side_effect=replies
        ) as model:
            self.assertEqual(
                workflow.run_agent([], role="deployment-engineer", required="Dockerfile"),
                result,
            )
        self.assertTrue(model.call_args_list[0].kwargs["json_mode"])
        self.assertIn("Missing nonempty Dockerfile", model.call_args.args[0][-1]["content"])

    def test_docker_build_keeps_diagnostic_before_long_stack_trace(self):
        with patch.object(workflow.runner.subprocess, "run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = (
                "No matching distribution found for uicorn\n"
                "ERROR: failed to build: exit code 1\n" + "stack trace" * 500
            )
            with self.assertRaisesRegex(RuntimeError, "No matching distribution"):
                workflow.runner.docker("build", ".")

    def test_python_test_packaging_is_idempotent(self):
        files = {
            "Dockerfile": "FROM python:3.11-slim\nCOPY app ./app",
            "tests/test_api.py": "def test_example(): pass",
            "devforge.tests.json": '{"unit":["python","-m","pytest","tests.test_api"]}',
        }
        files.update(workflow.align_test_files(files))
        self.assertIn("COPY tests/ ./tests/", files["Dockerfile"])
        self.assertIn("tests/test_api.py", files["devforge.tests.json"])
        self.assertEqual(workflow.align_test_files(files), {})

    def test_scope_and_validation(self):
        roles = workflow.planned_roles({"stack": "React", "description": "Frontend only"})
        self.assertNotIn("backend-engineer", roles)
        self.assertNotIn("database-engineer", roles)
        with self.assertRaisesRegex(ValueError, "main.py"):
            workflow.check_source([{"path": "main.py", "content": "def (:"}])
        self.assertEqual(workflow.repair_role("main.py: syntax error"), "backend-engineer")
        checks = dict(workflow.validation_checks("test", [], runtime=True))
        self.assertEqual(checks["Unit tests"](), "skipped")

    def test_source_checks_reject_broken_projects_without_running_commands(self):
        def check(source):
            files = [{"path": path, "content": content} for path, content in source.items()]
            for _, action in workflow.validation_checks("local", files):
                action()

        with patch.object(workflow.runner, "docker", side_effect=AssertionError("Docker called")):
            check({"src/App.tsx": "import {n} from './model.js'; export default () => <div>{n}</div>",
                   "src/model.ts": "export const n: number = 3"})
            check({"index.html": "<h1>Hello</h1>"})
            for source, error in [
                ({"README.md": "Plan", "tests/test_add.py": "pass"}, "application source"),
                ({"src/App.jsx": "export default () => <div>"}, "Syntax error"),
                ({"main.py": "from .missing import x"}, "missing relative import"),
                ({"src/a.js": "import './absent.js'"}, "absent.js"),
                ({"package.json": "[]", "app.js": "const a=1"}, "package.json"),
                ({"app.py": "return 42"}, "app.py"),
            ]:
                with self.subTest(source=source), self.assertRaisesRegex(ValueError, error):
                    check(source)

    def test_planner_expands_budget_only_after_truncation(self):
        replies = [workflow.InterruptedGeneration("Model reached its output limit"),
                   iter(['{"summary":"Plan","files":[]}'])]
        with patch.object(workflow, "deltas", side_effect=replies) as model:
            workflow.run_agent([], role="architect")
        first, second = model.call_args_list
        self.assertGreater(second.kwargs["token_limit"], first.kwargs["token_limit"])

    def test_deployment_sees_manifests_and_failing_file_before_components(self):
        files = {f"client/src/{i}.jsx": "component" for i in range(30)}
        files["server/requirements.txt"] = "fastapi"
        files["server/routes.py"] = "routes"
        context = workflow.context_files(files, "deployment-engineer", "server/routes.py:5")
        self.assertIn("server/requirements.txt", context)
        self.assertIn("server/routes.py", context)

    def test_retries_invalid_response_once(self):
        result = {"summary": "Created a page", "title": "Sample", "files": []}
        responses = [
            iter(["not JSON"]),
            iter([json.dumps(result)]),
        ]
        progress = []

        with patch.object(workflow, "deltas", side_effect=responses) as deltas:
            parsed = workflow.run_agent(
                [{"role": "user", "content": "Build a page"}],
                lambda delta, attempt: progress.append((delta, attempt)),
            )

        self.assertEqual(parsed, result)
        self.assertEqual(deltas.call_count, 2)
        self.assertIn("not a valid agent result", deltas.call_args.args[0][-1]["content"])
        self.assertEqual(progress, [("not JSON", 0), (json.dumps(result), 1)])


if __name__ == "__main__":
    unittest.main()
