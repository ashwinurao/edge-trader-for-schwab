"""Swap one Opening plan pick for another name of OV's ranked list, 09:25 to 09:30 ET (Ash, project
thread "Swap Opening plan picks and cancel orders", 2026-12-17 13:09 UTC), with the armed plan taking
the swapped pick (his words 13:14:57 UTC: "actually B, armed plan should take that pick"), and a
Cancel order button like Flip and Chase.

Companion/opening_plan/overrides.py, feed.Feed.post_names, tape.EsTape.allow_extra, the override
route, PlanDesk._replaced_text, and the A1 page. Every number is worked by hand beside it. Nothing here
talks to Schwab or Edge Scanner: the fake broker of tests/test_trading.py and fake GET and POST.

Day 2026-11-13 (a Friday). The ranked list: AAAA 1, BBBB 2, CCCC 3, DDDD 4, EEEE 5, FFFF 6.
EEEE's 09:30 bar: high 55.60, low 55.20. Long trigger 55.61, stop 55.20, 0.41 a share; $100 buys
floor(100 / 0.41) = 243 shares. Short trigger 55.19, stop 55.60, 0.41 a share, 243.
"""
import json
import threading
import time as _time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from companion import plan_entries
from companion.opening_plan import engine, feed as F
from companion.opening_plan import overrides as O
from companion.opening_plan import plan as P
from companion.opening_plan import routes as R
from companion.opening_plan import tape as T
from companion.store import Store
from test_opening_plan_tape import TAPE_RULES, at, body, spy, sym, z
from test_plan_entries import answer, pick, rig  # noqa: F401  (rig is a fixture)

PB = P.load_playbook()
ET = P.ET
STATIC = Path(R.__file__).parent / "static"


def et(h, m, s=0.0):
    return (datetime(2026, 11, 13, h, m, tzinfo=ET) + timedelta(seconds=s)).astimezone(timezone.utc)


def ranked(first_minute=True):
    """AAAA..DDDD are OV's picks 1 to 4; EEEE and FFFF are ranks 5 and 6 (OV's list goes on)."""
    rows = [pick(1, "AAAA", 42.48, 41.92, 42.37), pick(2, "BBBB", 20.50, 20.00, 20.10),
            pick(3, "CCCC", 71.84, 71.20, 71.70), pick(4, "DDDD", 10.40, 10.00, 10.05),
            pick(5, "EEEE", 55.60, 55.20, 55.50), pick(6, "FFFF", 33.30, 32.80, 33.10)]
    for r in rows[4:]:
        r["top"] = False
    if not first_minute:
        for r in rows:
            r.pop("first_minute")
    return answer(rows)


class Mem:
    """The settings table, in memory."""
    def __init__(self, d=None):
        self.d = dict(d or {})

    def get_setting(self, k, default=None):
        return self.d.get(k, default)

    def set_setting(self, k, v):
        self.d[k] = v


def swaps(store=None, at_=None, demo=False):
    clock = {"t": at_ or et(9, 27)}
    o = O.Overrides(store if store is not None else Mem(), lambda: clock["t"], demo=demo)
    o.clock = clock
    return o


def change(o, slot, name, body_=None, state="OK", records=None, tell=None, at_=None):
    return o.change(slot, name, ranked() if body_ is None else body_, state, at_ or o.clock["t"], 1, 4,
                    records or {}, tell)


# ---------------------------------------------------------------- the window

@pytest.mark.parametrize("h, m, s, open_", [
    (9, 24, 59.9, False),         # the picks freeze at 09:25:00
    (9, 25, 0, True),
    (9, 29, 59.9, True),
    (9, 30, 0, False),            # the opening minute starts: closed (the armed plan acts from 09:30:59)
    (9, 31, 5, False),
])
def test_overrides_work_from_0925_to_0930_only(h, m, s, open_):
    assert (O.window_reason(et(h, m, s)) == "") is open_


def test_a_weekend_is_not_a_window():
    sat = datetime(2026, 11, 14, 9, 27, tzinfo=ET)
    assert O.window_reason(sat) == "Not a market day."


