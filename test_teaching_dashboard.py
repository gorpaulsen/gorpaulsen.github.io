"""Admin-only dashboard regression tests, temporary SQLite; no production data."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json
from starlette.testclient import TestClient
os.environ.setdefault("NIV_USERNAME","test-admin")
os.environ.setdefault("NIV_PASSWORD","test-admin-password-123")
os.environ.setdefault("NIV_VIEW_USERNAME","test-viewer")
os.environ.setdefault("NIV_VIEW_PASSWORD","test-viewer-password-456")
import render_access as niv
import teaching_dashboard as dash
ADMIN=("test-admin","test-admin-password-123")
VIEWER=("test-viewer","test-viewer-password-456")

class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=str(Path(self.tmp.name)/"policy.sqlite")
        niv.STORE=niv.Store(path=self.db)
        self.env=patch.dict(os.environ, {"NIV_TEACH_DASHBOARD_DEFAULTS":json.dumps({"web":{"url":"https://drive.example.test/bank","version":"v05"},"answers":{"url":"https://drive.example.test/private","version":"v11"}})})
        self.env.start()
        self.client=TestClient(niv.app,follow_redirects=False)
    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.tmp.cleanup()
    def form(self):
        rev,data=dash.dashboard_read(niv.STORE)
        result={"csrf":niv.CSRF,"rev":str(rev)}
        for k,v in data["resources"].items():
            result["url_"+k]=v["url"];result["version_"+k]=v["version"]
        return result
    def test_admin_only_even_when_website_open(self):
        rev,p=niv.STORE.read();p["closed"]=False;self.assertTrue(niv.STORE.save(rev,p))
        for path in (dash.PATH,dash.BANK):
            for method in ("get","head","post"):
                fn=getattr(self.client,method)
                with self.subTest(path=path,method=method):
                    self.assertEqual(fn(path).status_code,401)
                    self.assertEqual(fn(path,auth=VIEWER).status_code,403)
        page=self.client.get(dash.PATH,auth=ADMIN)
        self.assertEqual(page.status_code,200)
        self.assertIn("private",page.text)
        self.assertIn("no-store",page.headers["cache-control"])
        self.assertIn(dash.PATH,self.client.get("/admin",auth=ADMIN).text)
        self.assertNotIn("drive.example.test/private",self.client.get("/").text)
    def test_forms_persist_without_changing_policy_and_reject_stale_and_unsafe(self):
        before=niv.STORE.read()
        form=self.form()
        self.assertEqual(self.client.post(dash.PATH,auth=ADMIN,data={**form,"csrf":"wrong"}).status_code,403)
        self.assertEqual(self.client.post(dash.PATH,auth=ADMIN,data={**form,"url_web":"javascript:alert(1)"}).status_code,400)
        form.update({"done_0":"1","version_web":"v06","url_web":"https://drive.example.test/next"})
        self.assertEqual(self.client.post(dash.PATH,auth=ADMIN,data=form).status_code,303)
        self.assertEqual(self.client.post(dash.PATH,auth=ADMIN,data=form).status_code,409)
        niv.STORE=niv.Store(path=self.db)
        page=self.client.get(dash.PATH,auth=ADMIN)
        self.assertIn("v06",page.text)
        self.assertIn("1 av 3 gjennomført",page.text)
        self.assertEqual(niv.STORE.read(),before)
    def test_upload_and_integrity_and_protected_content(self):
        self.client.get(dash.PATH,auth=ADMIN)
        data=b"<!doctype html><title>Independent bank</title><script>document.body.textContent='test'</script>"
        headers={"content-type":"application/octet-stream","x-niv-csrf":niv.CSRF,"x-niv-filename":"IDR109_v05.html"}
        self.assertEqual(self.client.get(dash.BANK,auth=ADMIN).status_code,404)
        self.assertEqual(self.client.post(dash.BANK,auth=ADMIN,content=data,headers={**headers,"x-niv-csrf":"bad"}).status_code,403)
        self.assertEqual(self.client.post(dash.BANK,auth=ADMIN,content=b"not html",headers=headers).status_code,400)
        self.assertEqual(self.client.post(dash.BANK,auth=ADMIN,content=data,headers=headers).status_code,200)
        self.assertEqual(self.client.get(dash.BANK).status_code,401)
        self.assertEqual(self.client.get(dash.BANK,auth=VIEWER).status_code,403)
        niv.STORE=niv.Store(path=self.db)
        result=self.client.get(dash.BANK,auth=ADMIN)
        self.assertEqual(result.content,data)
        self.assertIn("sandbox",result.headers["content-security-policy"])
        self.assertNotIn("allow-same-origin",result.headers["content-security-policy"])
        self.assertIn("no-store",result.headers["cache-control"])
        self.assertIn("Start webpresentasjon",self.client.get(dash.PATH,auth=ADMIN).text)
        self.assertEqual(self.client.get("/teaching_dashboard.py",auth=ADMIN).status_code,404)
if __name__=="__main__":
    unittest.main()
