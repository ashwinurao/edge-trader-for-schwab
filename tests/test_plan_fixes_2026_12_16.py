"""The fixes after the armed open of 2026-12-16 (Ash's card pick "All three fixes", Edge Trader
project thread, 2026-12-16 21:54:50 UTC):

1. A name Schwab takes no online opening order for (CBRS that morning: "Opening transactions for
   this security must be placed with a broker") is blocked for the day, from a preview's reject or
   a rejected order's words (companion/schwab_blocks.py): Place, Flip, Chase and the armed plan
   send nothing for it.
2. Flip sends the new side as a LIMIT at its limit when the price is already through its level
   (ORCL that morning: the Flip cancelled the short and placed nothing); past the limit it says
   Chase.
3. Chase always goes as a LIMIT (tests/test_opening_plan_a1.py, the back-inside case).
Plus Schwab's stream answers are written down (companion/quote_stream.py).

Against the fake broker of tests/test_trading.py through tests/test_plan_entries.py's rig: AAAA's
long trigger 42.49, stop 41.92; short trigger 41.91, limit 41.85, stop 42.48. Nothing here talks to
Schwab.
"""
import json
import logging
import time as _time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from companion import netlog, plan_entries, preview_rates, schwab_blocks
from companion import quote_stream as qs_mod
from test_plan_entries import LONG, NOW, SHORT, rig, row  # noqa: F401  (rig is a fixture)
from test_quote_stream import HEARTBEAT, LOGIN_OK, make

BROKER_TEXT = ("Opening transactions for this security must be placed with a broker. "
               "Contact us at 1-800-435-{n}")
PRICE_TEXT = "The stop price must be above the current ask for buy stop orders and below the bid for sell stop orders."


def preview_line(sym, side, rejects, status="REJECTED"):
    return {"symbol": sym, "side": side, "http": 200, "ok": True, "status": status, "rejects": rejects}


def with_previews(rig, *lines):
    rates = preview_rates.PreviewRates()
    for ln in lines:
        assert rates.add(ln, NOW)
    rig.desk._blocks = schwab_blocks.NameBlocks(rates.reject_texts)
    return rates


def set_quote(rig, monkeypatch, bid, ask):
    monkeypatch.setattr(rig.trader, "quote", lambda sym, max_age=1.0: {
        "bid": bid, "ask": ask, "realtime": True, "quote_time": _time.time() * 1000, "asset_type": "EQUITY"})


def children(o):
    out = []
    for ch in o.get("childOrderStrategies") or []:
        out.append(ch)
        out.extend(children(ch))
    return out


# ---------------------------------------------------------------- 1. the name block

def test_only_the_broker_text_blocks():
    assert schwab_blocks.blocking(BROKER_TEXT)
    assert schwab_blocks.blocking("  OPENING transactions for this security   must be placed with a broker.")
    # Must not fire: a reject about the price, the account's own position or a review word.
    for text in (PRICE_TEXT, "Your account is not allowed to create boxed positions.", "AWAITING_MANUAL_REVIEW",
                 "", None):
        assert not schwab_blocks.blocking(text)


def test_a_preview_reject_blocks_place_on_both_sides_and_sends_nothing(rig):
    with_previews(rig, preview_line("AAAA", "LONG", [BROKER_TEXT]))
    for side, exp in (("LONG", LONG), ("SHORT", SHORT)):
        r = rig.desk.place("AAAA", side, exp)
        assert not r["ok"] and r["error"].startswith("Schwab takes no online opening orders for AAAA today")
        assert "must be placed with a broker" in r["error"] and "Nothing was sent" in r["error"]
    assert rig.broker.placed == [] and rig.sent == []
    rw = row(rig)
    assert rw["place"]["long"].startswith("Schwab takes no online") and rw["place"]["short"].startswith("Schwab")


def test_a_price_reject_in_a_preview_does_not_block(rig):
    """Must not fire: ORCL's long preview of 2026-12-16 was rejected for the stop at the ask."""
    with_previews(rig, preview_line("AAAA", "LONG", [PRICE_TEXT]),
                  preview_line("AAAA", "SHORT", ["Your account is not allowed to create boxed positions."]))
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]
    assert len(rig.broker.placed) == 1


def test_a_block_on_one_name_leaves_the_others(rig):
    with_previews(rig, preview_line("CCCC", "LONG", [BROKER_TEXT]))
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]


