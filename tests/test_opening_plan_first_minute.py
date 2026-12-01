"""Estimated shares during the first minute, on the 09:30 minute so far (first_minute_so_far.py,
estimate_fit.py). Ash, project thread "Update plan shares live in the first minute", 2026-12-01
22:14:02 UTC: the card's share count follows the first minute's range so far, every 2 to 3 s, and
only in the first minute. Hand-worked numbers, fake answers and a fake clock, no network. Every
balance here is made up.

The rig is tests/test_opening_plan_estimate_fit.py's: XXXX ATR 2.00, price 50.00, Schwab's rate 2.0;
YYYY ATR 1.00, price 20.00, no preview (rate 2.8); equity 10,000, so the room is 40,000. Offset 0.01.
"""
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion.opening_plan import bars as B
from companion.opening_plan import first_minute_so_far as FMS
from companion.opening_plan import plan as P
from companion.opening_plan import routes as R
from companion.store import Store
from test_opening_plan_estimate_fit import est, frozen
from test_opening_plan_preview import es_answer, et

PB = P.load_playbook()
T930 = B.et_epoch(datetime(2026, 11, 13, 9, 30, tzinfo=P.ET))


def chart(bars, age_s=1.0, at_et="09:30:20"):
    return {"bars": bars, "at_et": at_et, "age_s": age_s, "error": ""}


def bar930(hi, lo, c, o=50.0, forming=True, time=T930):
    b = {"time": time, "open": o, "high": hi, "low": lo, "close": c, "volume": 0.0}
    if forming:
        b["forming"] = True
    return b


# ---- reading the minute so far from the charts' bars ----------------------------------------------

def test_the_0930_bar_is_read_from_the_charts_bars_only_from_0930_to_0935():
    answer = {"bars": {"XXXX": chart([{**bar930(50.1, 49.95, 50.05), "time": T930 - 60, "forming": False},
                                      bar930(50.1, 49.95, 50.05)])}}
    got = FMS.bars_by_name(answer, et(9, 30, 20), PB)
    assert got == {"XXXX": {"open": 50.0, "high": 50.1, "low": 49.95, "close": 50.05, "forming": True,
                            "as_of_et": "09:30:20"}}
    assert FMS.bars_by_name(answer, et(9, 30, 0), PB)["XXXX"]["high"] == 50.1
    # Not before the minute, and not from 09:35 ET (Edge Scanner's snapshot asks stop there).
    assert FMS.bars_by_name(answer, et(9, 29, 59), PB) == {}
    assert FMS.bars_by_name(answer, et(9, 35, 0), PB) == {}
    assert FMS.bars_by_name(answer, et(9, 34, 59), PB)["XXXX"]["close"] == 50.05


def test_an_old_answer_a_missing_bar_or_a_bad_bar_is_not_used():
    at = et(9, 30, 20)
    assert FMS.bars_by_name({"bars": {"XXXX": chart([bar930(50.1, 49.95, 50.05)], age_s=10.1)}}, at, PB) == {}
    assert FMS.bars_by_name({"bars": {"XXXX": chart([bar930(50.1, 49.95, 50.05)], age_s=None)}}, at, PB) == {}
    assert FMS.bars_by_name({"bars": {"XXXX": chart([bar930(50.1, 49.95, 50.05)], age_s=10.0)}}, at, PB) != {}
    assert FMS.bars_by_name({"bars": {"XXXX": chart([bar930(50.1, 49.95, 50.05, time=T930 - 60)])}}, at, PB) == {}
    assert FMS.bars_by_name({"bars": {"XXXX": chart([bar930(49.9, 50.1, 50.0)])}}, at, PB) == {}   # high below low
    assert FMS.bars_by_name({"bars": {"XXXX": chart([bar930(50.1, 0, 50.0)])}}, at, PB) == {}      # low of 0
    assert FMS.bars_by_name(None, at, PB) == {} and FMS.bars_by_name({"bars": "x"}, at, PB) == {}


# ---- the card's estimate on the minute so far -----------------------------------------------------

ROWS = [frozen("XXXX", 2.0, 50.0, None), frozen("YYYY", 1.0, 20.0, None)]
for _r in ROWS:
    _r["first_minute"] = None           # Edge Scanner has no 09:30 bar for them yet: NO_DATA


def at_0930(so_far, now=et(9, 30, 20), risk=Decimal(40)):
    return P.build_view(es_answer(None, frozen_rows=ROWS), now - timedelta(seconds=0.5), "",
                        {"spy_rv": {"rv20": 12.3, "through": "2026-11-12", "calm": False, "calm_max": 10.5}},
                        now, "", risk, now, PB, account=_acct(now), rates=_rates(), fit=_fit(now),
                        so_far=so_far)


