"""The armed plan with a swapped pick (Ash's go, 2026-12-17 13:14:57 UTC, project thread: "actually B,
armed plan should take that pick"), on the rig of tests/test_plan_auto.py.

The day is 2026-11-13. OV's picks are AAAA 1, BBBB 2, CCCC 3, DDDD 4 and Ash swapped BBBB for EEEE (OV's
rank 5). Edge Scanner's open tape still records BBBB as a top pick and carries EEEE as an extra name.
EEEE's 09:30 bar: high 55.60, low 55.20, last 55.50. Long trigger 55.61, stop 55.20, 0.41 a share;
cap min(0.15 x 0.41 = 0.0615, 0.15% x 55.61 = 0.0834) = 0.06, limit 55.67; target 55.61 x 1.05 = 58.3905
-> 58.39. Distance to the trigger 0.11 / 0.41 = 0.268 R, so EEEE goes after DDDD (0.146), AAAA (0.211)
and CCCC (0.231).
"""
import json

import pytest

import test_plan_auto as PA
from test_plan_auto import arm, et, lines, placed, rig, run, without_id  # noqa: F401  (rig is a fixture)

SWAPPED = {"AAAA": PA.PICKS["AAAA"], "EEEE": (2, 55.60, 55.20, 55.50),
           "CCCC": PA.PICKS["CCCC"], "DDDD": PA.PICKS["DDDD"]}
EEEE_WANT = ("LONG", "55.61", "55.67", "55.20")
ORDER = ["DDDD", "AAAA", "CCCC", "EEEE"]


@pytest.fixture
def swapped(monkeypatch, request):
    """The plan view carries EEEE in BBBB's slot; the tape has BBBB (a top pick) and EEEE (an extra)."""
    monkeypatch.setattr(PA, "PICKS", SWAPPED)
    monkeypatch.setitem(PA.WANT, "EEEE", EEEE_WANT)
    monkeypatch.setitem(PA.WANT_TARGET, "EEEE", "58.39")
    r = request.getfixturevalue("rig")
    r.desk._replaced = lambda: {"BBBB"}
    read = r.tape.read

    def with_both():
        out = read()
        # EEEE already carries its slot's rank 2 (tape.reading_from: a swapped-in extra takes its slot's rank).
        if out["picks"]:
            top = next(p for p in out["picks"] if p["symbol"] == "AAAA")
            out["picks"].append({**top, "symbol": "BBBB", "rank": 2, "high": 20.50, "low": 20.00,
                                 "last": 20.10, "bid": 20.09, "ask": 20.11})
        return out
    r.tape.read = with_both
    return r


def test_the_armed_plan_sends_the_swapped_in_name_and_never_the_swapped_out_one(swapped):
    rig = swapped
    arm(rig)
    run(rig, et(9, 31, 3), start=et(9, 31, 0.1))
    assert placed(rig) == ORDER
    assert "BBBB" not in placed(rig)
    assert [without_id(r) for r in rig.sent] == [PA.want_req(s) for s in ORDER]
    # The record says why BBBB was left, so the morning review can read it.
    left = [x for x in lines(rig, "leave") if x["ticker"] == "BBBB"]
    assert len(left) == 1 and "swapped out of today's plan by your override" in json.dumps(left[0])
    e = {r["ticker"]: r["entry"] for r in rig.desk.state()["rows"]}
    assert e["EEEE"]["origin"] == "auto"