def test_a_block_lasts_only_its_et_day():
    rates = preview_rates.PreviewRates()
    rates.add(preview_line("AAAA", "SHORT", [BROKER_TEXT]), NOW)
    b = schwab_blocks.NameBlocks(rates.reject_texts)
    b.note("BBBB", BROKER_TEXT, NOW)
    assert b.why("AAAA", NOW).startswith("Opening transactions") and b.why("BBBB", NOW)
    tomorrow = NOW + timedelta(days=1)
    assert b.why("AAAA", tomorrow) == "" and b.why("BBBB", tomorrow) == ""


def test_a_preview_store_that_fails_blocks_nothing():
    def broken(sym, when):
        raise RuntimeError("store")
    assert schwab_blocks.NameBlocks(broken).why("AAAA", NOW) == ""


def test_a_rejected_order_blocks_the_next_click(rig, caplog):
    """2026-12-16: the plan's CBRS order was rejected with the broker text and five Place clicks
    followed, each rejected the same way. Now the second click is refused before any send."""
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]
    (o,) = rig.broker.orders.values()
    o.update(status="REJECTED", statusDescription=BROKER_TEXT)
    with caplog.at_level(logging.WARNING, logger="companion.plan_entries"):
        r = rig.desk.place("AAAA", "LONG", LONG)
    assert not r["ok"] and r["error"].startswith("Schwab takes no online opening orders for AAAA")
    assert len(rig.broker.placed) == 1
    assert any("AAAA blocked for today" in m for m in caplog.messages)


def test_an_order_rejected_for_another_reason_does_not_block(rig):
    """Must not fire: a rejected order whose words are about the price leaves Place open."""
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]
    (o,) = rig.broker.orders.values()
    o.update(status="REJECTED", statusDescription=PRICE_TEXT)
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]
    assert len(rig.broker.placed) == 2


def test_the_armed_plan_leaves_a_blocked_name_for_the_day(rig):
    with_previews(rig, preview_line("AAAA", "SHORT", [BROKER_TEXT]))
    entry = rig.desk._entry_state({}, [])
    why, wait, side = rig.desk._auto_refusal("AAAA", "LONG", {}, entry, [], set(), True)
    assert why.startswith("Schwab takes no online opening orders for AAAA") and wait == "" and side == ""
    # Must not fire: another name goes on.
    assert not rig.desk._auto_refusal("CCCC", "LONG", {}, entry, [], set(), True)[0].startswith("Schwab takes")
    assert rig.desk._swap_send_refusal("AAAA", set()).startswith("Schwab takes no online")


def test_chase_refuses_a_blocked_name_before_any_quote(rig, monkeypatch):
    with_previews(rig, preview_line("AAAA", "LONG", [BROKER_TEXT]))
    called = []
    monkeypatch.setattr(rig.trader, "quote", lambda *a, **k: called.append(1) or {})
    r = rig.desk.chase("AAAA", "LONG", {"stop": "41.92", "shares": 1})
    assert not r["ok"] and r["error"].startswith("Schwab takes no online") and called == []


def test_the_routes_hand_the_desk_a_block_over_the_previews_reject_words(tmp_path):
    """opening_plan/routes.py builds the block from the preview store's reject words; plan_entries.py
    reads only that (the rates stay display only, brief 31)."""
    from fastapi import FastAPI
    from companion.opening_plan import routes as R
    from companion.store import Store
    rates = preview_rates.PreviewRates()
    rates.add(preview_line("AAAA", "LONG", [BROKER_TEXT]), NOW)
    app = FastAPI()
    R.register(app, Store(tmp_path / "r.db"), lambda request: None, demo=True, get=lambda u, t: None, rates=rates)
    blocks = app.state.schwab_blocks
    assert isinstance(blocks, schwab_blocks.NameBlocks)
    assert blocks.why("AAAA", NOW).startswith("Opening transactions") and blocks.why("CCCC", NOW) == ""


# ---------------------------------------------------------------- 2. Flip when already through

