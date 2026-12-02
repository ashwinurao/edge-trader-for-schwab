"""The early rest: the armed plan rests each pick's entry at 09:30:59 ET on the first minute so far
(companion/plan_auto/executor.py, companion/opening_plan/engine.py, companion/opening_plan/tape.py).

Ash, Edge Trader project thread "Rest opening entries before the bell", 2026-12-02 15:28:41 UTC: "yes,
build that"; his card pick "09:30:59" at 15:43:23 UTC. Its own switch, EDGE_TRADER_PLAN_EARLY_REST=1.

Against the fake broker of tests/test_trading.py and the fake open tape of tests/test_plan_auto.py, on
a fake clock: nothing here talks to Schwab or Edge Scanner. The ranges so far are the final 09:30 bars
of tests/test_plan_auto.py unless a test moves them, so the orders are its hand-worked ones (WANT).
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from companion.opening_plan import engine
from companion.opening_plan import tape as T
from companion.plan_auto import EARLY_FLAG
from companion.plan_auto import arming as A
from companion.plan_auto import executor as X
from companion import plan_size
from companion.opening_plan import plan as P
from test_plan_auto import (CARDS, ENV, NEAREST_FIRST, PB_RAW, PICKS, TAPE_RULES, Tape, View, arm, et, lines,  # noqa: F401
                            placed, qty, rig, run, want_req, without_id)
from test_plan_entries import answer, pick as es_pick

EARLY_ENV = {**ENV, EARLY_FLAG: "1"}


class EarlyTape(Tape):
    """The fake tape with the first minute so far (tape.py `so_far`) and a 09:30 bar that is final only
    from `final_at` (the snapshot's minute bar showed it from 09:31:00.08 on 2026-11-13)."""

    def __init__(self, clock):
        super().__init__(clock)
        self.final_at = et(9, 31, 0.3)
        self.so_far = {s: (v[1], v[2]) for s, v in PICKS.items()}   # (high, low) so far
        self.so_far_age = 0.4                                        # its trades request began this long ago
        self.final = {s: (v[1], v[2]) for s, v in PICKS.items()}

    def read(self):
        now = self.clock.now()
        self.ranges = {s: (r if now >= self.final_at else None) for s, r in self.final.items()}
        r = super().read()
        for p in r.get("picks") or []:
            hl = self.so_far.get(p["symbol"])
            p["so_far"] = None if hl is None else {"high": hl[0], "low": hl[1], "n": 50,
                                                   "as_of": now - timedelta(seconds=self.so_far_age), "answer_at": now}
        return r


def early_plan(rig, env=EARLY_ENV):
    """The rig's plan again, with `env` and the EarlyTape."""
    tape = EarlyTape(rig.clock)
    plan = X.AutoPlan(rig.desk, rig.trader, PB_RAW, tape, lambda r, now: T.usable(r, TAPE_RULES, now=now), rig.view,
                      lambda: list(rig.broker.orders.values()), lambda: rig.knobs["fresh"],
                      lambda: rig.knobs["cooldown"], env=env, now=rig.clock.now, out_dir=rig.tmp / "auto")
    plan._mono = rig.clock.mono
    plan._fan_out = X.burst.in_order
    rig.broker.locks = [plan._lock, rig.desk._lock, plan.arming._lock]
    rig.plan, rig.tape = plan, tape
    return rig


@pytest.fixture
def early(rig):
    return early_plan(rig)


def send_times(rig):
    return {s: t for s, t in rig.broker.at}


def decisions(rig, sym, kind=None):
    return [x for x in lines(rig, "decision") if x["ticker"] == sym and (kind is None or x["kind"] == kind)]


# ---------------------------------------------------------------- the switch

def test_switch_off_the_plan_waits_for_the_0930_bar_as_before(rig):
    early_plan(rig, env=ENV)
    assert not rig.plan.armed_rules.early_rest_on and "early_rest_et" not in rig.plan.armed_rules.bounds()
    arm(rig)
    run(rig, et(9, 31, 0), start=et(9, 30, 58))
    assert rig.broker.placed == []
    run(rig, et(9, 31, 3))
    assert placed(rig) == NEAREST_FIRST
    assert all(t >= et(9, 31, 0.3) for t in send_times(rig).values())


def test_switch_on_the_arm_click_confirms_the_early_rest_time_and_the_dialog_says_it(early):
    r = early.plan.armed_rules
    assert r.early_rest_on and r.act_start().isoformat() == "09:30:59"
    assert r.bounds()["early_rest_et"] == "09:30:59"
    will = early.plan.terms()["will"]
    assert any(w.startswith("Early rest, from 09:30:59 ET") and "does not move it" in w for w in will)
    # An Arm click that confirms the bounds without the early rest is refused: they differ.
    early.clock.t = et(9, 30, 0)
    shown = {k: v for k, v in r.bounds().items() if k != "early_rest_et"}
    assert not early.plan.click_arm({"playbook": early.plan.playbook_name, "bounds": shown})["ok"]


def test_the_switch_needs_the_armed_plans_switches():
    assert not __import__("companion.plan_auto", fromlist=["switch_on"]).switch_on(
        EARLY_FLAG, {k: v for k, v in EARLY_ENV.items() if k != "EDGE_TRADER_PLAN_AUTO"})


# ---------------------------------------------------------------- the rest at 09:30:59

def test_all_four_rest_at_093059_on_the_range_so_far_each_exactly_the_break_entry(early):
    arm(early)
    run(early, et(9, 30, 59), start=et(9, 30, 55))
    assert early.broker.placed == []                         # nothing before 09:30:59
    run(early, et(9, 31, 0))
    assert placed(early) == NEAREST_FIRST
    assert [without_id(r) for r in early.sent] == [want_req(s) for s in NEAREST_FIRST]
    assert all(et(9, 30, 59) <= t < et(9, 31, 0) for t in send_times(early).values())
    d = decisions(early, "AAAA", "would_place")[0]
    assert d["early"] is True and d["range"] == {"high": 42.48, "low": 41.92}
    assert "early rest on the first minute so far" in d["why"]
    # Each row's record keeps the range it was built on.
    recs = early.desk.records()
    assert recs["AAAA"]["range"] == {"high": "42.48", "low": "41.92"}
    # From 09:31:00 the final bar is the same: nothing more is sent or cancelled.
    run(early, et(9, 31, 10))
    assert len(early.broker.placed) == 4 and not [c for c in early.broker.calls if c[0] == "cancel"]


def test_the_first_reading_comes_at_093059(early):
    arm(early)
    early.clock.t = et(9, 30, 58.95)
    assert early.plan.interval() == pytest.approx(0.05)
    early.clock.t = et(9, 30, 59.95)
    assert early.plan.interval() == pytest.approx(0.05)       # and one at 09:31:00 itself


def test_must_not_rest_on_an_old_range_so_far_and_sends_on_the_bar(early):
    arm(early)
    early.tape.so_far_age = 1.6                               # the limit is 1.5 s (playbook)
    run(early, et(9, 31, 0), start=et(9, 30, 59))
    assert early.broker.placed == []
    assert any(x["code"] == engine.EARLY_OLD for x in lines(early, "decision") if x["ticker"] == "AAAA")
    run(early, et(9, 31, 3))
    assert placed(early) == NEAREST_FIRST
    assert all(t >= et(9, 31, 0.3) for t in send_times(early).values())


def test_a_pick_with_no_range_so_far_waits_for_the_bar_while_the_others_rest(early):
    arm(early)
    early.tape.so_far["CCCC"] = None
    run(early, et(9, 31, 0), start=et(9, 30, 59))
    assert placed(early) == ["DDDD", "AAAA", "BBBB"]
    run(early, et(9, 31, 3))
    assert placed(early) == ["DDDD", "AAAA", "BBBB", "CCCC"] and send_times(early)["CCCC"] >= et(9, 31, 0.3)


def test_must_not_rest_when_the_price_is_through_the_range_so_far(early):
    # AAAA's last 42.49 is at the long trigger of the range so far (42.48 + 0.01): that range is behind.
    arm(early)
    early.tape.prices["AAAA"] = 42.49
    run(early, et(9, 31, 0), start=et(9, 30, 59))
    assert "AAAA" not in placed(early) and len(early.broker.placed) == 3
    assert any(x["code"] == engine.EARLY_THROUGH for x in lines(early, "decision") if x["ticker"] == "AAAA")
    # The pick is not left: the 09:30 bar decides it. The final high is 42.60, so the price is inside.
    early.tape.final["AAAA"] = (42.60, 41.92)
    early.view.bars["AAAA"] = (42.60, 41.92, 42.49)           # the plan row agrees (the row check)
    run(early, et(9, 31, 3))
    assert placed(early)[-1] == "AAAA" and early.sent[-1]["trigger"] == "42.61"


def test_must_not_rest_on_a_tape_that_is_not_usable(early):
    arm(early)
    early.tape.snap_lag = 2.0
    run(early, et(9, 31, 0), start=et(9, 30, 59))
    assert early.broker.placed == []


def test_calm_day_rests_only_the_shorts_early(early):
    early.view.rv = 9.0                                        # calm: no longs (Ash, 2026-11-19)
    arm(early)
    run(early, et(9, 31, 0), start=et(9, 30, 59))
    assert placed(early) == ["DDDD", "BBBB"]


def test_a_09_30_bar_that_moved_the_range_leaves_the_rested_entry_as_it_is(early):
    # The far side moved in the last second (2% of 2026 picks): with Step 7 off the entry stays on the
    # range so far (stop 41.92 and its shares), and the plan says so once.
    arm(early)
    run(early, et(9, 31, 0), start=et(9, 30, 59))
    early.tape.final["AAAA"] = (42.48, 41.80)
    run(early, et(9, 31, 10))
    assert len(early.broker.placed) == 4 and not [c for c in early.broker.calls if c[0] == "cancel"]
    assert any(x["kind"] == "would_relevel" for x in decisions(early, "AAAA"))
    said = [x for x in lines(early) if x.get("ticker") == "AAAA" and X.NOT_ON["would_relevel"] in str(x)]
    assert len(said) == 1


def test_a_busy_send_at_093059_tries_again_and_after_0931_waits_for_the_bar(early):
    arm(early)
    early.tape.so_far_age = 0.4
    early.tape.final_at = et(9, 31, 5)                         # the bar comes late today
    early.tape.so_far = {s: (None if s != "DDDD" else v) for s, v in early.tape.so_far.items()}
    run(early, et(9, 31, 0), start=et(9, 30, 59))
    assert placed(early) == ["DDDD"]
    # From 09:31:00 nothing is early: the other picks wait for their bar, then go.
    run(early, et(9, 31, 4.9))
    assert placed(early) == ["DDDD"]
    run(early, et(9, 31, 7))
    assert placed(early) == NEAREST_FIRST


class SoFarView(View):
    """Step 2's view while the minute forms: Edge Scanner's rows carry the range so far with
    `first_minute_as_of` (Edge Scanner PR #54), so each row is SO_FAR with its fitted shares."""

    def __call__(self):
        now = self.clock.now()
        rows = [{**es_pick(PICKS[s][0], s, *self.bars[s]), "first_minute_as_of": "09:30:58"} for s in PICKS]
        clock = {"spy_rv": {"rv20": self.rv, "through": "2026-11-12", "calm": self.rv <= 10.5, "calm_max": 10.5}}
        v = P.build_view(answer(rows), now - timedelta(seconds=0.5), "", clock, now - timedelta(seconds=10), "",
                         P.parse_risk(self.risk), now, P.load_playbook())
        for r in v.get("rows") or []:
            for side, n in (self.shares.get(r.get("ticker")) or {}).items():
                if isinstance(r.get(side), dict):
                    r[side] = {**r[side], "shares": n}
        return v


def test_full_rests_each_cards_shares_from_the_so_far_rows_never_above_the_risks(rig):
    """At Full the early send takes the smaller of the card's shares (the SO_FAR row, fitted on the
    range so far) and the risk's shares on the tape's range so far: the same numbers as the final-bar
    test of tests/test_plan_auto.py (test_full_arm_sends_each_cards_shares...), since the ranges are
    the same. A card with no shares sends 1 share."""
    early_plan(rig)
    sofar = SoFarView(rig.clock)
    sofar.shares = CARDS
    rig.plan._row_view = rig.plan._view = sofar
    rig.desk._view = sofar
    rig.desk.stage, rig.desk.full_ok = plan_size.SWITCH["full"], True
    assert {r["bar"]["state"] for r in sofar()["rows"]} == {P.SO_FAR}
    arm(rig)
    run(rig, et(9, 31, 0), start=et(9, 30, 59))
    got = {o["orderLegCollection"][0]["instrument"]["symbol"]: qty(o) for o in rig.broker.placed}
    assert got == {"DDDD": 243, "AAAA": 120, "BBBB": 50, "CCCC": 1}


# ---------------------------------------------------------------- the engine alone

RULES = engine.rules_from(PB_RAW)


def reading(at, pick, early_age=None, **kw):
    r = {"received": at, "risk": Decimal(100), "calm": False, "picks": [pick]}
    if early_age is not None:
        r["early_rest_max_age_s"] = early_age
    r.update(kw)
    return r


def early_pick(at, high=42.48, low=41.92, last=42.37, age=0.4, **kw):
    p = {"symbol": "AAAA", "rank": 1, "last": last, "last_at": at, "fresh_at": at, "high": high, "low": low,
         "final": False, "early": True, "early_as_of": at - timedelta(seconds=age)}
    p.update(kw)
    return p


def test_engine_without_the_early_rest_asked_a_range_so_far_is_never_used():
    at = et(9, 30, 59.2)
    st, out = engine.decide(None, reading(at, early_pick(at)), RULES)
    assert [d["code"] for d in out] == [engine.WAITING_RANGE] and st["picks"]["AAAA"]["state"] == engine.WAIT


def test_engine_rests_on_a_fresh_range_so_far():
    at = et(9, 30, 59.2)
    st, out = engine.decide(None, reading(at, early_pick(at), early_age=1.5), RULES)
    assert out[0]["kind"] == "would_place" and out[0]["early"] is True
    assert (out[0]["trigger"], out[0]["stop"], out[0]["limit"]) == (42.49, 41.92, 42.55)


def test_engine_never_rests_early_from_0931():
    at = et(9, 31, 0)
    st, out = engine.decide(None, reading(at, early_pick(at), early_age=1.5), RULES)
    assert [d["code"] for d in out] == [engine.WAITING_RANGE]


def test_engine_a_zero_width_range_so_far_waits_and_the_bar_still_decides():
    at = et(9, 30, 59.2)
    st, out = engine.decide(None, reading(at, early_pick(at, high=42.0, low=42.0, last=42.0), early_age=1.5), RULES)
    assert out[0]["code"] == engine.ZERO_WIDTH and st["picks"]["AAAA"]["state"] == engine.WAIT
    at2 = et(9, 31, 0.4)
    final = {"symbol": "AAAA", "rank": 1, "last": 42.37, "last_at": at2, "fresh_at": at2, "high": 42.48,
             "low": 41.92, "final": True}
    st, out = engine.decide(st, reading(at2, final), RULES)
    assert out[0]["kind"] == "would_place" and "early" not in out[0]


def test_engine_calm_long_through_the_range_so_far_waits_and_does_not_end_the_day():
    at = et(9, 30, 59.2)
    st, out = engine.decide(None, reading(at, early_pick(at, last=42.49), early_age=1.5, calm=True), RULES)
    assert out[0]["code"] == engine.EARLY_THROUGH and st["picks"]["AAAA"]["state"] == engine.WAIT


def test_engine_an_unknown_range_time_is_old():
    at = et(9, 30, 59.2)
    st, out = engine.decide(None, reading(at, early_pick(at, early_as_of=None), early_age=1.5), RULES)
    assert out[0]["code"] == engine.EARLY_OLD and "no known time" in out[0]["why"]


# ---------------------------------------------------------------- the tape and the playbook

def body(so_far):
    return {"v": T.VERSION, "seq": 1, "now": "2026-11-13T14:30:59.000000Z", "day": "2026-11-13",
            "tickers": ["AAAA", "BBBB", "SPY"], "reference": "SPY", "state": {"code": "recording", "why": ""},
            "snapshot": None, "bars": {}, "so_far": so_far}


def test_the_tape_reads_each_picks_range_so_far_and_never_makes_it_the_range():
    at = datetime(2026, 11, 13, 14, 30, 59, tzinfo=timezone.utc)
    r = T.reading_from(body({"t0": "2026-11-13T14:30:58.500000Z", "t1": "2026-11-13T14:30:58.600000Z",
                             "symbols": {"AAAA": {"o": 42.0, "h": 42.48, "l": 41.92, "c": 42.3, "n": 80},
                                         "BBBB": {"o": 20.0, "h": 19.0, "l": 20.0, "c": 20.0, "n": 1}}}), at)
    a, b = r["picks"]
    assert a["so_far"] == {"high": 42.48, "low": 41.92, "n": 80, "as_of": at - timedelta(seconds=0.5),
                           "answer_at": at - timedelta(seconds=0.4)}
    assert (a["high"], a["low"], a["final"]) == (None, None, False)
    assert b["so_far"] is None                                   # high below low: not a range
    for bad in (None, {}, {"t0": None, "symbols": {"AAAA": {"h": 1, "l": 1}}}, {"t0": "x", "symbols": []}):
        assert all(p["so_far"] is None for p in T.reading_from(body(bad), at)["picks"])


def test_the_playbook_early_rest_time_must_sit_between_the_arm_and_act_times():
    raw = {**PB_RAW, "armed": {**PB_RAW["armed"], "early_rest_et": {"value": "09:31:00"}}}
    with pytest.raises(ValueError, match="early_rest_et"):
        A.armed_rules_from(raw)
    raw["armed"]["early_rest_et"] = {"value": "09:30:30"}       # before arm_until 09:30:45
    with pytest.raises(ValueError, match="early_rest_et"):
        A.armed_rules_from(raw)
    raw["armed"] = {k: v for k, v in PB_RAW["armed"].items() if k != "early_rest_et"}
    assert A.armed_rules_from(raw).early_rest_et is None
    assert A.armed_rules_from(PB_RAW).early_rest_et.isoformat() == "09:30:59"
