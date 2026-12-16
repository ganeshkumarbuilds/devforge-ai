import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import build_worker, runner


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, DEVFORGE_RUNNER_TOKEN="t" * 48, DEVFORGE_RUNNER_URL=""))
        self.client = TestClient(build_worker.app)
        self.headers = {"Authorization": "Bearer " + "t" * 48}

    def test_worker_requires_authentication_and_restricts_operations(self):
        with patch.object(runner, "docker") as docker:
            response = self.client.post("/execute/build", json={"pid": "test", "files": []})
            self.assertEqual(response.status_code, 403)
            response = self.client.post("/execute/docker", json={}, headers=self.headers)
            self.assertEqual(response.status_code, 404)
            docker.assert_not_called()

    def test_missing_dockerfile_is_a_build_failure(self):
        response = self.client.post("/execute/build", headers=self.headers, json={"pid": "test", "files": []})
        self.assertEqual(response.status_code, 409)
        self.assertIn("Dockerfile", response.json()["detail"])

    def test_insecure_worker_never_receives_source_or_falls_back(self):
        os.environ["DEVFORGE_RUNNER_URL"] = "http://worker.invalid"
        with patch.object(runner.httpx, "post") as post, patch.object(runner, "docker") as docker:
            self.assertFalse(runner.available())
            with self.assertRaisesRegex(RuntimeError, "runner unavailable"):
                runner.build("test", [])
            post.assert_not_called()
            docker.assert_not_called()
