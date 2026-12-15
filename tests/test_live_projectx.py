from datetime import datetime, timedelta, timezone
import json

import pytest

from src.live_projectx import (active_instrument, CandleStore, ConnectionManager,
    FeedError, MarketHub, ReadOnlyREST, RS, MINUTE, iso)
from src.projectx_client import ProjectXHTTPError

T = datetime(2026, 12, 10, 14, 30, tzinfo=timezone.utc)
CID = "CON.F.US.MNQ.Z26"
ROW = dict(id=CID, name="MNQZ26", symbolId="F.US.MNQ", activeContract=True,
           tickSize=.25, tickValue=.5)


def bar(t, c=100.25):
    return dict(t=iso(t), o=100, h=101, l=99, c=c, v=10)


def trade(t, p=100, v=1, cid=CID):
    return "GatewayTrade", [cid, dict(symbolId="F.US.MNQ", timestamp=iso(t),
                                    price=p, volume=v, type=0)], t + timedelta(seconds=1)


def quote(t):
    return "GatewayQuote", [CID, dict(symbol="F.US.MNQ", timestamp=iso(t),
                                    lastPrice=100, bestBid=99.75, bestAsk=100.25)], t


def store():
    return CandleStore(active_instrument([ROW]))


def test_documented_one_digit_display_name():
    assert active_instrument([dict(ROW, name="MNQZ6")])["contract_id"] == CID


def test_exact_contract():
    assert active_instrument([ROW, dict(ROW, id="CON.F.US.ENQ.Z26", symbolId="F.US.ENQ")])["contract_id"] == CID
    for rows in ([], [dict(ROW, activeContract=False)], [ROW, ROW],
                 [dict(ROW, tickValue=5)], [dict(ROW, name="MNQH27")]):
        with pytest.raises(FeedError):
            active_instrument(rows)


def test_out_of_order_and_duplicates():
    s = store()
    for second, p in ((20, 102), (5, 99), (30, 101), (20, 102)):
        target, args, _ = trade(T + timedelta(seconds=second), p)
        s.ingest(target, args, T + timedelta(seconds=31))
    preview = s.provisional(T + timedelta(seconds=32))
    assert (preview["open"], preview["high"], preview["low"], preview["close"]) == (99, 102, 99, 101)
    assert preview["volume"] is None and not preview["completed"]
    assert s.duplicates == 1 and s.ambiguous
    assert s.provisional(T + MINUTE) is None
    assert s.completed(T + MINUTE) == []


def test_quote_no_candle_and_wrong_contract():
    s = store()
    s.ingest(*quote(T))
    s.ingest(*trade(T, cid="CON.F.US.MNQ.H27"))
    assert s.quote == (100, 99.75, 100.25)
    assert s.provisional(T + timedelta(seconds=2)) is None
    assert s.mismatches == 1


def test_partial_quotes_merge():
    # Live MarketHub sends bid/ask-only quote updates without lastPrice.
    s = store()
    s.ingest("GatewayQuote", [CID, dict(symbol="F.US.MNQ", timestamp=iso(T),
             bestBid=99.5, bestAsk=99.75)], T)
    assert s.quote == (None, 99.5, 99.75) and s.last_quote == T
    s.ingest(*quote(T + timedelta(seconds=1)))
    s.ingest("GatewayQuote", [CID, dict(symbol="F.US.MNQ", timestamp=iso(T + timedelta(seconds=2)),
             bestBid=100, bestAsk=100.25)], T + timedelta(seconds=2))
    assert s.quote == (100, 100, 100.25)
    # The carried-forward lastPrice keeps the time it was actually reported.
    assert s.quote_field_times == {"lastPrice": T + timedelta(seconds=1),
                                   "bestBid": T + timedelta(seconds=2),
                                   "bestAsk": T + timedelta(seconds=2)}
    # An older update never overwrites newer values or times.
    s.ingest("GatewayQuote", [CID, dict(symbol="F.US.MNQ", timestamp=iso(T), lastPrice=1, bestBid=1,
             bestAsk=1)], T + timedelta(seconds=3))
    assert s.quote == (100, 100, 100.25) and s.quote_field_times["lastPrice"] == T + timedelta(seconds=1)
    s.clear_stream()
    assert s.quote is None and s.quote_field_times == {}
    with pytest.raises(FeedError, match="invalid_event_shape"):
        s.ingest("GatewayQuote", [CID, dict(symbol="F.US.MNQ", timestamp=iso(T))], T)
    assert s.provisional(T + timedelta(seconds=3)) is None