def test_the_window_closes_before_anything_the_plan_can_send():
    """The earliest an armed send can leave is the playbook's early rest, 09:30:59; a click needs the
    final 09:30 bar, 09:31:00 on. The window ends at 09:30:00, before both."""
    raw = json.loads(P.PLAYBOOK_FILE.read_text())
    rest = datetime.strptime(raw["armed"]["early_rest_et"]["value"], "%H:%M:%S").time()
    assert O.CLOSE_ET < rest and O.CLOSE_ET == datetime.strptime("09:30:00", "%H:%M:%S").time()


# ---------------------------------------------------------------- apply: the picks answer with the swap

def tickers(body_):
    return [(p["rank"], p["ticker"]) for p in body_["day"]["picks"]]


def test_the_swapped_name_takes_the_slot_with_its_own_levels():
    body_ = ranked()
    got = O.apply(body_, {2: {"ticker": "EEEE", "from": "BBBB"}}, 1, 4)
    # BBBB (slot 2) is out, EEEE comes up under rank 2 with its own bar, and is not also listed at 5.
    assert tickers(got) == [(1, "AAAA"), (2, "EEEE"), (3, "CCCC"), (4, "DDDD"), (6, "FFFF")]
    row = got["day"]["picks"][1]
    assert row["first_minute"] == {"open": 55.50, "high": 55.60, "low": 55.20, "close": 55.50}
    assert row["override"] == {"from": "BBBB", "ok": True, "ov_rank": 5, "text": ""}
    assert tickers(body_)[1] == (2, "BBBB") and "override" not in body_["day"]["picks"][1]      # never changes the input


def test_no_swaps_or_no_picks_give_the_answer_back_as_it_came():
    body_ = ranked()
    assert O.apply(body_, {}, 1, 4) is body_
    assert O.apply(None, {2: {"ticker": "EEEE"}}, 1, 4) is None
    nopicks = {"set_up": True, "day": {"has_picks": False, "picks": []}}
    assert O.apply(nopicks, {2: {"ticker": "EEEE"}}, 1, 4) is nopicks


def test_a_swapped_name_that_left_the_list_keeps_its_row_with_no_levels_and_says_why():
    got = O.apply(ranked(), {2: {"ticker": "GGGG", "from": "BBBB"}}, 1, 4)
    row = got["day"]["picks"][1]
    assert (row["rank"], row["ticker"], "first_minute" in row) == (2, "GGGG", False)
    assert row["override"]["ok"] is False and "not on today's ranked list any more" in row["override"]["text"]


def test_a_swapped_name_that_became_another_picks_own_is_not_shown_twice():
    got = O.apply(ranked(), {2: {"ticker": "CCCC", "from": "BBBB"}}, 1, 4)     # CCCC is OV's pick 3 now
    assert [r["ticker"] for r in got["day"]["picks"][:4]] == ["AAAA", "CCCC", "CCCC", "DDDD"]
    assert got["day"]["picks"][1]["override"]["ok"] is False
    assert "first_minute" not in got["day"]["picks"][1] and "first_minute" in got["day"]["picks"][2]


def test_two_slots_cannot_hold_the_same_name():
    got = O.apply(ranked(), {2: {"ticker": "EEEE", "from": "BBBB"}, 3: {"ticker": "EEEE", "from": "CCCC"}}, 1, 4)
    ok = [r for r in got["day"]["picks"] if (r.get("override") or {}).get("ok")]
    bad = [r for r in got["day"]["picks"] if r.get("override") and not r["override"]["ok"]]
    assert [r["rank"] for r in ok] == [2] and [r["rank"] for r in bad] == [3]


def test_the_view_sizes_the_swapped_name_from_its_own_bar_and_marks_it():
    now = et(9, 31, 10)
    swapped = O.apply(ranked(), {2: {"ticker": "EEEE", "from": "BBBB"}}, 1, 4)
    clk = {"spy_rv": {"rv20": 12.3, "through": "2026-11-12", "calm": False, "calm_max": 10.5}}
    v = P.build_view(swapped, now - timedelta(seconds=0.5), "", clk, now - timedelta(seconds=10), "",
                     Decimal("100"), now, PB)
    assert [r["ticker"] for r in v["rows"]] == ["AAAA", "EEEE", "CCCC", "DDDD"]
    row = v["rows"][1]
    # long 55.60 + 0.01 = 55.61, stop 55.20: 0.41 a share; $100 / 0.41 = 243.9 -> 243. Short 55.19, stop 55.60: 243.
    assert (row["rank"], row["bar"]["state"]) == (2, "FINAL")
    assert (row["long"]["entry"], row["long"]["stop"], row["long"]["shares"]) == (55.61, 55.20, 243)
    assert (row["short"]["entry"], row["short"]["stop"], row["short"]["shares"]) == (55.19, 55.60, 243)
    assert row["override"]["from"] == "BBBB" and v["rows"][0]["override"] is None


