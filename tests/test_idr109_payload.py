"""Provisioning and integrity tests for the private IDR109 payload (synthetic data, no network).
Run from repository root: python -m unittest discover -s tests -p 'test_idr109_*.py'
Requires starlette and httpx in the test environment.
"""
import hashlib
import io
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from starlette.testclient import TestClient

PAYLOAD = b"<!doctype html><title>Synthetic IDR109 student payload</title>" + b"x" * 5000
SHA = hashlib.sha256(PAYLOAD).hexdigest()
REF = "a" * 40
TOKEN = "test-token-not-real-0123456789"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def opener_returning(data, seen=None):
    def _open(req, timeout=None):
        if seen is not None:
            seen.append(req)
        return FakeResponse(data)
    return _open


def opener_raising(exc):
    def _open(req, timeout=None):
        raise exc
    return _open


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        import idr109_payload
        self.mod = idr109_payload
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "private" / "idr109-student.html"
        self.env = {"NIV_IDR109_REPO": "owner/idr109-payload", "NIV_IDR109_REF": REF, "NIV_IDR109_SHA256": SHA,
                    "NIV_IDR109_TOKEN": TOKEN, "NIV_IDR109_FILE": str(self.target)}

    def tearDown(self):
        self.tmp.cleanup()

    def test_verified_download_is_written_atomically(self):
        seen = []
        self.assertTrue(self.mod.provision(self.env, opener=opener_returning(PAYLOAD, seen)))
        self.assertEqual(self.target.read_bytes(), PAYLOAD)
        req = seen[0]
        self.assertIn("/repos/owner/idr109-payload/contents/idr109-student.html?ref=" + REF, req.full_url)
        self.assertEqual(req.get_header("Authorization"), "Bearer " + TOKEN)
        self.assertEqual([p.name for p in self.target.parent.iterdir()], ["idr109-student.html"])

    def test_hash_mismatch_is_rejected(self):
        self.assertFalse(self.mod.provision(self.env, opener=opener_returning(PAYLOAD + b"tampered")))
        self.assertFalse(self.target.exists())

    def test_http_and_network_errors_fail_closed_without_leaking_token(self):
        errs = [urllib.error.HTTPError("u", 401, "x", {}, None), urllib.error.HTTPError("u", 404, "x", {}, None),
                urllib.error.URLError("down"), TimeoutError()]
        for exc in errs:
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertFalse(self.mod.provision(self.env, opener=opener_raising(exc)))
            self.assertNotIn(TOKEN, err.getvalue())
            self.assertFalse(self.target.exists())

    def test_requires_pinned_commit_and_valid_settings(self):
        for key, bad in [("NIV_IDR109_REF", "main"), ("NIV_IDR109_REF", "a" * 39), ("NIV_IDR109_SHA256", "abc"),
                         ("NIV_IDR109_FILE", "relative/idr109-student.html"), ("NIV_IDR109_FILE", "/tmp/fasit.html"),
                         ("NIV_IDR109_PATH", "../secret.html"), ("NIV_IDR109_TOKEN", ""), ("NIV_IDR109_REPO", "not a repo")]:
            env = dict(self.env, **{key: bad})
            self.assertFalse(self.mod.provision(env, opener=opener_returning(PAYLOAD)), (key, bad))
        self.assertFalse(self.target.exists())

    def test_target_inside_checkout_is_refused(self):
        root = Path(self.tmp.name) / "checkout"
        env = dict(self.env, NIV_IDR109_FILE=str(root / "private" / "idr109-student.html"))
        self.assertFalse(self.mod.provision(env, root=root, opener=opener_returning(PAYLOAD)))

    def test_not_configured_is_a_quiet_no_op(self):
        self.assertFalse(self.mod.provision({}, opener=opener_raising(AssertionError("must not download"))))

    def test_existing_verified_file_is_reused(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(PAYLOAD)
        self.assertTrue(self.mod.provision(self.env, opener=opener_raising(AssertionError("must not download"))))

    def test_existing_wrong_file_is_replaced_by_verified_download(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"old or tampered")
        self.assertTrue(self.mod.provision(self.env, opener=opener_returning(PAYLOAD)))
        self.assertEqual(self.target.read_bytes(), PAYLOAD)


class ServeOnlyVerifiedPayloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.target = Path(cls.tmp.name) / "idr109-student.html"
        cls.target.write_bytes(PAYLOAD)
        cls.env = patch.dict(os.environ, {"NIV_USERNAME": "test-user", "NIV_PASSWORD": "test-only-password-123456",
                                          "NIV_IDR109_FILE": str(cls.target), "NIV_IDR109_SHA256": SHA, "NIV_IDR109_REPO": ""})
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
        cls.tmp.cleanup()

    def test_served_bytes_match_expected_hash(self):
        r = self.client.get("/idr109/", auth=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(hashlib.sha256(r.content).hexdigest(), SHA)

    def test_modified_file_is_not_served_and_site_keeps_working(self):
        self.target.write_bytes(PAYLOAD + b"<!-- changed on disk -->")
        try:
            self.assertEqual(self.client.get("/idr109/", auth=self.auth).status_code, 404)
            home = self.client.get("/", auth=self.auth)
            self.assertEqual(home.status_code, 200)
            self.assertNotIn('href="/idr109/"', home.text)
            self.assertEqual(self.client.get("/healthz").status_code, 200)
            self.assertEqual(self.client.get("/idr109_payload.py", auth=self.auth).status_code, 404)
        finally:
            self.target.write_bytes(PAYLOAD)
        self.assertEqual(self.client.get("/idr109/", auth=self.auth).status_code, 200)

    def test_unauthenticated_still_401(self):
        self.assertEqual(self.client.get("/idr109/").status_code, 401)