def _acct(now):
    return {"balances": {"equity": 10000, "buyingPower": 40000, "dayTradingBuyingPower": 40000},
            "ok_at": now - timedelta(seconds=1), "private": False}


def _rates():
    return {"XXXX": {s: {"rates": {"dt": {"rate": 2.0}}} for s in ("LONG", "SHORT")}}


def _fit(now):
    return {"account": _acct(now), "room_share": Decimal("1"), "unknown_rate": Decimal("2.8"), "reserved": []}


SO_FAR = {"open": 50.0, "high": 50.10, "low": 49.95, "close": 50.05, "forming": True, "as_of_et": "09:30:20"}


def test_a_waiting_card_is_sized_on_the_minute_so_far():
    v = at_0930({"XXXX": SO_FAR})
    x, y = est(v, "XXXX"), est(v, "YYYY")
    assert v["rows"][0]["bar"]["state"] == P.NO_DATA
    # $40 at risk. XXXX so far 50.10 / 49.95: long entry 50.11, stop 49.95, risk 0.16 -> 250; short
    # entry 49.94, stop 50.10, risk 0.16 -> 250. Need 250 x 50.11 x 2.0 = 25,055.00.
    # YYYY has no minute so far: the typical bar 20.14 / 19.86, long entry 20.15, risk 0.29 -> 137,
    # need 137 x 20.15 x 2.8 = 7,729.54. Together 32,784.54 inside the room of 40,000: risk decides.
    assert x["basis"] == "so_far" and x["so_far"] == {"high": 50.1, "low": 49.95, "as_of_et": "09:30:20", "forming": True}
    assert (x["long"]["shares"], x["long"]["entry"], x["long"]["stop"], x["long"]["decided_by"]) == (250, 50.11, 49.95, "risk")
    assert (x["short"]["shares"], x["short"]["entry"], x["short"]["stop"]) == (250, 49.94, 50.1)
    # The minute is partly known, so there is no "usually" range on it.
    assert x["long"]["usually"] == [None, None]
    assert y["basis"] == "typical" and y["so_far"] is None and y["long"]["shares"] == 137
    assert v["estimate_fit"]["so_far"] == ["XXXX"]
    # The meter: 25,055.00 + 7,729.54 = 32,784.54 over 40,000 = 0.8196.
    assert v["estimate_fit"]["used"] == 0.8196


def test_a_new_high_in_the_minute_moves_the_number():
    # 09:30:26, a trade at 50.30 breaks the high: long entry 50.31, stop 49.95, risk 0.36 ->
    # floor(40 / 0.36) = 111; short entry 49.94, stop 50.30, risk 0.36 -> 111.
    v = at_0930({"XXXX": {**SO_FAR, "high": 50.30, "close": 50.28, "as_of_et": "09:30:26"}}, now=et(9, 30, 26))
    x = est(v, "XXXX")
    assert (x["long"]["shares"], x["short"]["shares"], x["so_far"]["as_of_et"]) == (111, 111, "09:30:26")


def test_a_tiny_minute_is_cut_by_the_room_as_place_all_would_be():
    # $500 at risk at 09:30:01, a one-trade minute of 50.00: long entry 50.01, stop 50.00, risk 0.01
    # -> 50,000, over the ticket's 10,000 share cap: 10,000 (notional cap 250,000 / 50.01 = 4,999).
    # Need 4,999 x 50.01 x 2.0 = 499,999.98; YYYY 1,724 x 20.15 x 2.8 = 97,268.08. Share 40,000 /
    # 597,268.06 = 0.066972, so XXXX floor(4,999 x 0.066972) = 334 and YYYY floor(1,724 x 0.066972) = 115.
    one = {**SO_FAR, "high": 50.0, "low": 50.0, "close": 50.0, "as_of_et": "09:30:01"}
    v = at_0930({"XXXX": one}, now=et(9, 30, 1), risk=Decimal(500))
    x, y = est(v, "XXXX"), est(v, "YYYY")
    assert (x["long"]["risk_shares"], x["long"]["shares"], x["long"]["decided_by"]) == (4999, 334, "room")
    assert y["long"]["shares"] == 115


