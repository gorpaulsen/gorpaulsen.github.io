"""Synthetic authorization and hash regression tests; no teaching payload."""
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from starlette.testclient import TestClient


class StyrkeRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = patch.dict(os.environ, {
            "NIV_USERNAME": "test-user",
            "NIV_PASSWORD": "test-only-password-123456",
            "NIV_IDR109_REPO": "",
            "NIV_IDR109_FILE": "",
            "NIV_STYRKE_REPO": "",
            "NIV_STYRKE_FILE": "",
            "NIV_STYRKE_SHA256": "",
        })
        cls.env.start()
        sys.modules.pop("render_private", None)
        import render_private
        cls.client = TestClient(render_private.app)
        cls.auth = ("test-user", "test-only-password-123456")

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        sys.modules.pop("render_private", None)
        cls.env.stop()

    def test_disabled(self):
        self.assertEqual(self.client.get("/styrke-forklart/", auth=self.auth).status_code, 404)
        self.assertNotIn('href="/styrke-forklart/"', self.client.get("/", auth=self.auth).text)

    def test_enabled_and_revoked(self):
        data = b"<h1>Synthetic fixture</h1>"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "styrke-forklart.html"
            path.write_bytes(data)
            (Path(tmp) / "other.html").write_text("private", encoding="utf-8")
            with patch.dict(os.environ, {"NIV_STYRKE_FILE": str(path), "NIV_STYRKE_SHA256": hashlib.sha256(data).hexdigest()}):
                for route in ("/", "/styrke-forklart", "/styrke-forklart/"):
                    self.assertEqual(self.client.get(route, follow_redirects=False).status_code, 401)
                self.assertEqual(self.client.get("/styrke-forklart/", auth=("test-user", "wrong")).status_code, 401)
                self.assertEqual(self.client.get("/styrke-forklart", auth=self.auth, follow_redirects=False).status_code, 307)
                response = self.client.get("/styrke-forklart/", auth=self.auth)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, data)
                self.assertEqual(response.headers["cache-control"], "private, no-store")
                self.assertIn('href="/styrke-forklart/"', self.client.get("/", auth=self.auth).text)
                self.assertEqual(self.client.get("/styrke-forklart/other.html", auth=self.auth).status_code, 404)
                self.assertEqual(self.client.get("/healthz").status_code, 200)
                path.write_bytes(b"tampered")
                self.assertEqual(self.client.get("/styrke-forklart/", auth=self.auth).status_code, 404)
                self.assertNotIn('href="/styrke-forklart/"', self.client.get("/", auth=self.auth).text)

    def test_missing_hash_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "styrke-forklart.html"
            path.write_bytes(b"fixture")
            with patch.dict(os.environ, {"NIV_STYRKE_FILE": str(path), "NIV_STYRKE_SHA256": ""}):
                self.assertEqual(self.client.get("/styrke-forklart/", auth=self.auth).status_code, 404)
