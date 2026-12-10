import json
import unittest
from unittest.mock import patch

from app import workflow


class AgentResponseTest(unittest.TestCase):
    def test_stack_contract_uses_conventional_fastapi_react_layout(self):
        contract = workflow.stack_contract("React + Vite, FastAPI, PostgreSQL")
        self.assertIn("client/package.json", contract["required"])
        self.assertIn("server/app/main.py", contract["required"])
        self.assertIn("Dockerfile", contract["required"])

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