def test_batched_trades():
    # Live MarketHub delivers a list of trade objects in one GatewayTrade message.
    s = store()
    prints = [dict(symbolId="F.US.MNQ", timestamp=iso(T + timedelta(seconds=n)),
                   price=p, volume=1, type=0) for n, p in ((1, 100), (2, 102), (3, 99), (4, 101))]
    s.ingest("GatewayTrade", [CID, prints], T + timedelta(seconds=5))
    s.ingest("GatewayTrade", [CID, []], T + timedelta(seconds=5))
    preview = s.provisional(T + timedelta(seconds=6))
    assert (preview["open"], preview["high"], preview["low"], preview["close"]) == (100, 102, 99, 101)
    for bad in ([dict(prints[0], symbolId="F.US.ENQ")], [prints[0], "x"]):
        with pytest.raises(FeedError):
            s.ingest("GatewayTrade", [CID, bad], T + timedelta(seconds=5))


def test_rest_authority_and_visibility():
    s = store()
    s.ingest(*quote(T))  # stream observed from the start of the minute
    s.ingest(*trade(T, 102))
    receipt = T + MINUTE + timedelta(seconds=2)
    s.reconcile([bar(T), bar(T)], start=T, end=T+MINUTE, received=receipt)
    assert s.completed(receipt-timedelta(seconds=1)) == []
    b = s.completed(receipt)[0]
    assert b["completed"] and b["volume"] == 10 and b["close"] == 100.25
    assert s.preview_checks == 1 and s.preview_differences == 1
    s.reconcile([bar(T)], start=T, end=T+MINUTE, received=receipt+MINUTE)
    assert s.completed(receipt+MINUTE)[0] == b
    with pytest.raises(FeedError, match="completed_prefix_changed"):
        s.reconcile([bar(T, 100.5)], start=T, end=T+MINUTE, received=receipt+MINUTE)
    assert s.completed(receipt+MINUTE)[0] == b


def test_gap_and_stale():
    s = store()
    t = T+3*MINUTE
    s.reconcile([bar(T), bar(T+2*MINUTE)], start=T, end=t, received=t)
    s.ingest(*trade(t))
    args = dict(connection="connected", max_receipt_age=15, max_completed_age=90, minimum_bars=1)
    assert s.health(t+timedelta(seconds=2), **args)["freshness"] == "degraded"
    s.known_closed_gaps.add((iso(T+MINUTE), iso(T+2*MINUTE)))
    assert s.health(t+timedelta(seconds=2), **args)["freshness"] == "fresh"
    assert s.health(t+timedelta(seconds=30), **args)["freshness"] == "stale"
    with pytest.raises(FeedError, match="completed_prefix_changed"):
        s.reconcile([bar(T+MINUTE)], start=T, end=t, received=t+MINUTE)


def test_future_trade_rejected():
    s = store()
    target, args, _ = trade(T+MINUTE)
    with pytest.raises(FeedError, match="future_event"):
        s.ingest(target, args, T)


class FakeREST:
    def __init__(self):
        self.token = "mock-token"
        self.invalidations = 0
        self.row = ROW
    def search_contracts(self, **kw):
        return [self.row]
    def authenticate(self):
        return self.token
    def invalidate(self):
        self.invalidations += 1
        self.token = "mock-new-token"
    def retrieve_bars(self, **kw):
        return [bar(T-MINUTE)]


class FakeHub:
    def __init__(self, token):
        self.token = token
        self.subscribed = []
        self.closed = False
        self.event = None
    def subscribe(self, cid):
        self.subscribed.append(cid)
    def close(self):
        self.closed = True
    def poll(self):
        if isinstance(self.event, Exception):
            raise self.event
        return self.event


@pytest.mark.parametrize("error,invalidations", [("market_data_replaced",0),("hub_logout",1),
                                                ("hub_rate_limited",0)])
def test_recovery(error, invalidations):
    rest = FakeREST()
    elapsed = [0]
    m = ConnectionManager(rest, hub_factory=FakeHub, clock=lambda:T,
                          monotonic=lambda:elapsed[0], minimum_bars=1)
    m.step()
    old = m.hub
    assert old.subscribed == [CID]
    old.event = FeedError(error)
    m.step()
    assert old.closed and rest.invalidations == invalidations
    assert m.view()["feed"]["freshness"] != "fresh"
    elapsed[0] = 1
    m.step()
    assert m.hub is None
    elapsed[0] = 61
    m.step()
    assert m.hub is not old and m.hub.subscribed == [CID]
    assert "mock-token" not in json.dumps(m.diagnostics())


def test_rollover_isolates_old_store():
    rest = FakeREST()
    elapsed = [0]
    m = ConnectionManager(rest, hub_factory=FakeHub, clock=lambda:T,
                          monotonic=lambda:elapsed[0], minimum_bars=1)
    m.step()
    old = m.store
    rest.row = dict(ROW, id="CON.F.US.MNQ.H27", name="MNQH27")
    elapsed[0] = 301
    m.step()
    assert m.generation == 2 and m.store is not old
    assert all(c["instrument"]["contract_id"] == rest.row["id"] for c in m.view()["completed"])