def test_a_row_with_no_levels_never_sizes():
    now = et(9, 31, 10)
    gone = O.apply(ranked(), {2: {"ticker": "GGGG", "from": "BBBB"}}, 1, 4)
    v = P.build_view(gone, now - timedelta(seconds=0.5), "", {"spy_rv": None}, None, "", Decimal("100"), now, PB)
    row = v["rows"][1]
    assert row["ticker"] == "GGGG" and row["long"] is None and row["short"] is None
    assert row["bar"]["state"] == P.NO_LIVE


# ---------------------------------------------------------------- change: the rules, in words

def test_a_swap_is_kept_for_the_day_and_tells_edge_scanner_first():
    o = swaps()
    told = []
    got = change(o, 2, "eeee", tell=lambda names: told.append(names) or "")
    assert got == {"ok": True, "slot": 2, "ticker": "EEEE", "from": "BBBB", "changed": True}
    assert told == [["EEEE"]]
    assert o.replaced() == {"BBBB"} and o.swapped_in() == {"EEEE": 2}
    assert o.slots()[2]["ticker"] == "EEEE"


def test_the_swap_survives_a_restart_and_is_for_that_day_only():
    mem = Mem()
    change(swaps(mem), 2, "EEEE")
    assert swaps(mem).replaced() == {"BBBB"}                          # a new object over the same settings
    assert swaps(mem, at_=et(9, 27) + timedelta(days=1)).replaced() == set()     # the next ET day starts clean


def test_edge_scanner_refusing_the_name_leaves_the_plan_as_it_was():
    o = swaps()
    got = change(o, 2, "EEEE", tell=lambda names: "The opening recorder is off, so it records no extra name.")
    assert got["ok"] is False and "recorder is off" in got["error"] and got["error"].endswith("Nothing was changed.")
    assert o.slots() == {} and o.replaced() == set()


def test_a_request_that_blows_up_is_a_refusal_too():
    def tell(names):
        raise OSError("down")
    got = change(swaps(), 2, "EEEE", tell=tell)
    assert got["ok"] is False and "did not answer" in got["error"]


def test_a_second_swap_sends_the_whole_list():
    o = swaps()
    told = []
    change(o, 2, "EEEE", tell=lambda n: told.append(n) or "")
    change(o, 4, "FFFF", tell=lambda n: told.append(n) or "")
    assert told == [["EEEE"], ["EEEE", "FFFF"]]


@pytest.mark.parametrize("name, words", [
    ("GGGG", "not on OV's ranked list today"),            # outside the list: Edge Trader has no levels for it
    ("CCCC", "already in the plan as OV's pick 3"),
    ("not a ticker!", "Type a ticker"),
])
def test_names_it_will_not_take(name, words):
    got = change(swaps(), 2, name)
    assert got["ok"] is False and words in got["error"]


def test_the_refusal_for_a_name_off_the_list_offers_the_names_on_it():
    assert "Names on today's list: EEEE, FFFF." in change(swaps(), 2, "GGGG")["error"]


def test_a_name_that_is_already_another_picks_override_is_refused():
    o = swaps()
    change(o, 2, "EEEE")
    got = change(o, 3, "EEEE")
    assert got["ok"] is False and "already another pick's override" in got["error"]


@pytest.mark.parametrize("rec", [
    {"state": "SENT", "order_id": 55},
    {"state": "SENDING"},
    {"state": "UNKNOWN"},
    {"state": "RED", "order_id": 9},
    {"taken": True},
    {"state": "NONE", "flips": 1},
    {"order_id": 7},
])
def test_a_pick_with_an_order_or_a_click_today_stays(rec):
    got = change(swaps(), 2, "EEEE", records={"BBBB": rec})
    assert got["ok"] is False and "BBBB already has an order or a click today" in got["error"]


