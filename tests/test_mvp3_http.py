"""Replay to journal to analytics over the real HTTP handler, plus request safety."""
import json
import threading
import urllib.error
import urllib.request
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from examples.live_first_market_replay import populate
from standalone_mvp3.mvp3 import Workbench
from standalone_mvp3.server import handler_for, private_directory, ROOT


class App:
    def __init__(self, directory, mode="app"):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        self.port = self.server.server_address[1]
        self.workbench = Workbench(directory)
        self.server.RequestHandlerClass = handler_for(self.workbench, mode=mode, port=self.port)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.workbench.close()

    def call(self, path, body=None, headers=None):
        base = {"Content-Type": "application/json"} if body is not None else {}
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", headers=dict(base, **(headers or {})),
            data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw[:1] == b"{" else raw.decode()
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def post(self, path, body):
        code, data = self.call(path, body)
        assert code == 200, data
        return data["result"]


def test_replay_to_journal_to_analytics_survives_restart(tmp_path):
    app = App(tmp_path)
    try:
        sid = populate(app.workbench.storage)
        app.post("/api/replay/start", {"session_id": sid, "start": "2026-12-10T14:28:00+00:00",
                                       "commission": "0.25", "fees": "0.10"})

        def act(action, **kw):
            return app.post("/api/replay/action", dict(action=action, **kw))
        act("plan", direction="long", entry=20004, stop=19990, size=1,
            targets=[{"price": 20010, "quantity": 1}])
        act("order", size=1)
        for _ in range(3):
            view = act("step")
        attempt = view["practice"]["attempt_id"]
        trade = view["practice"]["trade"]
        assert trade["metrics"]["status"] == "closed"
        net = Decimal(trade["metrics"]["net_realized_usd"])
    finally:
        app.close()
    app = App(tmp_path)
    try:
        resumed = app.post("/api/replay/resume", {"attempt_id": attempt})
        assert resumed["practice"]["trade"]["metrics"]["status"] == "closed"
        app.post("/api/journal/review", {"trade_id": trade["trade_id"],
                                         "rules": [{"rule": "Exited by plan", "followed": True}]})
        code, state = app.call("/api/state?category=replay&group_by=rule_adherence&period=day")
        assert code == 200
        assert Decimal(state["report"]["summary"]["net"]["value"]) == net
        assert state["report"]["groups"][0]["key"] == "all_followed" and len(state["periods"]) == 1
        assert app.call("/api/state?category=actual")[1]["trades"] == []
    finally:
        app.close()


def test_pages_export_backup_and_safety(tmp_path):
    app = App(tmp_path)
    try:
        assert "Trading Journal" in app.call("/")[1]
        assert "Performance Analytics" in app.call("/analytics")[1]
        app.post("/api/journal/create", {"category": "practice", "direction": "long"})
        code, out = app.call("/api/journal/export?format=csv&category=practice")
        assert code == 200 and out["content"].startswith("side,timestamp,")
        assert app.post("/api/journal/backup", {"confirm": True})["trades"] == 1
        assert app.call("/api/journal/export?format=exe")[0] == 400
        assert app.call("/api/state?category=live")[0] == 400
        body = {"category": "practice", "direction": "long"}
        assert app.call("/api/journal/create", body, {"Origin": "http://evil.example"})[0] == 403
        assert app.call("/api/state", headers={"Host": "evil.example"})[0] == 403
        assert app.call("/api/journal/create", body, {"Content-Type": "text/plain"})[0] == 415
        assert app.call("/api/journal/create", {"category": "actual", "direction": "long"})[0] == 400
    finally:
        app.close()


def test_analytics_only_server_cannot_edit(tmp_path):
    app = App(tmp_path, mode="analytics")
    try:
        assert app.call("/api/journal/create", {"category": "practice", "direction": "long"})[0] == 404
        assert app.call("/api/journal/void", {"trade_id": "x", "reason": "x"})[0] == 404
    finally:
        app.close()


def test_data_directory_inside_repository_is_refused(tmp_path):
    with pytest.raises(SystemExit):
        private_directory(ROOT / "data" / "journal")
    assert private_directory(tmp_path) == tmp_path.resolve()