class RecordingREST(FakeREST):
    def __init__(self):
        super().__init__()
        self.requests = []
    def retrieve_bars(self, **kw):
        self.requests.append((kw["start_time"], kw["end_time"]))
        return super().retrieve_bars(**kw)


def test_default_history_window_unchanged():
    rest = RecordingREST()
    m = ConnectionManager(rest, hub_factory=FakeHub, clock=lambda:T, monotonic=lambda:0, minimum_bars=1)
    m.step()
    assert rest.requests[0] == (T - timedelta(days=14), T)


def test_rollover_start_clamps_warmup_for_exact_contract_only():
    roll = T - timedelta(hours=20)
    rest = RecordingREST()
    m = ConnectionManager(rest, hub_factory=FakeHub, clock=lambda:T, monotonic=lambda:0, minimum_bars=1,
                          rollover_start=dict(contract_id=CID, history_start_utc=iso(roll)))
    m.step()
    assert rest.requests[0] == (roll, T) and m.connection == "connected"
    # A start earlier than the rolling window never widens it.
    rest = RecordingREST()
    m = ConnectionManager(rest, hub_factory=FakeHub, clock=lambda:T, monotonic=lambda:0, minimum_bars=1,
                          rollover_start=dict(contract_id=CID, history_start_utc=iso(T - timedelta(days=30))))
    m.step()
    assert rest.requests[0] == (T - timedelta(days=14), T)
    # A record for another contract is refused permanently, never reused.
    rest = RecordingREST()
    elapsed = [0]
    m = ConnectionManager(rest, hub_factory=FakeHub, clock=lambda:T, monotonic=lambda:elapsed[0],
                          minimum_bars=1, rollover_start=dict(contract_id="CON.F.US.MNQ.H27",
                                                              history_start_utc=iso(roll)))
    m.step()
    assert m.reason == "rollover_start_contract_mismatch" and m.connection == "disconnected"
    assert rest.requests == [] and m.hub is None
    elapsed[0] = 10**6
    m.step()
    assert rest.requests == []
    with pytest.raises(ValueError):
        ConnectionManager(rest, rollover_start=dict(contract_id=CID,
                          history_start_utc=iso(roll + timedelta(seconds=30))))


def test_token_refresh_and_throttle():
    elapsed = [0]
    calls = []
    def request(endpoint, payload, **kw):
        calls.append(endpoint)
        return dict(success=True, errorCode=0, token="mock", newToken="mock2")
    client = ReadOnlyREST(username="synthetic", api_key="not-real", live=False,
        requester=request, monotonic=lambda:elapsed[0],
        sleep_func=lambda n:elapsed.__setitem__(0, elapsed[0]+n))
    assert client.authenticate() == client.authenticate() == "mock"
    elapsed[0] = 23*3600
    assert client.authenticate() == "mock2"
    assert calls == ["/api/Auth/loginKey", "/api/Auth/validate"]
    with pytest.raises(FeedError, match="endpoint_denied"):
        client._post("/api/Account/search", {})


def test_rest_429_sanitized():
    elapsed = [0]
    def request(*a, **kw):
        raise ProjectXHTTPError("secret token", status_code=429)
    c = ReadOnlyREST(username="mock", api_key="mock", live=False, requester=request,
        monotonic=lambda:elapsed[0], sleep_func=lambda n:elapsed.__setitem__(0, elapsed[0]+n))
    with pytest.raises(ProjectXHTTPError, match="rest_http_error"):
        c._post("/api/Contract/search", {})
    assert c._next_request == 60


class Socket:
    def __init__(self, frames):
        self.frames = iter(frames)
        self.sent = []
        self.closed = False
    def send(self, raw):
        self.sent.append(json.loads(raw[:-1]))
    def recv(self):
        return next(self.frames)
    def close(self, **kw):
        self.closed = True


def wire(*frames):
    return "".join(json.dumps(f)+RS for f in frames)


def test_wire_protocol_and_events():
    sock = Socket([wire({}, {"type":3,"invocationId":"1","result":0}),
                   wire({"type":3,"invocationId":"2"}),
                   wire({"type":1,"target":"GatewayTrade","arguments":[CID,{}]}),
                   wire({"type":1,"target":"GatewayMarketDataReplaced","arguments":[]})])
    hub = MarketHub("mock", connector=lambda url, **kw:sock)
    hub.subscribe(CID)
    assert [f.get("target") for f in sock.sent[1:]] == ["SubscribeContractQuotes","SubscribeContractTrades"]
    assert hub.poll()[:2] == ("GatewayTrade",[CID,{}])
    with pytest.raises(FeedError, match="market_data_replaced"):
        hub.poll()
    hub.close()
    assert sock.closed


