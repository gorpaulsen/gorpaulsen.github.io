"""Route regression and authorization tests using synthetic HTML only.
Run from repository root: python -m unittest discover -s tests -p 'test_idr109_route.py'
Requires starlette and httpx in the test environment.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.testclient import TestClient

class IDR109RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = patch.dict(os.environ, {
            "NIV_USERNAME": "test-user",
            "NIV_PASSWORD": "test-only-password-123456",
            "NIV_IDR109_FILE": "",
        })
        cls.env.start()
        import render_private
        cls.module = render_private
        cls.client = TestClient(render_private.app)
        cls.auth = ("test-user", "test-only-password-123456")

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        sys.modules.pop("render_private", None)
        cls.env.stop()

    def test_disabled_preserves_home(self):
        with patch.dict(os.environ, {"NIV_IDR109_FILE": ""}):
            self.assertEqual(self.client.get("/idr109/", auth=self.auth).status_code, 404)
            home = self.client.get("/", auth=self.auth)
            self.assertEqual(home.status_code, 200)
            self.assertNotIn('href="/idr109/"', home.text)

    def test_enabled_exact_file_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "idr109-student.html"
            path.write_text("<h1>Synthetic student fixture</h1>", encoding="utf-8")
            (Path(tmp) / "fasit.html").write_text("NOT FOR STUDENTS", encoding="utf-8")
            with patch.dict(os.environ, {"NIV_IDR109_FILE": str(path)}):
                for route in ("/", "/idr109", "/idr109/", "/idr109/fasit.html"):
                    response = self.client.get(route, follow_redirects=False)
                    self.assertEqual(response.status_code, 401)
                    self.assertIn("Basic", response.headers["www-authenticate"])
                    self.assertEqual(response.headers["cache-control"], "private, no-store")
                bad = self.client.get("/idr109/", auth=("test-user", "wrong"))
                self.assertEqual(bad.status_code, 401)
                good = self.client.get("/idr109/", auth=self.auth)
                self.assertEqual(good.status_code, 200)
                self.assertIn("Synthetic student fixture", good.text)
                self.assertEqual(good.headers["cache-control"], "private, no-store")
                self.assertIn("noindex", good.headers["x-robots-tag"])
                self.assertEqual(self.client.get("/idr109", auth=self.auth, follow_redirects=False).status_code, 307)
                self.assertIn('href="/idr109/"', self.client.get("/", auth=self.auth).text)
                for route in ("/idr109/fasit.html", "/idr109/other.html", "/.git/config"):
                    self.assertEqual(self.client.get(route, auth=self.auth).status_code, 404)
                self.assertEqual(self.client.get("/healthz").status_code, 200)

    def test_wrong_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "fasit.html"
            other.write_text("NOT FOR STUDENTS", encoding="utf-8")
            for value in (str(other), "idr109-student.html", str(Path(tmp) / "idr109-student.html")):
                with patch.dict(os.environ, {"NIV_IDR109_FILE": value}):
                    self.assertEqual(self.client.get("/idr109/", auth=self.auth).status_code, 404)
