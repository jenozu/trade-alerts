"""Focused M01-M07 unified integration tests (local server, no live credentials)."""
import http.client
import json
import socket
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

from standalone_mvp3.mvp3 import Workbench
from unified.server import handler_for_unified, m05_snapshot
from unified.scoping import scoped_html

class UnifiedIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.workbench = Workbench(cls.tmp.name)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for_unified(cls.workbench, port=0))
        cls.port = cls.server.server_address[1]
        cls.server.RequestHandlerClass = handler_for_unified(cls.workbench, port=cls.port)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(5)
        cls.workbench.close()
        cls.tmp.cleanup()

    def request(self, path, payload=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=45)
        h={"Host":f"127.0.0.1:{self.port}"}
        if headers:
            h.update(headers)
        data=None
        if payload is not None:
            data=json.dumps(payload).encode()
            h["Content-Type"]="application/json"
        try:
            connection.request("POST" if payload is not None else "GET",path,body=data,headers=h)
            result=connection.getresponse()
            return result.status,result.read().decode()
        finally:
            connection.close()

    def test_health_safety_and_dashboard(self):
        code,content=self.request("/api/health")
        self.assertEqual(code,200)
        data=json.loads(content)
        self.assertEqual(tuple(data["modules"]),tuple("M0"+str(i) for i in range(1,8)))
        self.assertFalse(data["orders_enabled"])
        self.assertFalse(data["provider_enabled"])
        code,content=self.request("/")
        self.assertEqual(code,200)
        for module in data["modules"]:
            self.assertIn(module,content)

    def test_module_pages_and_scoped_calls(self):
        for i in range(1,8):
            module=f"M0{i}"
            with self.subTest(module=module):
                status,page=self.request(f"/modules/{module}/")
                self.assertEqual(status,200)
                self.assertIn(module,page)
                if i<=4:self.assertIn(f'/modules/{module}/calculate',page)
                elif i==5:self.assertIn("/modules/M05/snapshot?",page)
                else:self.assertIn(f"/modules/{module}/api/state",page)

    def test_m01_m04_calculations(self):
        for module in ("M01","M02","M03","M04"):
            with self.subTest(module=module):
                code,raw=self.request(f"/modules/{module}/calculate",None if False else "__demo__")
                # Synthetic demo null is a JSON null, not a Python None / no POST.
                self.assertIn(code,(200,400))
        # Separate raw POST ensures canonical JSON null supports demo calculation.
        for module in ("M01","M02","M03","M04"):
            conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=60)
            conn.request("POST",f"/modules/{module}/calculate",body="null",headers={
                "Host":f"127.0.0.1:{self.port}","Content-Type":"application/json"})
            response=conn.getresponse()
            body=response.read()
            conn.close()
            self.assertEqual(response.status,200,(module,body[:400]))
            data=json.loads(body)
            if module=="M01":self.assertEqual(len(data["completed"]),6)
            if module=="M02":self.assertEqual(len(data["levels"]),8)
            if module=="M03":self.assertFalse(data["actionable"])
            if module=="M04":self.assertEqual(len(data["drawings"]),8)

    def test_m05_and_entry_disabled(self):
        code,raw=self.request("/modules/M05/snapshot?"+urlencode({
            "family":"reversal","scenario":"normal","direction":1,"n":4}))
        self.assertEqual(code,200)
        state=json.loads(raw)
        self.assertEqual(state["stage"],4)
        self.assertFalse(state["entry_activation"])
        self.assertEqual(len(state["snr"]["completed"]),6)

    def test_shared_journal_and_analytics(self):
        code,raw=self.request("/modules/M06/api/journal/create",{
            "category":"replay","direction":"long","setup":"unified-smoke"})
        self.assertEqual(code,200,raw)
        trade=json.loads(raw)["result"]
        self.assertTrue(trade["trade_id"])
        code,raw=self.request("/modules/M07/api/state?category=replay")
        self.assertEqual(code,200,raw)
        state=json.loads(raw)
        self.assertTrue(any(t["trade_id"]==trade["trade_id"] for t in state["trades"]))
        self.assertFalse(state["safety"]["orders_enabled"])
        self.assertFalse(state["safety"]["provider_enabled"])

    def test_invalid_input_and_cross_origin(self):
        code,_=self.request("/modules/M05/snapshot?n=999")
        self.assertEqual(code,400)
        code,_=self.request("/modules/M06/api/journal/create",{
            "category":"replay","direction":"long"},headers={"Origin":"http://evil.invalid"})
        self.assertEqual(code,403)
        code,_=self.request("/modules/M01/calculate")
        self.assertEqual(code,404)
        code,_=self.request("/modules/M07/api/journal/create",{"category":"replay"})
        self.assertEqual(code,404)

if __name__ == "__main__":
    unittest.main(verbosity=2)