def test_subscribe_result_replaced():
    sock = Socket([wire({}),wire({"type":3,"invocationId":"1","result":4})])
    hub = MarketHub("mock", connector=lambda url, **kw:sock)
    with pytest.raises(FeedError, match="market_data_replaced"):
        hub.subscribe(CID)
    hub.close()

def test_source_timestamp_freshness_not_just_receipt():
    s = store()
    s.reconcile([bar(T-MINUTE)], start=T-MINUTE, end=T, received=T)
    target, args, _ = trade(T)
    s.ingest(target, args, T+timedelta(seconds=25))
    health = s.health(T+timedelta(seconds=26), connection="connected", max_receipt_age=15,
                      max_completed_age=90, minimum_bars=1)
    assert health["freshness"] == "stale"


def test_naive_rest_timestamp_rejected():
    s = store()
    raw = dict(bar(T), t="2026-12-10T14:30:00")
    with pytest.raises(ValueError):
        s.reconcile([raw], start=T, end=T+MINUTE, received=T+MINUTE)


def test_boundary_late_prints_complete_the_closed_preview_check():
    # Observed live: the final prints of a minute are often delivered after the
    # local minute turned over. They are still dropped from the live provisional
    # candle and from freshness, but they complete the closed minute's preview.
    s = store()
    s.ingest(*quote(T))
    for second, p in ((1, 100), (30, 101)):
        target, args, _ = trade(T + timedelta(seconds=second), p)
        s.ingest(target, args, T + timedelta(seconds=second, milliseconds=200))
    target, args, _ = trade(T + timedelta(seconds=59, milliseconds=900), 99)
    s.ingest(target, args, T + MINUTE + timedelta(milliseconds=300))
    assert s.late == 1 and s.boundary_late == 1
    assert s.last_trade_time == T + timedelta(seconds=30)
    preview = s.provisional(T + timedelta(seconds=59))
    assert (preview["low"], preview["close"]) == (100, 101)
    assert s.provisional(T + MINUTE + timedelta(seconds=1)) is None
    receipt = T + MINUTE + timedelta(seconds=2)
    s.reconcile([dict(t=iso(T), o=100, h=101, l=99, c=99, v=3)], start=T, end=T + MINUTE, received=receipt)
    assert (s.preview_checks, s.preview_differences) == (1, 0)
    assert s.completed(receipt)[0]["close"] == 99 and s.completed(receipt)[0]["completed"]
    assert s.boundary_trades == {} and s.closed_previews == {}


def test_preview_difference_field_and_tie_order_counts():
    s = store()
    s.ingest(*quote(T))
    # Two prints share the final exchange timestamp; arrival order picks 101.
    for p, ms in ((100, 100), (102, 200), (101, 300)):
        stamp = T + timedelta(seconds=10 if p == 100 else 50)
        target, args, _ = trade(stamp, p)
        s.ingest(target, args, stamp + timedelta(milliseconds=ms))
    receipt = T + MINUTE + timedelta(seconds=2)
    s.reconcile([dict(t=iso(T), o=100, h=102, l=100, c=102, v=3)], start=T, end=T + MINUTE, received=receipt)
    assert (s.preview_checks, s.preview_differences) == (1, 1)
    assert s.preview_field_differences == dict(open=0, high=0, low=0, close=1)
    assert s.preview_tie_order_differences == 1
    # Boundary prints for a minute REST already finalised are not kept.
    target, args, _ = trade(T + timedelta(seconds=59), 100)
    s.ingest(target, args, T + MINUTE + timedelta(milliseconds=500))
    assert s.boundary_late == 0 and s.boundary_trades == {}


def test_minute_in_which_stream_started_is_not_compared():
    # Observed live: the first minute after (re)connecting differed in its open,
    # because prints before the stream started were never received.
    s = store()
    target, args, _ = trade(T + timedelta(seconds=20), 101)
    s.ingest(target, args, T + timedelta(seconds=20, milliseconds=200))
    target, args, _ = trade(T + MINUTE + timedelta(seconds=1), 101)
    s.ingest(target, args, T + MINUTE + timedelta(seconds=1, milliseconds=200))
    receipt = T + 2 * MINUTE + timedelta(seconds=2)
    s.reconcile([dict(t=iso(T), o=100, h=101, l=100, c=101, v=2),
                 dict(t=iso(T + MINUTE), o=101, h=101, l=101, c=101, v=1)],
                start=T, end=T + 2 * MINUTE, received=receipt)
    assert s.preview_partial_minutes == 1
    assert (s.preview_checks, s.preview_differences) == (1, 0)
    assert [b["open"] for b in s.completed(receipt)] == [100, 101]
    s.clear_stream()
    assert s.stream_started is None
