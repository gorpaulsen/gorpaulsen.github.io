"""IDR109 student route inside NIV access control v1 (synthetic data, temporary SQLite, no network)."""
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("NIV_USERNAME", "test-admin")
os.environ.setdefault("NIV_PASSWORD", "test-admin-password-123")
os.environ.setdefault("NIV_VIEW_USERNAME", "test-viewer")
os.environ.setdefault("NIV_VIEW_PASSWORD", "test-viewer-password-456")
os.environ.pop("NIV_DATABASE_URL", None)
os.environ.pop("NIV_SQLITE_PATH", None)
for k in [k for k in os.environ if k.startswith("NIV_IDR109_")]:
    os.environ.pop(k)

from starlette.testclient import TestClient
import idr109_payload
import render_access as niv

ADMIN = (os.environ["NIV_USERNAME"], os.environ["NIV_PASSWORD"])
VIEWER = (os.environ["NIV_VIEW_USERNAME"], os.environ["NIV_VIEW_PASSWORD"])
PAYLOAD = b"<!doctype html><title>Synthetic IDR109 student payload</title>" + b"y" * 4000
SHA = hashlib.sha256(PAYLOAD).hexdigest()


class IDR109AccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "policy.sqlite")
        niv.STORE = niv.Store(path=self.db)
        self.file = Path(self.tmp.name) / "private" / "idr109-student.html"
        self.file.parent.mkdir()
        self.file.write_bytes(PAYLOAD)
        (self.file.parent / "fasit.html").write_text("NOT FOR STUDENTS", encoding="utf-8")
        self.env = patch.dict(os.environ, {"NIV_IDR109_FILE": str(self.file), "NIV_IDR109_SHA256": SHA})
        self.env.start()
        self.client = TestClient(niv.app, follow_redirects=False)

    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.tmp.cleanup()

    def set_policy(self, closed=False, **rules):
        rev, p = niv.STORE.read()
        p["closed"] = closed
        for section, level in rules.items():
            p["sections"][section]["access"] = level
        self.assertTrue(niv.STORE.save(rev, p))

    def test_old_stored_policy_is_upgraded_without_changing_other_rules(self):
        old = niv.default_policy()
        del old["sections"]["idr109"]
        old["closed"] = False
        old["sections"]["utholdenhet"] = {"access": "public", "status": "beta"}
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE niv_policy (id INTEGER PRIMARY KEY, rev INTEGER NOT NULL, payload TEXT NOT NULL)")
            db.execute("INSERT INTO niv_policy VALUES (1, 7, ?)", (json.dumps(old),))
        niv.STORE = niv.Store(path=self.db)
        rev, p = niv.STORE.read()
        self.assertEqual(rev, 7)
        self.assertEqual(p["sections"]["idr109"], {"access": "admin", "status": "unclassified"})
        self.assertEqual(p["sections"]["utholdenhet"], {"access": "public", "status": "beta"})
        self.assertEqual(self.client.get("/utholdenhet/").status_code, 200)   # existing access preserved
        self.assertEqual(self.client.get("/idr109/").status_code, 401)        # new section closed
        self.assertEqual(self.client.get("/idr109/", auth=VIEWER).status_code, 403)

    def test_default_closed_and_admin_gets_exact_payload(self):
        for who, code in [(None, 401), (VIEWER, 403), (("test-admin", "wrong-password-xyz"), 401)]:
            self.assertEqual(self.client.get("/idr109/", auth=who).status_code, code)
        r = self.client.get("/idr109/", auth=ADMIN)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(hashlib.sha256(r.content).hexdigest(), SHA)
        self.assertEqual(r.headers["cache-control"], "private, no-store")
        self.assertIn("noindex", r.headers["x-robots-tag"])
        self.assertEqual(self.client.get("/idr109", auth=ADMIN).headers.get("location"), "/idr109/")

    def test_viewer_access_when_opened_in_admin(self):
        self.set_policy(closed=False, idr109="viewer")
        self.assertEqual(self.client.get("/idr109/").status_code, 401)
        self.assertEqual(self.client.head("/idr109/").status_code, 401)
        r = self.client.get("/idr109/", auth=VIEWER)
        self.assertEqual((r.status_code, hashlib.sha256(r.content).hexdigest()), (200, SHA))
        self.assertIn('href="/idr109/"', self.client.get("/", auth=VIEWER).text)
        self.assertIn('href="/idr109/"', self.client.get("/").text)   # entry shown; the click leads to the login prompt
        self.set_policy(closed=False, idr109="admin")
        self.assertNotIn('href="/idr109/"', self.client.get("/").text)  # admin-only: no entry for others
        self.assertNotIn('href="/idr109/"', self.client.get("/", auth=VIEWER).text)
        self.assertIn('href="/idr109/"', self.client.get("/", auth=ADMIN).text)
        self.set_policy(closed=False, idr109="viewer")
        self.assertEqual(self.client.get("/utholdenhet/", auth=VIEWER).status_code, 403)  # other rules unchanged

    def test_no_other_files_or_paths(self):
        self.set_policy(closed=False, idr109="viewer")
        for path in ["/idr109/fasit.html", "/idr109/idr109-student.html", "/idr109/index.html", "/idr109-student.html",
                     "/idr109/../idr109-student.html", "/idr109/%2e%2e/fasit.html", "/idr109//", "/idr109_payload.py",
                     "/render_access.py", "/.git/config", "/IDR109/"]:
            with self.subTest(path=path):
                r = self.client.get(path, auth=ADMIN)
                self.assertEqual(r.status_code, 404)
                self.assertNotIn(b"NOT FOR STUDENTS", r.content)

    def test_missing_wrong_or_tampered_file_fails_closed_and_site_works(self):
        self.set_policy(closed=False, idr109="viewer", utholdenhet="public")
        cases = [{"NIV_IDR109_FILE": ""}, {"NIV_IDR109_FILE": "idr109-student.html"},
                 {"NIV_IDR109_FILE": str(self.file.parent / "fasit.html")},
                 {"NIV_IDR109_FILE": str(niv.ROOT / "idr109-student.html")},
                 {"NIV_IDR109_SHA256": "0" * 64}]
        for env in cases:
            with self.subTest(env=env), patch.dict(os.environ, env):
                self.assertEqual(self.client.get("/idr109/", auth=ADMIN).status_code, 404)
                self.assertNotIn('href="/idr109/"', self.client.get("/", auth=VIEWER).text)
                self.assertEqual(self.client.get("/utholdenhet/").status_code, 200)
                self.assertEqual(self.client.get("/healthz").status_code, 200)
        link = Path(self.tmp.name) / "link"
        link.mkdir()
        (link / "idr109-student.html").symlink_to(self.file.parent / "fasit.html")
        with patch.dict(os.environ, {"NIV_IDR109_FILE": str(link / "idr109-student.html")}):
            self.assertEqual(self.client.get("/idr109/", auth=ADMIN).status_code, 404)
        self.file.write_bytes(PAYLOAD + b"tampered")
        self.assertEqual(self.client.get("/idr109/", auth=ADMIN).status_code, 404)

    def test_admin_page_lists_and_saves_idr109(self):
        page = self.client.get("/admin", auth=ADMIN).text
        self.assertIn('name="access_idr109"', page)
        rev, p = niv.STORE.read()
        data = {"csrf": niv.CSRF, "rev": str(rev)}
        for name, sec in p["sections"].items():
            data["access_" + name], data["status_" + name] = sec["access"], sec["status"]
        data["access_idr109"], data["status_idr109"] = "viewer", "review"
        self.assertEqual(self.client.post("/admin", data=data, auth=ADMIN).status_code, 303)
        self.assertEqual(niv.Store(path=self.db).read()[1]["sections"]["idr109"], {"access": "viewer", "status": "review"})


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class ProvisionTests(unittest.TestCase):
    TOKEN = "test-token-not-real-0123456789"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "private" / "idr109-student.html"
        self.env = {"NIV_IDR109_REPO": "owner/idr109-payload", "NIV_IDR109_REF": "c" * 40, "NIV_IDR109_SHA256": SHA,
                    "NIV_IDR109_TOKEN": self.TOKEN, "NIV_IDR109_FILE": str(self.target)}

    def tearDown(self):
        self.tmp.cleanup()

    def opener(self, data=None, exc=None, seen=None):
        def _open(req, timeout=None):
            if seen is not None:
                seen.append(req)
            if exc:
                raise exc
            return FakeResponse(data)
        return _open

    def test_verified_download_pinned_commit(self):
        seen = []
        self.assertTrue(idr109_payload.provision(self.env, root=niv.ROOT, opener=self.opener(PAYLOAD, seen=seen)))
        self.assertEqual(self.target.read_bytes(), PAYLOAD)
        self.assertIn("/repos/owner/idr109-payload/contents/idr109-student.html?ref=" + "c" * 40, seen[0].full_url)

    def test_rejections_fail_closed_and_never_log_token(self):
        for kw in [dict(data=PAYLOAD + b"x"), dict(exc=urllib.error.HTTPError("u", 401, "x", {}, None)),
                   dict(exc=urllib.error.URLError("down")), dict(exc=TimeoutError())]:
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertFalse(idr109_payload.provision(self.env, root=niv.ROOT, opener=self.opener(**kw)))
            self.assertNotIn(self.TOKEN, err.getvalue())
            self.assertFalse(self.target.exists())
        for key, bad in [("NIV_IDR109_REF", "main"), ("NIV_IDR109_SHA256", "abc"), ("NIV_IDR109_TOKEN", ""),
                         ("NIV_IDR109_FILE", str(niv.ROOT / "x" / "idr109-student.html")), ("NIV_IDR109_PATH", "../x")]:
            self.assertFalse(idr109_payload.provision(dict(self.env, **{key: bad}), root=niv.ROOT, opener=self.opener(PAYLOAD)))
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