def test_before_0930_and_for_a_card_with_its_own_bar_the_minute_so_far_is_not_used():
    # 09:27: the card is WAITING; a minute so far handed in by mistake is ignored (typical bar).
    v = at_0930({"XXXX": SO_FAR}, now=et(9, 27, 0))
    assert v["rows"][0]["bar"]["state"] == P.WAITING and est(v, "XXXX")["basis"] == "typical"
    # A card with Edge Scanner's own 09:30 bar sizes from it, as before; no estimate on it.
    rows = [frozen("XXXX", 2.0, 50.0, {"open": 50.0, "high": 50.4, "low": 49.9, "close": 50.1}), ROWS[1]]
    now = et(9, 31, 10)
    v = P.build_view(es_answer(None, frozen_rows=rows), now, "", None, now, "", Decimal(40), now, PB,
                     account=_acct(now), rates=_rates(), fit=_fit(now), so_far={"XXXX": SO_FAR})
    assert "estimate_fit" not in v["rows"][0] and v["rows"][0]["long"]["entry"] == 50.41


def test_the_minute_so_far_never_reaches_a_rows_own_bar_sides_or_shares():
    v = at_0930({"XXXX": SO_FAR})
    r = v["rows"][0]
    assert r["bar"]["high"] is None and r["long"] is None and r["shares"]["state"] == "NO_LEVELS"
    assert "so_far" not in r


# ---- the route reads the charts' last bars, never asking again ------------------------------------

def test_the_view_reads_the_charts_last_bars_and_asks_edge_scanner_nothing_more(tmp_path):
    BASE = "http://192.168.1.10:8772"
    now = et(9, 30, 20)
    asked = []

    def get(url, timeout):
        asked.append(url.split("?")[0].replace(BASE, ""))
        if url.endswith("/api/v2/clock"):
            return {"spy_rv": {"rv20": 12.3, "through": "2026-11-12", "calm": False, "calm_max": 10.5}}
        if "/plan-bars" in url:
            t = int(datetime(2026, 11, 13, 9, 30, tzinfo=P.ET).timestamp())
            return {"v": 1, "at": now.isoformat(), "error": "",
                    "bars": {"XXXX": [{"t": t, "open": 50.0, "high": 50.1, "low": 49.95, "close": 50.05,
                                       "volume": 0, "forming": True}]}}
        return es_answer(None, frozen_rows=ROWS)

    bars = B.Bars(BASE, get, now=lambda: now, mono=lambda: 100.0)
    app = FastAPI()
    store = Store(tmp_path / "companion.db")
    store.set_setting(R.RISK_KEY, "40")
    R.register(app, store, lambda r: None, env={"EDGE_SCANNER_URL": BASE}, now=lambda: now, get=get, bars=bars)
    c = TestClient(app)
    v = c.get("/api/opening-plan").json()           # no chart bars yet: the typical bar
    assert v["rows"][0]["estimate_fit"]["basis"] == "typical"
    c.get("/api/opening-plan/bars?tickers=XXXX,YYYY")
    n = len(asked)
    v = c.get("/api/opening-plan").json()
    assert v["rows"][0]["estimate_fit"]["basis"] == "so_far"
    assert v["rows"][0]["estimate_fit"]["so_far"]["high"] == 50.1
    assert "/api/v2/ov-picks/plan-bars" not in asked[n:]   # the view itself never asks for bars
    assert asked.count("/api/v2/ov-picks/plan-bars") == 1


def test_the_demo_grows_a_0930_minute_for_the_card_with_no_bar(tmp_path):
    from companion.opening_plan.demo_feed import demo_clock
    app = FastAPI()
    store = Store(tmp_path / "companion.db")
    store.set_setting(R.RISK_KEY, "250")
    seen = []
    for start in ("09:30:08", "09:30:44"):
        R.register(app := FastAPI(), store, lambda r: None, demo=True, env={}, now=demo_clock(start),
                   get=lambda u, t: (_ for _ in ()).throw(AssertionError(u)))
        v = TestClient(app).get("/api/opening-plan").json()
        d = next(r for r in v["rows"] if r["ticker"] == "DDDD")
        assert d["bar"]["state"] == P.NO_DATA and d["estimate_fit"]["basis"] == "so_far"
        seen.append((d["estimate_fit"]["so_far"]["high"], d["estimate_fit"]["so_far"]["low"]))
    # Later in the minute the range is wider, never narrower.
    assert seen[1][0] > seen[0][0] and seen[1][1] < seen[0][1]
    # From 09:31 the demo has no forming minute: the card waits on the typical bar, as before.
    R.register(app := FastAPI(), store, lambda r: None, demo=True, env={}, now=demo_clock("09:31:05"),
               get=lambda u, t: None)
    d = next(r for r in TestClient(app).get("/api/opening-plan").json()["rows"] if r["ticker"] == "DDDD")
    assert d["estimate_fit"]["basis"] == "typical"