def test_a_name_with_an_order_today_is_not_swapped_in():
    got = change(swaps(), 2, "EEEE", records={"EEEE": {"state": "SENT", "order_id": 5}})
    assert got["ok"] is False and "EEEE already has an order or a click today" in got["error"]


def test_a_cleared_row_record_is_not_an_order():
    got = change(swaps(), 2, "EEEE", records={"BBBB": {"state": "NONE", "order_id": None}})
    assert got["ok"] is True


def test_outside_the_window_nothing_changes():
    o = swaps(at_=et(9, 30, 0))
    got = change(o, 2, "EEEE")
    assert got["ok"] is False and "closed at 09:30 ET" in got["error"] and o.slots() == {}
    assert "open at 09:25 ET" in change(swaps(at_=et(9, 24, 59)), 2, "EEEE")["error"]


def test_no_frozen_picks_no_swap():
    got = change(swaps(), 2, "EEEE", state="PREVIEW")
    assert got["ok"] is False and "not frozen" in got["error"]


def test_a_slot_that_is_not_a_pick_is_refused():
    assert "no pick 5" in change(swaps(), 5, "FFFF")["error"]
    assert "Name the pick" in change(swaps(), None, "FFFF")["error"]


def test_back_to_ovs_pick_by_a_blank_or_the_picks_own_name():
    o = swaps()
    change(o, 2, "EEEE")
    told = []
    back = change(o, 2, "", tell=lambda n: told.append(n) or "")
    assert back == {"ok": True, "slot": 2, "ticker": "BBBB", "from": "BBBB", "changed": True} and told == [[]]
    assert o.replaced() == set()
    change(o, 2, "EEEE")
    assert change(o, 2, "bbbb")["changed"] is True and o.slots() == {}
    assert change(o, 2, "")["changed"] is False                          # nothing to undo


def test_a_reset_is_made_even_when_edge_scanner_does_not_answer():
    o = swaps()
    change(o, 2, "EEEE")
    got = change(o, 2, "", tell=lambda n: "no answer")
    assert got["ok"] is True and "Edge Scanner was not told" in got["note"] and o.slots() == {}


def test_a_reset_of_a_swapped_name_with_an_order_is_refused():
    o = swaps()
    change(o, 2, "EEEE")
    got = change(o, 2, "", records={"EEEE": {"state": "SENT", "order_id": 3}})
    assert got["ok"] is False and "EEEE already has an order" in got["error"] and o.slots()[2]["ticker"] == "EEEE"


def test_records_that_do_not_read_refuse_everything():
    mem = Mem({O.KEY.format(day="2026-11-13"): "not json"})
    o = swaps(mem)
    got = change(o, 2, "EEEE")
    assert got["ok"] is False and "do not read" in got["error"]
    with pytest.raises(RuntimeError):
        o.replaced()                                    # the armed plan refuses on this (PlanDesk._replaced_text)


def test_describe_says_when_it_works_and_which_names_it_may_use():
    o = swaps()
    d = o.describe(ranked(), "OK", et(9, 27), 1, 4)
    assert d["open"] is True and d["reason"] == "" and (d["from_et"], d["until_et"]) == ("09:25", "09:30")
    assert d["names"] == [{"ticker": "EEEE", "rank": 5}, {"ticker": "FFFF", "rank": 6}]
    change(o, 2, "EEEE")
    assert o.describe(ranked(), "OK", et(9, 27), 1, 4)["slots"] == {"2": {"ticker": "EEEE", "from": "BBBB"}}
    late = o.describe(ranked(), "OK", et(9, 30, 1), 1, 4)
    assert late["open"] is False and "closed at 09:30" in late["reason"] and late["names"] == []
    assert o.describe(ranked(), "PREVIEW", et(9, 27), 1, 4)["open"] is False


# ---------------------------------------------------------------- the route, end to end

def _guard(request: Request) -> None:
    if request.headers.get("x-companion") != "1":
        raise HTTPException(403, "missing X-Companion header")


H = {"X-Companion": "1"}
URL = "http://192.168.1.10:8772"