def test_flip_with_the_new_side_through_its_level_sends_a_limit_at_its_limit(rig, monkeypatch):
    """Long rests at 42.49. The price falls: bid 41.88, ask 41.90, through the short's level 41.91
    but not past its limit 41.85. The short goes as a SELL_SHORT LIMIT at 41.85 with its stop 42.48
    attached (was: refused as already through, with the long cancelled and nothing placed)."""
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]
    oid = row(rig)["entry"]["order_id"]
    set_quote(rig, monkeypatch, 41.88, 41.90)
    r = rig.desk.flip("AAAA", SHORT)
    assert r["ok"], r
    assert rig.broker.orders[oid]["status"] == "CANCELED"
    new = rig.broker.orders[r["order_id"]]
    assert new["orderType"] == "LIMIT" and "stopPrice" not in new
    assert Decimal(str(new["price"])) == Decimal("41.85")
    assert new["orderLegCollection"][0]["instruction"] == "SELL_SHORT"
    assert any(c.get("orderType") == "STOP" and Decimal(str(c.get("stopPrice"))) == Decimal("42.48")
               for c in children(new))
    rw = row(rig)
    assert rw["entry"]["side"] == "SHORT" and rw["flips"] == 1


def test_flip_inside_the_range_still_rests_a_stop_limit(rig):
    """Must not fire: the rig's quote 42.30/42.32 is between the short's level and its stop."""
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]
    r = rig.desk.flip("AAAA", SHORT)
    assert r["ok"], r
    new = rig.broker.orders[r["order_id"]]
    assert new["orderType"] == "STOP_LIMIT" and Decimal(str(new["stopPrice"])) == Decimal("41.91")


def test_flip_past_the_limit_says_chase_and_logs_it(rig, monkeypatch, caplog):
    """Bid 41.80 is past the short's limit 41.85: the long is cancelled, nothing new is placed, and
    the words say so and point to Chase (2026-12-16: ORCL's Flip said nothing useful and was not logged)."""
    assert rig.desk.place("AAAA", "LONG", LONG)["ok"]
    oid = row(rig)["entry"]["order_id"]
    set_quote(rig, monkeypatch, 41.80, 41.82)
    with caplog.at_level(logging.WARNING, logger="companion.plan_entries"):
        r = rig.desk.flip("AAAA", SHORT)
    assert not r["ok"]
    assert r["error"].startswith("Cancelled the long entry. The short was not sent: ")
    assert "past this entry's limit" in r["error"] and r["error"].endswith("use Chase short to enter at the price.")
    assert rig.broker.orders[oid]["status"] == "CANCELED" and len(rig.broker.placed) == 1
    rw = row(rig)
    assert rw["entry"]["state"] == plan_entries.NONE and "use Chase short" in rw["entry"]["text"]
    assert any("OPENING PLAN flip AAAA: cancelled the long entry, the short was not sent" in m
               for m in caplog.messages)


# ---------------------------------------------------------------- the stream's own words

def test_the_stream_writes_schwabs_login_answer_and_notices(monkeypatch, caplog):
    lines = []
    monkeypatch.setattr(netlog, "emit", lambda kind, **f: lines.append({"kind": kind, **f})
                        if f.get("event") in ("response", "notify") else None)
    q, _, _ = make()
    q.want(["AAPL"])
    with caplog.at_level(logging.INFO, logger="companion.quote_stream"):
        q.receive(LOGIN_OK)
        q.receive(HEARTBEAT)                                  # must not be written: a heartbeat
        q.receive(json.dumps({"notify": [{"service": "ADMIN", "content": {"code": 30, "msg": "Stop streaming"}}]}))
    assert lines == [
        {"kind": "stream", "vendor": "schwab", "event": "response", "service": "ADMIN", "command": "LOGIN",
         "code": 0, "msg": "ok"},
        {"kind": "stream", "vendor": "schwab", "event": "notify", "service": "ADMIN", "command": "",
         "code": 30, "msg": "Stop streaming"}]
    warned = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 1 and "code 30" in warned[0].getMessage()
    assert q.live()                                           # the words change nothing


def test_a_subscription_answer_with_code_zero_is_not_written(monkeypatch):
    lines = []
    monkeypatch.setattr(netlog, "emit", lambda kind, **f: lines.append(f)
                        if f.get("event") in ("response", "notify") else None)
    q, _, _ = make()
    q.want(["AAPL"])
    q.receive(json.dumps({"response": [{"service": "LEVELONE_EQUITIES", "command": "SUBS", "content": {"code": 0}}]}))
    assert lines == []
