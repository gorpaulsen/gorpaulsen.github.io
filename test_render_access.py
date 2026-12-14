"""Regression tests for the NIV access gate; temporary SQLite only."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ["NIV_USERNAME"] = "test-admin"
os.environ["NIV_PASSWORD"] = "test-admin-password-123"
os.environ["NIV_VIEW_USERNAME"] = "test-viewer"
os.environ["NIV_VIEW_PASSWORD"] = "test-viewer-password-456"
os.environ.pop("NIV_DATABASE_URL", None)
os.environ.pop("NIV_SQLITE_PATH", None)

from starlette.testclient import TestClient
import render_access as niv

ADMIN = ("test-admin", "test-admin-password-123")
VIEWER = ("test-viewer", "test-viewer-password-456")
ASSET = "/fra-hopp-til-loping/helmann-s1/helmann-s1-data-00.js"

class AccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "policy.sqlite")
        niv.STORE = niv.Store(path=self.path)
        self.client = TestClient(niv.app, follow_redirects=False)

    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()

    def policy(self, closed=False, **rules):
        rev, p = niv.STORE.read()
        p["closed"] = closed
        for section, level in rules.items():
            p["sections"][section]["access"] = level
        self.assertTrue(niv.STORE.save(rev, p))

    def form(self):
        rev, p = niv.STORE.read()
        data = {"csrf": niv.CSRF, "rev": str(rev)}
        if p["closed"]:
            data["closed"] = "1"
        for name, section in p["sections"].items():
            data["access_" + name] = section["access"]
            data["status_" + name] = section["status"]
        return data

    def test_default_closed_all_paths(self):
        for path in ["/", "/index.html", ASSET] + ["/" + s + "/" for s in niv.SECTIONS if s not in niv.FILE_SECTIONS]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
                self.assertEqual(self.client.head(path).status_code, 401)
                self.assertEqual(self.client.get(path, auth=ADMIN).status_code, 200)
        self.assertEqual(self.client.get("/", auth=VIEWER).status_code, 403)
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.assertEqual(self.client.get("/", auth=("test-admin", "wrong")).status_code, 401)

    def test_independent_permissions_and_assets(self):
        self.policy(**{"fra-hopp-til-loping": "public", "fra-hopp-til-loping/dorn": "public",
                       "fra-hopp-til-loping/helmann-s1": "viewer"})
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/fra-hopp-til-loping/").status_code, 200)
        self.assertEqual(self.client.get("/fra-hopp-til-loping/dorn/").status_code, 200)
        self.assertEqual(self.client.get("/fra-hopp-til-loping/helmann-s1").status_code, 401)
        self.assertEqual(self.client.get(ASSET).status_code, 401)
        self.assertEqual(self.client.get(ASSET, auth=VIEWER).status_code, 200)
        self.assertEqual(self.client.get("/utholdenhet/", auth=VIEWER).status_code, 403)
        self.assertEqual(self.client.get("/fra-hopp-til-loping/%2e%2e/utholdenhet/").status_code, 404)
        self.assertEqual(self.client.get("/render_access.py", auth=ADMIN).status_code, 404)
        self.assertEqual(self.client.get("/.git/config", auth=ADMIN).status_code, 404)

    def test_global_override_preserves_rules(self):
        self.policy(**{"utholdenhet": "public"})
        self.assertEqual(self.client.get("/utholdenhet/").status_code, 200)
        self.policy(closed=True)
        self.assertEqual(self.client.get("/utholdenhet/").status_code, 401)
        self.policy(closed=False)
        self.assertEqual(self.client.get("/utholdenhet/").status_code, 200)

    def test_admin_write_csrf_revision_persistence(self):
        self.assertEqual(self.client.get("/admin").status_code, 401)
        self.assertEqual(self.client.get("/admin", auth=VIEWER).status_code, 403)
        page = self.client.get("/admin", auth=ADMIN)
        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers["cache-control"])
        data = self.form()
        data.pop("closed")
        data["access_utholdenhet"] = "public"
        data["status_utholdenhet"] = "beta"
        self.assertEqual(self.client.post("/admin", data=data, auth=VIEWER).status_code, 403)
        self.assertEqual(self.client.post("/admin", data={**data, "csrf": "invalid"}, auth=ADMIN).status_code, 403)
        self.assertEqual(self.client.post("/admin", data={**data, "access_utholdenhet": "invalid"}, auth=ADMIN).status_code, 400)
        self.assertEqual(self.client.post("/admin", data=data, auth=ADMIN).status_code, 303)
        self.assertEqual(self.client.post("/admin", data=data, auth=ADMIN).status_code, 409)
        niv.STORE = niv.Store(path=self.path)
        rev, p = niv.STORE.read()
        self.assertFalse(p["closed"])
        self.assertEqual(p["sections"]["utholdenhet"], {"access": "public", "status": "beta"})
        self.assertEqual(self.client.get("/utholdenhet/").status_code, 200)

    def test_missing_or_corrupt_store_fails_closed(self):
        for store in [niv.Store(), niv.Store(path=str(Path(self.tmp.name) / "missing" / "db"))]:
            niv.STORE = store
            self.assertEqual(self.client.get("/").status_code, 401)
            self.assertEqual(self.client.get("/admin", auth=ADMIN).status_code, 200)
            self.assertEqual(self.client.post("/admin", auth=ADMIN, data={"csrf": niv.CSRF}).status_code, 503 if not store.configured else 400)

@unittest.skipUnless(os.environ.get("NIV_TEST_DATABASE_URL"), "No isolated Postgres test database")
class PostgresTests(unittest.TestCase):
    def test_persistence_and_access(self):
        import psycopg
        dsn = os.environ["NIV_TEST_DATABASE_URL"]
        with psycopg.connect(dsn) as db:
            self.assertEqual(db.execute("SELECT current_database()").fetchone()[0], "niv_access_test")
            self.assertIsNone(db.execute("SELECT to_regclass('niv_policy')").fetchone()[0],
                              "Use an empty, disposable test database")
        niv.STORE = niv.Store(dsn=dsn)
        try:
            revision, p = niv.STORE.read()
            self.assertTrue(p["closed"])
            p["closed"] = False
            p["sections"]["utholdenhet"]["access"] = "public"
            self.assertTrue(niv.STORE.save(revision, p))
            self.assertFalse(niv.STORE.save(revision, p))
            niv.STORE = niv.Store(dsn=dsn)
            with TestClient(niv.app) as client:
                self.assertEqual(client.get("/utholdenhet/").status_code, 200)
                self.assertEqual(client.get(ASSET).status_code, 401)
        finally:
            with psycopg.connect(dsn) as db:
                db.execute("DROP TABLE IF EXISTS niv_policy")

if __name__ == "__main__":
    unittest.main()