class Net:
    """Fake Edge Scanner: the picks and clock answers, and the plan-names POST."""
    def __init__(self, rows=None, says=None):
        self.rows, self.says, self.posts = rows or ranked(first_minute=False), says, []

    def get(self, url, timeout):
        if url.endswith("/api/v2/clock"):
            return {"spy_rv": {"rv20": 12.3, "through": "2026-11-12", "calm": False, "calm_max": 10.5}}
        return self.rows

    def post(self, url, body_, timeout):
        self.posts.append((url, body_, timeout))
        if isinstance(self.says, BaseException):
            raise self.says                       # Edge Scanner is down
        if self.says:                             # Edge Scanner answers no, in words (http_post returns it)
            return {"ok": False, "error": self.says, "http": 409}
        return {"ok": True, "names": body_["names"], "changed": True}


def make(tmp_path, net, clock):
    app = FastAPI()
    store = Store(tmp_path / "c.db")
    R.register(app, store, _guard, env={"EDGE_SCANNER_URL": URL}, now=lambda: clock["t"], get=net.get, post=net.post)
    return app, TestClient(app)


def test_the_route_swaps_the_pick_tells_edge_scanner_and_the_view_follows(tmp_path):
    net, clock = Net(), {"t": et(9, 27)}
    app, c = make(tmp_path, net, clock)
    v = c.get("/api/opening-plan").json()
    assert v["override"]["open"] is True and [n["ticker"] for n in v["override"]["names"]] == ["EEEE", "FFFF"]
    assert c.post("/api/opening-plan/override", json={"slot": 2, "ticker": "EEEE"}).status_code == 403
    got = c.post("/api/opening-plan/override", json={"slot": 2, "ticker": "eeee"}, headers=H).json()
    assert got == {"ok": True, "slot": 2, "ticker": "EEEE", "from": "BBBB", "changed": True}
    assert net.posts == [(URL + "/api/v2/ov-picks/plan-names", {"day": "2026-11-13", "names": ["EEEE"]},
                          PB.timeout_seconds)]
    v = c.get("/api/opening-plan").json()
    assert [r["ticker"] for r in v["rows"]] == ["AAAA", "EEEE", "CCCC", "DDDD"]
    assert v["rows"][1]["override"]["from"] == "BBBB" and v["rows"][1]["rank"] == 2
    assert v["override"]["slots"] == {"2": {"ticker": "EEEE", "from": "BBBB"}}
    assert app.state.opening_plan_replaced() == {"BBBB"} and app.state.opening_plan_swapped_in() == {"EEEE": 2}
    # The armed plan's cached view carries the swap too.
    assert [r["ticker"] for r in app.state.opening_plan_view_cached()["rows"]][1] == "EEEE"
    back = c.post("/api/opening-plan/override", json={"slot": 2, "ticker": ""}, headers=H).json()
    assert back["ok"] is True and back["ticker"] == "BBBB"
    assert [r["ticker"] for r in c.get("/api/opening-plan").json()["rows"]][1] == "BBBB"
    assert net.posts[-1][1]["names"] == []


def test_the_route_refuses_in_words_and_changes_nothing(tmp_path):
    net, clock = Net(says="Too late for EEEE."), {"t": et(9, 27)}
    app, c = make(tmp_path, net, clock)
    got = c.post("/api/opening-plan/override", json={"slot": 2, "ticker": "EEEE"}, headers=H).json()
    assert got["ok"] is False and "Too late for EEEE." in got["error"] and "Nothing was changed" in got["error"]
    net.says = OSError("down")                    # and when it does not answer at all, the swap is refused too
    down = c.post("/api/opening-plan/override", json={"slot": 2, "ticker": "EEEE"}, headers=H).json()
    assert down["ok"] is False and "did not answer" in down["error"] and "Nothing was changed" in down["error"]
    assert [r["ticker"] for r in c.get("/api/opening-plan").json()["rows"]][1] == "BBBB"
    clock["t"] = et(9, 30, 5)
    net.says = None
    late = c.post("/api/opening-plan/override", json={"slot": 2, "ticker": "EEEE"}, headers=H).json()
    assert late["ok"] is False and "closed at 09:30 ET" in late["error"]
    assert c.post("/api/opening-plan/override", json=["no"], headers=H).status_code == 400


def test_the_route_never_asks_edge_scanner_to_record_a_refused_swap(tmp_path):
    net, clock = Net(), {"t": et(9, 27)}
    app, c = make(tmp_path, net, clock)
    for body_ in ({"slot": 2, "ticker": "GGGG"}, {"slot": 2, "ticker": "CCCC"}, {"slot": 9, "ticker": "EEEE"}):
        assert c.post("/api/opening-plan/override", json=body_, headers=H).json()["ok"] is False
    assert net.posts == []


def test_the_only_writes_of_the_package_are_settings(tmp_path):
    app, c = make(tmp_path, Net(), {"t": et(9, 27)})
    posts = sorted(r.path for r in app.routes if "POST" in (getattr(r, "methods", None) or set()))
    assert posts == ["/api/opening-plan/override", "/api/opening-plan/risk"]


def test_the_demo_swaps_in_memory_and_makes_no_request(tmp_path):
    posts = []
    app = FastAPI()
    R.register(app, Store(tmp_path / "d.db"), _guard, demo=True, env={}, now=lambda: et(9, 27),
               get=lambda u, t: None, post=lambda *a: posts.append(a))
    c = TestClient(app)
    v = c.get("/api/opening-plan").json()
    assert [r["ticker"] for r in v["rows"]] == ["AAAA", "BBBB", "CCCC", "DDDD"] and v["override"]["open"]
    names = [n["ticker"] for n in v["override"]["names"]]
    assert names, "the demo list has names past the top four"
    got = c.post("/api/opening-plan/override", json={"slot": 2, "ticker": names[0]}, headers=H).json()
    assert got["ok"] is True and posts == []
    assert [r["ticker"] for r in c.get("/api/opening-plan").json()["rows"]][1] == names[0]


# ---------------------------------------------------------------- Edge Scanner's POST

def test_post_names_says_what_edge_scanner_answered():
    pb = PB
    sent = []

    def post_ok(url, b, t):
        sent.append((url, b, t))
        return {"ok": True, "names": b["names"], "changed": True}
    f = F.Feed(URL, pb, get=lambda u, t: {}, post=post_ok)
    assert f.post_names("2026-11-13", ["EEEE"]) == ""
    assert sent == [(URL + "/api/v2/ov-picks/plan-names", {"day": "2026-11-13", "names": ["EEEE"]}, pb.timeout_seconds)]
    for answer_, words in (({"ok": False, "error": "Too late for EEEE."}, "Too late for EEEE."),
                           ("nope", "not understood"),
                           ({"ok": False}, "did not take")):
        assert words in F.Feed(URL, pb, get=lambda u, t: {}, post=lambda u, b, t, a=answer_: a).post_names("d", ["X"])


@pytest.mark.parametrize("exc, words", [
    (HTTPError("u", 404, "nf", {}, None), "does not know plan names yet"),
    (HTTPError("u", 500, "err", {}, None), "HTTP 500"),
    (URLError("refused"), "did not answer"),
    (TimeoutError("slow"), "did not answer"),
])
def test_post_names_failures_are_words_never_exceptions(exc, words):
    def post(u, b, t):
        raise exc
    assert words in F.Feed(URL, PB, get=lambda u, t: {}, post=post).post_names("d", ["X"])


class _Server(BaseHTTPRequestHandler):
    seen = []
    mode = "ok"

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        _Server.seen.append((self.path, self.headers.get("Content-Type"), self.headers.get("Origin"), self.rfile.read(n)))
        if _Server.mode == "ok":
            code, out = 200, {"ok": True, "names": ["EEEE"], "changed": True}
        elif _Server.mode == "late":
            code, out = 409, {"ok": False, "error": "Names are taken until 09:30:00 ET."}
        else:
            code, out = 404, {"detail": "Not Found"}
        raw = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture
def local_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Server.seen, _Server.mode = [], "ok"
    yield srv
    srv.shutdown()


def test_http_post_sends_json_without_a_proxy_or_origin(local_server, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")            # a proxy setting must not take a LAN call away
    url = f"http://127.0.0.1:{local_server.server_port}/api/v2/ov-picks/plan-names"
    assert F.http_post(url, {"day": "d", "names": ["EEEE"]}, 1.5)["ok"] is True
    (path, ctype, origin, raw), = _Server.seen
    assert (path, ctype, origin) == ("/api/v2/ov-picks/plan-names", "application/json", None)
    assert json.loads(raw) == {"day": "d", "names": ["EEEE"]}


def test_http_post_returns_edge_scanners_own_words_on_a_409_and_raises_on_a_404(local_server):
    url = f"http://127.0.0.1:{local_server.server_port}/api/v2/ov-picks/plan-names"
    _Server.mode = "late"
    got = F.http_post(url, {}, 1.5)
    assert got["ok"] is False and got["error"] == "Names are taken until 09:30:00 ET." and got["http"] == 409
    _Server.mode = "old"
    with pytest.raises(HTTPError):
        F.http_post(url, {}, 1.5)
    f = F.Feed(f"http://127.0.0.1:{local_server.server_port}", PB, get=lambda u, t: {})
    assert "does not know plan names yet" in f.post_names("d", ["X"])


# ---------------------------------------------------------------- the tape: extras are picks only while swapped in

def extra_body(extra=("EEEE",)):
    syms = {"AAA": sym(50.00, "09:31:00.050"), "BBB": sym(50.00, "09:31:00.050"), "EEEE": sym(60.0, "09:31:00.050"),
            "SPY": spy()}
    b = body(symbols=syms, tickers=("AAA", "BBB", "SPY"))
    b["extra"] = list(extra)
    return b


def test_an_extra_is_a_pick_only_while_it_is_swapped_in():
    now = at("09:31:00.200")
    assert [p["symbol"] for p in T.reading_from(extra_body(), now)["picks"]] == ["AAA", "BBB"]
    # A bare name ranks after the top tickers; a swapped-in name takes its slot's rank, which is what the
    # engine acts on (it reads ranks rank_from..rank_to only: the armed plan found this in its end-to-end test).
    got = T.reading_from(extra_body(), now, extra_ok={"eeee"})
    assert [(p["symbol"], p["rank"]) for p in got["picks"]] == [("AAA", 1), ("BBB", 2), ("EEEE", 3)]
    slot = T.reading_from(extra_body(), now, extra_ok={"eeee": 2})
    assert [(p["symbol"], p["rank"]) for p in slot["picks"]] == [("AAA", 1), ("BBB", 2), ("EEEE", 2)]
    assert got["picks"][2]["last"] == 60.0
    assert [p["symbol"] for p in T.reading_from(extra_body(("ZZZZ",)), now, extra_ok={"EEEE": 2})["picks"]] == ["AAA", "BBB"]
    plain = body(symbols={"AAA": sym(50.00, "09:31:00.050"), "BBB": sym(50.00, "09:31:00.050"), "SPY": spy()})
    assert T.reading_from(plain, now, extra_ok={"EEEE"})["picks"] == T.reading_from(plain, now)["picks"]   # no `extra` at all


def test_an_extra_that_is_also_a_top_pick_is_not_listed_twice():
    got = T.reading_from(extra_body(("AAA",)), at("09:31:00.200"), extra_ok={"AAA"})
    assert [p["symbol"] for p in got["picks"]] == ["AAA", "BBB"]


def test_the_live_reader_follows_the_swaps_between_reads():
    now = {"t": at("09:31:00.200")}
    src = extra_body()
    tape = T.EsTape(URL, TAPE_RULES, get=lambda u, t: src, wall=lambda: now["t"])
    swapped = {}
    tape.allow_extra = lambda: swapped
    assert [p["symbol"] for p in tape.read()["picks"]] == ["AAA", "BBB"]
    swapped["EEEE"] = 2                                  # swapped in: the same answer, read again, now has it
    assert [(p["symbol"], p["rank"]) for p in tape.read()["picks"]] == [("AAA", 1), ("BBB", 2), ("EEEE", 2)]
    swapped.clear()
    assert [p["symbol"] for p in tape.read()["picks"]] == ["AAA", "BBB"]

    def boom():
        raise RuntimeError("records do not read")
    tape.allow_extra = boom                              # when unsure, an extra is not a pick
    assert [p["symbol"] for p in tape.read()["picks"]] == ["AAA", "BBB"]


# ---------------------------------------------------------------- the armed plan: never the name swapped out

def place_o():
    return engine.order_for("long", Decimal("42.48"), Decimal("41.92"), Decimal(100),
                            engine.rules_from(json.loads(plan_entries.PLAYBOOK_FILE.read_text(encoding="utf-8"))))


def test_the_armed_plan_sends_nothing_for_a_name_swapped_out(rig):
    rig.desk._replaced = lambda: {"AAAA"}
    r = rig.desk.place_auto("AAAA", "LONG", place_o())
    assert r["ok"] is False and r.get("not_sent") is True
    assert "AAAA was swapped out of today's plan by your override" in r["error"]
    assert rig.broker.placed == [] and rig.sent == []


def test_the_armed_plan_sends_nothing_when_the_override_records_do_not_read(rig):
    def boom():
        raise RuntimeError("bad json")
    rig.desk._replaced = boom
    r = rig.desk.place_auto("AAAA", "LONG", place_o())
    assert r["ok"] is False and "override records could not be read" in r["error"] and rig.broker.placed == []


def test_other_names_and_a_desk_with_no_overrides_send_as_before(rig):
    assert rig.desk._replaced is None
    assert rig.desk.place_auto("AAAA", "LONG", place_o())["ok"] is True
    rig.desk._replaced = lambda: {"BBBB"}
    r = rig.desk.place_auto("CCCC", "LONG", place_o())
    assert "swapped out" not in (r.get("error") or "")


def test_a_click_on_a_name_swapped_out_finds_no_row(rig):
    """Place by click reads the view's rows; a swapped-out name has none (the view shows the swap)."""
    swapped = O.apply(ranked(), {1: {"ticker": "EEEE", "from": "AAAA"}}, 1, 4)
    view = P.build_view(swapped, et(9, 31, 9), "", {"spy_rv": None}, None, "", Decimal("100"), et(9, 31, 10), PB)
    rig.desk._view = lambda: view
    r = rig.desk.place("AAAA", "LONG", {"trigger": "42.49", "stop": "41.92", "shares": 1})
    assert r["ok"] is False and "is not on today's plan" in r["error"] and rig.broker.placed == []


# ---------------------------------------------------------------- the A1 page

A1 = (STATIC / "opening_plan_a1.html").read_text(encoding="utf-8")
TABLE = (STATIC / "opening_plan.html").read_text(encoding="utf-8")


def test_the_page_makes_the_ticker_a_box_while_overrides_are_open():
    assert "data-edit=" in A1 and 'id="tkin"' in A1 and 'list="ovnames"' in A1 and '<datalist id="ovnames">' in A1
    assert 'post("/api/opening-plan/override"' in A1
    assert "const canEdit = !!ovs.open" in A1                    # the server says when (view["override"]["open"])
    assert 'ev.key === "Enter"' in A1 and 'ev.key === "Escape"' in A1
    assert "data-reset=" in A1                                   # back to OV's pick


def test_the_page_keeps_the_box_being_typed_in_across_refreshes():
    assert 'if (S.editing !== row.ticker || !el.querySelector("#tkin")) el.querySelector(".hd").innerHTML' in A1


def test_cancel_stands_beside_flip_and_chase_as_a_button_of_their_size():
    assert ".ob.cancel {" in A1
    # Where Flip and Chase show, and when a placed entry is not yet resting (acknowledging), Cancel shows
    # as a button, decided by the server's own answer (e.cancel is "" when its Cancel would go).
    # `!!e &&` first: with the plan buttons off (or a failed entries read) `e` is null, and reading
    # e.cancel threw inside render, so the page drew one card of four (review of PR #67, 2026-12-17).
    assert 'const canCancel = !!e && !e.cancel && !!ent.order_id && ent.state !== "RED";' in A1
    assert A1.count("bigCancel(") >= 4  # the definition and the WORK, FLIP, CHASE and PLACE uses
    flip = A1[A1.index('if (k === "FLIP")'):A1.index("const placed = anyEntryToday();")]
    assert 'class="ob flip"' in flip and 'bigCancel("Cancel order")' in flip
    work = A1[A1.index('if (k === "WORK")'):A1.index('if (k === "FLIP")')]
    assert 'bigCancel("Cancel order")' in work
    chase = A1[A1.index('if (k === "CHASE")'):A1.index('if (k === "PLACE")')]
    assert "canCancel ? bigCancel(" in chase


def test_the_arm_dialog_names_the_swap():
    assert "Your override:" in TABLE and "t.swapped" in TABLE
