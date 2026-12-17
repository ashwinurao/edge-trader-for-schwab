"""Place, Cancel and Flip on the Opening plan's rows (Step 4 of the OV entries build, brief 06).

Ash's go: "since things are moving quickly, can we build 3, 4 and 5 before 9:15ET.. let's try
that" (project thread "Review OV picks desk architecture", 2026-11-13 13:33 UTC).

Off unless both EDGE_TRADER_PLAN_BUTTONS=1 (this file's own switch) and EDGE_TRADER_BREAK_ENTRY=1
(Step 3's switch, companion/break_entry.py) are set and the Opening plan is on (EDGE_SCANNER_URL,
companion/opening_plan). The break switch alone puts the Break entry on the ticket only: it is on
on the live server since 2026-11-13 14:02 UTC, so the buttons need their own switch (architect,
2026-11-13 14:46 UTC). The display package stays free of order
code (tests/test_opening_plan.py checks its imports); this file is where its rows meet the orders.

Every send is the user's click (CONTRIBUTING rule 1):
- Place sends Step 3's break entry for one row and one side. The server builds it from its own
  latest plan row, never from prices the page sends. The page sends the numbers it showed, and
  any difference refuses, so the click sends what the user saw or nothing.
- Cancel cancels the row's resting entry through Trader.cancel_entry, unchanged.
- Flip cancels the resting entry through Trader.cancel_entry, which reads the order back until
  Schwab says CANCELED with nothing filled, and only then places the other side. Anything else
  (cancel not confirmed, any fill) places nothing and turns the row red. Never two entries
  resting for one name. At most max_flips_per_row flips per row per day (playbook.json).

Brief 25 (companion/plan_side.py): Place and Flip go beside the user's own trades on the same side
of the name and refuse on the other side, or when the side is not clear or a read is old.

Brief 29 part B (companion/plan_price.py): each row side carries a price line in
/api/opening-plan/entries ("price"), from the newest quote Edge Trader already holds (the poller's
quotes, the last ticket or click quote, the open tape's last reading; never a new call). It says
before the click when the price is through the level or past the side's stop, or that the price is
old or missing. Display only: it turns no button off and lets no click through.

Step 6 (brief 16 item 5) adds the armed plan's twins, place_auto and cancel_auto, called by
companion/plan_auto (off unless EDGE_TRADER_PLAN_AUTO=1, and only after Ash's Arm click): the same
claim, Trader.submit / Trader.cancel_entry, records and refusals as the clicks, with the numbers
from the open tape's final range. Their records carry origin "auto"; the page says "sent by the
armed plan" on the row. A Place, Flip or Cancel click takes the row for the day (_put_click, the
architect's ruling of 2026-11-13 16:17 UTC): origin "click", the automatic keys (AUTO_KEYS) cleared,
and each automatic twin checks the origin under the lock just before its own request.

When unsure, refuse (CONTRIBUTING rule 4): ARM off, market closed, the first minute not final,
old data, the calm flag unknown, the name blocked by an unclear order, an entry already working,
unclear or filled on the row, or a hold (PlanDesk.add_hold: Flat all's batch, Step 9). Nothing is retried. No lock of this file is held across a
Schwab call: a click claims its row (SENDING, FLIPPING) under the lock, lets go, and then
Trader.submit / Trader.cancel_entry run under their own one-at-a-time lock, as today.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import break_entry, chase_entry, plan_price, plan_side, plan_size, schwab_blocks, send_gate, trading
from .orders import LIVE
from .pnl import ET

log = logging.getLogger("companion.plan_entries")
_log = log                  # flip_auto takes a `log` argument (the armed plan's JSON log)

FLAG = break_entry.FLAG
BUTTONS_FLAG = "EDGE_TRADER_PLAN_BUTTONS"
PLAYBOOK_FILE = Path(__file__).resolve().parent / "opening_plan" / "playbook.json"
RECORDS_KEY = "opening_plan_entries:{day}"     # Edge Trader's settings table: one JSON per ET day

# A row's entry, as this file records it (the order's own state comes from the poller's list).
NONE = "NONE"            # nothing sent today, or the last entry ended unfilled
SENDING = "SENDING"      # Place clicked, Trader.submit running
FLIPPING = "FLIPPING"    # Flip clicked, the cancel running
SENT = "SENT"            # Schwab accepted it with an order id
UNKNOWN = "UNKNOWN"      # no clear answer: the name stays blocked until Resolve (Trader.submit)
RED = "RED"              # a flip stopped: nothing more from this row today
BUSY = (SENDING, FLIPPING)

DONE_UNFILLED = {"CANCELED", "REJECTED", "EXPIRED"}
# break_entry.make_plan's words for a price past an entry's limit (limit_guards): a Flip refused so
# points to Chase (2026-12-16 review, Ash's card pick "All three fixes").
PAST_LIMIT = "Price is past this entry's limit"
# Schwab's word for an order it took but has not yet acknowledged. The 2026-11-24 open: the order
# list read 0.1 s after the armed AAOI send showed it, and WORKING 1.4 s later; the plan read it as
# unclear and disarmed (Ash's card pick "All four fixes", project thread, 2026-11-25 16:17:08 UTC).
# Not a resting state (orders.LIVE): it protects nothing yet. For ACK_WAIT_S after the plan's own
# send it reads as "sent, not listed yet"; after that it is unclear again.
ACKNOWLEDGING = {"PENDING_ACKNOWLEDGEMENT"}
ACK_WAIT_S = 10.0
# Architect's review of PR #19 (2026-11-13): a row reads "nothing resting", "ended unfilled" and "no
# other working order on this name" from the poller's order list, so it never sends on an old one.
ORDERS_OLD = "Schwab's order list is old. Nothing is sent until it is fresh."
# The armed send's two waits (_auto_refusal): no pick may go on this reading, or only this name waits.
WAIT_ALL, WAIT_NAME = "all", "name"
# The armed plan's cancel twin waits on an old list too (architect's live-test notes N1, 2026-11-13).
ORDERS_OLD_AUTO_CANCEL = "Schwab's order list is old. The armed plan cancels nothing until it is fresh."
ORDERS_OLD_CANCEL = ("Schwab's order list is old, so this row can't tell if its entry still rests. "
                     "Use the dashboard or thinkorswim.")
OTHER = {"LONG": "SHORT", "SHORT": "LONG"}
# The armed plan's chase (Step 8, brief 18 "one chase per pick per day"): one per row per day. How
# often a chase refused after the quote may try again is playbook.json armed.chase_quote_tries.
CHASES_PER_ROW = 1
SUBMIT_BUSY = "Another submission is in progress"      # Trader.submit's refusal on its own lock: nothing was sent
# Architect's ruling of 2026-11-13 16:17 UTC (brief 14), "a click takes the row for the day": a
# Place, Flip or Cancel click on a row makes it the click's (origin "click") and clears every key
# an automatic step wrote. A step that adds a key adds it here. The click's own counters (flips) stay,
# and so does the chase's per-day counter (chases): a click never frees a row for another chase.
AUTO_KEYS = ("kind", "sent", "sent_at", "wait_from", "wait_until", "range",
             "relevels", "auto_note", "auto_note_for",    # Step 7: the re-level count and the row's flip line
             "auto_order_ids")                            # brief 30: every order id the armed plan placed today
CLICK_TAKES_ROW = "Yours since your click. The armed plan leaves this row for today."
# Trader's one order lock is held by a click, a ticket send or Flat all: nothing reached Schwab.
# The armed plan checks it before claiming a row (architect's review 1 of fork PR #27, 2026-11-13
# 16:45 UTC), so a busy lock writes no record, and the plan tries again one tick later.
# Calm SPY day (playbook size.calm_rule "no_longs"): Ash's rule of 2026-11-17, applied on his go of
# 2026-11-19 22:33:09 UTC ("It should use the shorts only plan on calm days").
CALM_NO_LONG = "Calm SPY day: no longs today, shorts only. No send."
TRADER_BUSY = "Another order action is running in Edge Trader (a click or Flat all). Nothing was sent; " \
              "the armed plan tries again on its next reading."


def enabled(env: Mapping[str, str] = os.environ) -> bool:
    """Both switches: the buttons' own and the break entry's. Either one alone: no buttons."""
    return env.get(BUTTONS_FLAG) == "1" and env.get(FLAG) == "1"


def max_flips(path: Path = PLAYBOOK_FILE) -> int:
    """The playbook's flips per row per day. Raises ValueError when missing or not 1 or more."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        n = int(raw["buttons"]["max_flips_per_row"])
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError(f"playbook {path}: buttons.max_flips_per_row: {type(e).__name__}: {e}") from e
    if n < 0:
        raise ValueError("playbook: buttons.max_flips_per_row must be 0 or more")
    return n


def _dec(v: Any) -> Optional[Decimal]:
    if v is None or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _num(v: Any) -> Optional[float]:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


class PlanDesk:
    """The buttons' server side. `view` returns the Opening plan's current view (the same dict as
    GET /api/opening-plan); `orders` returns the poller's latest top-level orders."""

    def __init__(self, trader, view: Callable[[], dict], orders: Callable[[], list[dict]],
                 flips: int, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 armed: Optional[Callable[[], bool]] = None,
                 market_open: Optional[Callable[[], bool]] = None, demo: bool = False,
                 orders_fresh: Optional[Callable[[], bool]] = None, stage: Any = plan_size.DEFAULT,
                 hold: Optional[Callable[[], str]] = None,
                 positions: Optional[Callable[[], Mapping]] = None,
                 positions_fresh: Optional[Callable[[], bool]] = None,
                 prices: Optional[Callable[[list], Mapping]] = None,
                 blocks: Optional[schwab_blocks.NameBlocks] = None,
                 replaced: Optional[Callable[[], set]] = None) -> None:
        """`blocks` holds the names Schwab takes no online opening order for today
        (companion/schwab_blocks.py); register() hands it the one opening_plan/routes.py built over the
        previews' reject words (never their rates: those stay display only, brief 31). `orders_fresh` says whether the poller's order list is fresh (Poller._fresh("orders_today")).
        `stage` is the playbook's size stage (companion/plan_size.py, Step 9); the default is 1 share.
        `hold` returns why no new entry may go now, or "" (see add_hold). `positions` returns the
        poller's net shares per name and `positions_fresh` whether that read is fresh
        (Poller._fresh("account")): the side rule of brief 25 (companion/plan_side.py) reads them.
        `prices` gives the newest quote Edge Trader already holds per name (plan_price.Prices), for
        the rows' price line (brief 29 part B). Display only: no click reads it.
        `replaced` returns the names the user swapped out of the plan today (opening_plan/overrides.py,
        Ash 2026-12-17): the armed plan sends none of them. None: no overrides."""
        self.trader, self._view, self._orders, self.flips, self._now = trader, view, orders, flips, now
        self.stage = plan_size.parse_stage(stage)
        self.full_ok = False            # register(): the size switch may say Full only with the cover watch on
        self._orders_fresh_fn = orders_fresh or (lambda: True)
        self._positions_fn = positions or (lambda: {})
        self._positions_fresh_fn = positions_fresh or (lambda: True)
        self._prices_fn = prices or (lambda tickers: {})
        self._armed = armed or (lambda: bool(trader.armed))
        self._market_open = market_open or (lambda: trading.market_open())
        self.demo = demo
        self._lock = threading.Lock()
        self._mem: Optional[dict] = {} if demo else None   # demo: records in memory, never the db
        self._chase_tries: dict[str, int] = {}          # Step 8: refused chase tries a row a day, in memory
        self._chase_tried_at: dict[str, datetime] = {}  # Step 8: when the last of them was refused (review 1 of #25)
        # Step 8, the live test's notes of 2026-11-13 (N1, N2, N4), in memory like the tries: a chase
        # a flip handed over that waits for a later reading, and the plan entries Schwab rejected.
        self._chase_waits: dict[str, dict] = {}
        self._rejects: dict[str, dict[str, bool]] = {}
        self._holds: list[Callable[[], str]] = [hold] if hold is not None else []
        self._blocks = blocks or schwab_blocks.NameBlocks()
        self._replaced = replaced

    # ---- holds: no new entry while something else runs --------------------------------------

    def add_hold(self, fn: Callable[[], str]) -> None:
        """Add a check that returns why no new entry may go now, or "". Place and Flip (and every
        send that goes through _send_refusal) refuse while any hold gives a reason; Cancel does not
        look at holds, since a cancel only removes risk. Flat all holds new entries for the length
        of its batch (companion/plan_flat.py; architect's review 1 of Step 9, 2026-11-13)."""
        self._holds.append(fn)

    def held(self) -> str:
        """The first hold's reason, or "". A hold that cannot be read holds (when unsure, refuse)."""
        for fn in list(self._holds):
            try:
                why = fn()
            except Exception as e:
                log.exception("opening plan: a hold could not be read")
                return f"Could not check whether new entries are held ({e}). Nothing was sent."[:300]
            if why:
                return str(why)
        return ""

    # ---- records (one JSON per ET day in the settings table) --------------------------------

    def _key(self) -> str:
        return RECORDS_KEY.format(day=self._now().astimezone(ET).date().isoformat())

    def _load(self) -> dict:
        if self._mem is not None:
            return self._mem.setdefault(self._key(), {})
        try:
            got = json.loads(self.trader.store.get_setting(self._key(), "{}") or "{}")
        except ValueError:
            got = None
        if not isinstance(got, dict):
            # Never guess past a record that no longer reads: every row refuses until it does.
            raise RuntimeError("the Opening plan's entry records do not read")
        return got

    def _save(self, recs: dict) -> None:
        if self._mem is not None:
            self._mem[self._key()] = recs
            return
        self.trader.store.set_setting(self._key(), json.dumps(recs, separators=(",", ":")))

    def _put(self, ticker: str, **kw) -> dict:
        recs = self._load()
        rec = {**(recs.get(ticker) or {}), **kw, "at": self._now().isoformat(timespec="seconds")}
        recs[ticker] = rec
        self._save(recs)
        return rec

    def _put_click(self, ticker: str, **kw) -> dict:
        """Under the lock: the row becomes the click's for the day (ruling of 2026-11-13 16:17 UTC).
        _put merges keys, so without this a click after the armed plan's entry kept origin "auto"
        and the plan acted on the click's order (found by the Step 8 engineer)."""
        recs = self._load()
        rec = {k: v for k, v in (recs.get(ticker) or {}).items() if k not in AUTO_KEYS}
        rec.update(kw, origin="click", at=self._now().isoformat(timespec="seconds"))
        recs[ticker] = rec
        self._save(recs)
        return rec

    # ---- what the row may do ----------------------------------------------------------------

    def _settle(self, recs: dict) -> None:
        """Under the lock: an UNKNOWN row follows its ticket (Trader.reconcile found the order, or
        the user pressed Resolve on the dashboard after checking thinkorswim)."""
        changed = False
        for ticker, rec in recs.items():
            if rec.get("state") != UNKNOWN or not rec.get("ticket_id"):
                continue
            t = self.trader.store.get_ticket(rec["ticket_id"])
            status = (t or {}).get("status")
            if t is None:
                # Trader.submit writes the intent BEFORE sending (trading.py, _place): no ticket
                # means no request ever left (a restart or an error before that point).
                rec.update(state=NONE, order_id=None, text="Nothing was sent: Edge Trader has no record of it.")
            elif status == "ACCEPTED" and t.get("order_id"):
                rec.update(state=SENT, order_id=t["order_id"], text="Schwab's order list matched it.")
            elif status in ("RESOLVED_MANUALLY", "REJECTED", "RATE_LIMITED"):
                rec.update(state=NONE, order_id=None, text=f"Last entry {status.replace('_', ' ').lower()}.")
            else:
                continue
            changed = True
        if changed:
            self._save(recs)

    def recover(self) -> None:
        """At startup: a click that was running when Edge Trader stopped never finished (architect's
        review of PR #19). A SENDING row becomes UNKNOWN, so it follows its ticket (_settle); a
        FLIPPING row becomes RED: its cancel may or may not have reached Schwab, and the other side
        was not sent (the row turns SENDING before that)."""
        with self._lock:
            recs = self._load()
            changed = False
            for ticker, rec in recs.items():
                if rec.get("state") == SENDING:
                    rec.update(state=UNKNOWN, text="Edge Trader restarted while this entry was being sent. "
                                                   "Check thinkorswim, then press Resolve.")
                elif rec.get("state") == FLIPPING:
                    rec.update(state=RED, text=f"Edge Trader restarted during a flip, before the other side was "
                                               f"sent. The {str(rec.get('side') or '').lower()} entry may or may "
                                               f"not be cancelled. Check the {ticker} order in thinkorswim.",
                               red_why=f"{ticker}: Edge Trader restarted during a flip. Use the ticket or "
                                       "thinkorswim for it today.")
                else:
                    continue
                changed = True
                log.error("opening plan: %s was %s at startup; now %s", ticker,
                          "SENDING" if rec["state"] == UNKNOWN else "FLIPPING", rec["state"])
            if changed:
                self._save(recs)

    def _blocked_names(self) -> Optional[set]:
        """Names an unclear order blocks; None means every name is blocked (no per-name list)."""
        st = self.trader.status()
        names = st.get("blocked_names")
        if names is None:
            # Before fork PR #13 any unclear ticket blocks every new ticket (Trader.submit).
            return None if st.get("blocked") else set()
        return {str(n).upper() for n in names}

    @staticmethod
    def _find_row(view: Mapping, ticker: str) -> Optional[Mapping]:
        return next((r for r in view.get("rows") or [] if str(r.get("ticker") or "").upper() == ticker), None)

    def _sized(self, row: Mapping, side: str) -> tuple[Optional[dict], str]:
        """What a send for this row and side would be: trigger, stop, the plan's shares and the
        shares sent (the size stage's result, companion/plan_size.py; 1 share at the default
        stage), and the stage in words. (None, "") when the row has no numbers."""
        s = row.get(side.lower())
        if not isinstance(s, Mapping):
            return None, ""
        trig, stop, shares = _dec(s.get("entry")), _dec(s.get("stop")), s.get("shares")
        if trig is None or stop is None or not isinstance(shares, int) or isinstance(shares, bool) or shares < 0:
            return None, ""
        n, why = plan_size.shares(shares, self.stage, price=trig)
        return ({"trigger": str(trig.quantize(Decimal("0.01"))), "stop": str(stop.quantize(Decimal("0.01"))),
                 "plan_shares": shares, "shares": n}, why)

    def _target(self, row: Mapping, side: str) -> Optional[str]:
        """The 5% target a Place on this side would send (break_entry.target_for), or None."""
        n = self._numbers(row, side)
        if n is None:
            return None
        try:
            return break_entry.fmt(break_entry.target_for(side, n["trigger"]))
        except ValueError:
            return None

    def _numbers(self, row: Mapping, side: str) -> Optional[dict]:
        return self._sized(row, side)[0]

    def _send_refusal(self, view: Mapping, ticker: str, side: str, blocked: Optional[set]) -> str:
        """Why a new entry for this row and side can't go now, or "" when it can."""
        held = self.held()
        if held:
            return held
        why = self._schwab_block(ticker)
        if why:
            return why
        if not self._armed():
            return "ARM is off. Arm entries on the dashboard first."
        if not self._market_open():
            return "The market is closed: break entries go in regular hours only (9:30 to 16:00 ET)."
        if view.get("stale") or view.get("state") == "STALE":
            age = (view.get("source") or {}).get("age_s")
            return (f"Old data: Edge Scanner last answered {int(age)} s ago." if isinstance(age, (int, float))
                    else "Old data from Edge Scanner.") + " Nothing is sent on old numbers."
        if view.get("state") != "OK":
            return view.get("message") or "No plan right now."
        row = self._find_row(view, ticker)
        if row is None:
            return f"{ticker} is not on today's plan."
        bar = row.get("bar") or {}
        if bar.get("state") != "FINAL":
            return ("The 09:30 minute is not final yet: the levels are the minute so far."
                    if bar.get("state") == "SO_FAR" else bar.get("text") or "No final 09:30 minute yet.")
        calm = (view.get("calm") or {}).get("calm")
        if calm is None:
            return "Calm flag not known: the plan can't tell if longs are allowed today. No send."
        if calm and str(side).upper() == "LONG":
            return CALM_NO_LONG
        if blocked is None:
            return "An earlier order's outcome is not confirmed. Check thinkorswim, then press Resolve on the dashboard."
        if ticker in blocked:
            return f"An earlier {ticker} order's outcome is not confirmed. Check thinkorswim, then press Resolve."
        n = self._numbers(row, side)
        if n is None:
            return (row.get("shares") or {}).get("text") or "The row has no shares for that side."
        if n["shares"] < 1:
            return f"0 shares for the {side.lower()} side at this risk."
        return ""

    def _orders_fresh(self) -> bool:
        try:
            return bool(self._orders_fresh_fn())
        except Exception:
            return False                      # can't tell: old

    def _order(self, rec: Mapping, orders: list[dict]) -> Optional[dict]:
        oid = rec.get("order_id")
        return next((o for o in orders if oid is not None and o.get("orderId") == oid), None)

    @staticmethod
    def _describe(o: Mapping) -> dict:
        """The poller's view of one order, in words."""
        status, filled = o.get("status"), _num(o.get("filledQuantity"))
        d = {"order_status": status, "filled": filled, "resting": False, "ended": False}
        if filled is None:
            d["text"] = "Schwab does not report a fill count for it. Check thinkorswim."
        elif filled > 0 or status == "FILLED":
            d["text"] = f"{filled:g} filled. Manage the position on the dashboard."
        elif status in LIVE:
            d.update(resting=True, text=f"Resting at Schwab ({status}), nothing filled.")
        elif status in ACKNOWLEDGING:
            d["text"] = "Sent. Schwab has not acknowledged it yet."
        elif status in DONE_UNFILLED:
            why = o.get("statusDescription") or ""
            d.update(ended=True, text=f"Ended {status} with nothing filled." + (f" Schwab: {why}" if why else ""))
        else:
            d["text"] = f"Schwab shows {status}. Check thinkorswim."
        return d

    def _entry_state(self, rec: Mapping, orders: list[dict]) -> dict:
        """The row's entry: this file's record joined with the poller's view of the order."""
        state = rec.get("state") or NONE
        out = {"state": state, "side": rec.get("side"), "order_id": rec.get("order_id"),
               "order_status": None, "filled": None, "text": rec.get("text") or "", "red": state == RED,
               "resting": False, "done": state == NONE, "order_text": "",
               "origin": rec.get("origin"), "kind": rec.get("kind"),
               # Step 7: "Flipped by the armed plan (2 of 3)." while that flip's order is the row's.
               "auto_text": (rec.get("auto_note") or "") if rec.get("auto_note_for") is not None
               and str(rec.get("auto_note_for")) == str(rec.get("order_id")) else ""}
        if state == RED and rec.get("order_id"):
            # A red row keeps its red text; its entry's status goes on its own line under it. A
            # restart can cut a flip off before its cancel, so the entry may still rest (architect's
            # second review of PR #19).
            o = self._order(rec, orders)
            if o is not None:
                self._note_block(o)
                d = self._describe(o)
                out.update(order_status=d["order_status"], filled=d["filled"], resting=d["resting"],
                           order_text=d["text"])
            return out
        if state != SENT:
            return out
        o = self._order(rec, orders)
        if o is None:
            out["text"] = out["text"] or "Sent. Waiting for Schwab's order list to show it."
            return out
        self._note_block(o)
        d = self._describe(o)
        out.update(order_status=d["order_status"], filled=d["filled"], resting=d["resting"], done=d["ended"],
                   text=d["text"])
        return out

    def _positions_read(self) -> tuple[Mapping, bool]:
        """The poller's positions and whether they are fresh. Unreadable: old (when unsure, refuse)."""
        try:
            return dict(self._positions_fn() or {}), bool(self._positions_fresh_fn())
        except Exception:
            log.exception("opening plan: positions could not be read")
            return {}, False

    def _beside(self, ticker: str, side: str, rec: Mapping, orders: list[dict], fresh: bool) -> str:
        """Brief 25 rule B: a new entry goes beside the user's own trades on the same side and is
        refused on the other side or when the side is not clear (companion/plan_side.py). The row's
        own entry and its stop are the plan's, never the user's."""
        positions, pfresh = self._positions_read()
        ps = plan_side.plan_shares(rec, orders)
        code, text = plan_side.manual_refusal(ticker, side, positions, orders, pfresh, fresh, ps.ids, ps.held)
        return "" if code == plan_side.OK else text

    def _manual_line(self, ticker: str, rec: Mapping, orders: list[dict]) -> str:
        """Brief 25 rule F: "You also hold M T by hand" or "You also have a working order on T"."""
        positions, pfresh = self._positions_read()
        if not pfresh:
            return ""
        ps = plan_side.plan_shares(rec, orders)
        try:
            return plan_side.manual(ticker, positions, orders, ps.ids, ps.held).line()
        except Exception:
            return ""

    def _foreign(self, ticker: str, rec: Mapping, orders: list[dict]) -> Optional[dict]:
        """A working order on this name that this row did not send (the ticket, thinkorswim).
        Not used by Place, Flip, Step 6's armed send or Step 7's flip and re-level since brief 25 (the
        side rule: _beside, _auto_refusal, _swap_side); kept for Step 8's branch (ET PR #25) until it moves."""
        own = rec.get("order_id")
        for o in orders:
            if o.get("orderId") == own or o.get("status") not in LIVE:
                continue
            if any(str((leg.get("instrument") or {}).get("symbol") or "").upper() == ticker
                   for leg in o.get("orderLegCollection") or []):
                return o
        return None

    @staticmethod
    def _taken(ticker: str, rec: Mapping) -> str:
        """Take control (Ash, 2026-11-18 13:40:22 UTC): the plan leaves a taken pick alone today."""
        return f"You took {ticker}: the plan leaves it to you. Give it back to use these buttons." \
            if rec.get("taken") else ""

    def _schwab_block(self, ticker: str) -> str:
        """Schwab said it takes no online opening order for this name today (a preview's reject or a
        rejected order's words; companion/schwab_blocks.py): the refusal, or "". Ash's card pick "All
        three fixes", Edge Trader project thread, 2026-12-16 21:54:50 UTC (CBRS at that day's open)."""
        said = self._blocks.why(ticker, self._now())
        return schwab_blocks.refusal(ticker, said) if said else ""

    def _note_block(self, o: Mapping) -> None:
        """A rejected order whose words say the name can't be opened online blocks the name today."""
        if o.get("status") != "REJECTED" or not o.get("statusDescription"):
            return
        for leg in o.get("orderLegCollection") or []:
            sym = str((leg.get("instrument") or {}).get("symbol") or "").upper().strip()
            if sym and self._blocks.note(sym, o.get("statusDescription"), self._now()):
                log.warning("OPENING PLAN %s blocked for today: Schwab rejected order %s: %s", sym,
                            o.get("orderId"), str(o.get("statusDescription"))[:200])
                return

    def _place_refusal(self, view, ticker, side, rec, entry, orders, blocked, fresh: bool = True) -> str:
        state = entry["state"]
        if rec.get("taken"):
            return self._taken(ticker, rec)
        if state in BUSY:
            return f"{ticker}: the last click is still running."
        if state == RED:
            return rec.get("red_why") or f"{ticker} stopped after a flip today. Use the ticket or thinkorswim for it."
        if state == UNKNOWN:
            return f"{ticker}: the last entry's outcome is not confirmed. Check thinkorswim, then press Resolve."
        if not fresh:
            return ORDERS_OLD
        if state == SENT and not entry["done"]:
            return f"{ticker} already has an entry today."
        # Brief 25: the user's own same-side orders and shares no longer refuse ("One entry per name"
        # until then); the other side, or a side that is not clear, does.
        why = self._beside(ticker, side, rec, orders, fresh)
        if why:
            return why
        return self._send_refusal(view, ticker, side, blocked)

    def _flip_refusal(self, view, ticker, rec, entry, orders, blocked, fresh: bool = True) -> str:
        if rec.get("taken"):
            return self._taken(ticker, rec)
        if entry["state"] in BUSY:
            return f"{ticker}: the last click is still running."
        if entry["state"] == RED:
            return rec.get("red_why") or f"{ticker} stopped after a flip today. Use the ticket or thinkorswim for it."
        if not fresh:
            return ORDERS_OLD
        if entry["state"] != SENT or not entry["resting"]:
            return f"{ticker} has no resting, unfilled entry to flip."
        used = int(rec.get("flips") or 0)
        if used >= self.flips:
            return f"{ticker}: {used} of {self.flips} flips used today (max_flips_per_row in playbook.json)."
        # Brief 25: refused before the cancel when the user is on the flip's new side's other side.
        why = self._beside(ticker, OTHER[rec.get("side") or "LONG"], rec, orders, fresh)
        if why:
            return why
        return self._send_refusal(view, ticker, OTHER[rec.get("side") or "LONG"], blocked)

    @staticmethod
    def _cancel_refusal(entry: Mapping, fresh: bool) -> str:
        """Why the page's Cancel is off, or "" when it works. A sent entry can be cancelled even on an
        old order list (cancelling only removes risk). A red row's entry only when the list is fresh
        and shows it resting with nothing filled: the row is red because the state is unclear
        (architect's second review of PR #19). cancel_entry reads Schwab again before it cancels."""
        if entry["state"] == SENT:
            ok = entry["order_id"] and not entry["done"] and not (entry["filled"] or 0) > 0
            return "" if ok else "Nothing to cancel."
        if entry["state"] == RED and entry["order_id"]:
            if not fresh:
                return ORDERS_OLD_CANCEL
            return "" if entry["resting"] else "Nothing resting to cancel. Check thinkorswim."
        return "Nothing to cancel."

    # ---- what the page shows ----------------------------------------------------------------

    def state(self) -> dict:
        """Every row's entry and which buttons work now, each refusal in words."""
        view = self._view()
        orders = self._orders()
        fresh = self._orders_fresh()
        out = {"enabled": True, "demo": self.demo, "armed": self._armed(), "market_open": self._market_open(),
               "break_max_shares": break_entry.BREAK_MAX_SHARES, "max_flips": self.flips, "rows": [],
               "size_stage": plan_size.label(self.stage),
               "size_switch": plan_size.switch_name(self.stage), "size_full_ok": self.full_ok,
               "error": "", "orders_old": "" if fresh else ORDERS_OLD}
        try:
            with self._lock:
                recs = self._load()
                self._settle(recs)
            blocked = self._blocked_names()
        except Exception as e:
            out["error"] = f"Entry records could not be read ({e}). No buttons until they can."[:300]
            return out
        rows = view.get("rows") or []
        held = self._held_prices([str(r.get("ticker") or "").upper() for r in rows])
        for row in rows:
            ticker = str(row.get("ticker") or "").upper()
            rec = recs.get(ticker) or {}
            entry = self._entry_state(rec, orders)
            # Step 8's chase line (brief 18 item 6), else Step 7's flip line from _entry_state.
            entry["auto_text"] = self._chase_text(rec, entry) or entry.get("auto_text") or ""
            r = {"ticker": ticker, "entry": entry, "flips": int(rec.get("flips") or 0),
                 "send": {k.lower(): self._numbers(row, k) for k in ("LONG", "SHORT")},
                 "stage": {k.lower(): self._sized(row, k)[1] for k in ("LONG", "SHORT")},
                 "place": {k.lower(): self._place_refusal(view, ticker, k, rec, entry, orders, blocked, fresh)
                           for k in ("LONG", "SHORT")},
                 "cancel": self._cancel_refusal(entry, fresh),
                 "flip_to": OTHER[entry["side"]].lower() if entry["side"] in OTHER else None,
                 "flip": self._flip_refusal(view, ticker, rec, entry, orders, blocked, fresh),
                 "manual": self._manual_line(ticker, rec, orders),
                 # The A1 page (2026-11-18): Take control, and the Chase click's own record and check.
                 "taken": bool(rec.get("taken")),
                 "click_chase": rec.get("click_chase"),
                 "chase": {k.lower(): self._chase_click_refusal(view, ticker, k, rec, entry, orders, blocked, fresh)
                           for k in ("LONG", "SHORT")},
                 "price": {k.lower(): self._price_line(row, k, held.get(ticker)) for k in ("LONG", "SHORT")},
                 # Ash's 5% target: what a Place would send per side, and the target the row's
                 # last click sent (a chase counts from its own trigger).
                 "target": {**{k.lower(): self._target(row, k) for k in ("LONG", "SHORT")},
                            "sent": rec.get("target")}}
            out["rows"].append(r)
        return out

    def _held_prices(self, tickers: list) -> Mapping:
        """The newest held quote per name (plan_price.Prices). Unreadable: none (the line says so)."""
        try:
            return dict(self._prices_fn(tickers) or {})
        except Exception:
            log.exception("opening plan: held prices could not be read")
            return {}

    def _price_line(self, row: Mapping, side: str, q: Optional[Mapping]) -> Optional[dict]:
        """Brief 29 part B: what the newest held price says about this side before the click, or
        None while the 09:30 bar is not final or the side has no numbers. Display only: it never
        turns a button off and never lets a click through (the click reads Schwab's quote again)."""
        if (row.get("bar") or {}).get("state") != "FINAL":
            return None
        n = self._numbers(row, side)
        if n is None:
            return None
        return plan_price.line(side, n["trigger"], n["stop"], q, self._now())

    # ---- clicks -----------------------------------------------------------------------------

    def _refuse(self, ticker: str, error: str, **kw) -> dict:
        return {"ok": False, "ticker": ticker, "error": error, **kw}

    @staticmethod
    def _same(expected: Any, n: Mapping) -> bool:
        """The page's displayed numbers equal the server's own (a stale page is refused)."""
        if not isinstance(expected, Mapping):
            return False
        return (_dec(expected.get("trigger")) == Decimal(n["trigger"]) and _dec(expected.get("stop")) == Decimal(n["stop"])
                and expected.get("shares") == n["shares"])

    def _claim_send(self, view, ticker: str, side: str, expected, flip_from: Optional[str] = None):
        """Under the lock: check the row and side, then claim it as SENDING. (request, None) or (None, refusal)."""
        row = self._find_row(view, ticker)
        n = self._numbers(row, side) if row else None
        if n is None or not self._same(expected, n):
            shown = "" if n is None else f" It is now {side.lower()} {n['trigger']}, stop {n['stop']}, {n['shares']} sh."
            return None, f"The plan changed since the page showed it.{shown} Review and click again."
        try:
            # Ash's 5% target (break_entry.TARGET_PCT, 2026-11-18 23:46:05 UTC), from the plan's level.
            req = break_entry.build_request(ticker, side, n["trigger"], n["stop"], n["shares"],
                                            target=break_entry.target_for(side, n["trigger"]))
        except ValueError as e:
            return None, f"Could not build the order: {e}"
        self._put_click(ticker, state=SENDING, side=side, ticket_id=req["ticket_id"], order_id=None, click_chase=None,
                  target=req.get("target_price"),
                  text=f"Sending the {side.lower()} break entry." if not flip_from else
                  f"Cancelled the {flip_from.lower()} entry; sending the {side.lower()} break entry.")
        log.warning("OPENING PLAN %s %s break: trigger %s stop %s, %s sh (plan %s)", side, ticker,
                    n["trigger"], n["stop"], n["shares"], n["plan_shares"])
        return req, None

    def _send(self, ticker: str, side: str, req: dict) -> dict:
        """Trader.submit, once, and the row's record from its answer. No lock held while it runs.
        The request was built here from the server's own row (_claim_send), so its share count is
        the size stage's result: only that lets it past BREAK_MAX_SHARES (break_entry.plan_cap)."""
        try:
            with break_entry.plan_cap(req["qty"]):
                r = self.trader.submit(req)
        except Exception as e:                       # Trader.submit reports its own errors; this is a bug
            log.exception("opening plan submit failed")
            r = {"ok": False, "status": UNKNOWN, "ticket_id": req["ticket_id"],
                 "error": f"Error while sending ({e}). The order MAY be live: check thinkorswim."[:300]}
        with self._lock:
            if r.get("ok") and r.get("order_id"):
                self._put(ticker, state=SENT, order_id=r["order_id"], text="", **self._auto_ids(ticker, r["order_id"]))
            elif r.get("ok") or r.get("status") == UNKNOWN or r.get("duplicate"):
                # Accepted without an order id, or no clear answer: Trader.submit keeps the name
                # blocked until the poller finds it or the user presses Resolve.
                self._put(ticker, state=UNKNOWN, order_id=r.get("order_id"),
                          text=r.get("error") or "Schwab accepted it without an order id. Check thinkorswim.",
                          **self._auto_ids(ticker, r.get("order_id")))
            else:
                # Refused before sending, rejected (4xx) or throttled (429): nothing is live.
                self._put(ticker, state=NONE, order_id=None, text=f"Not sent: {r.get('error') or r.get('status')}")
        return {**r, "ticker": ticker, "side": side}

    def _auto_ids(self, ticker: str, order_id: Any) -> dict:
        """Under the lock: the armed plan's row keeps every order id it placed on the name today
        (brief 30, "the trap"). After the plan's own flip or re-level, or a chase after a flip, the
        poller's list (up to 5 s old) can still show the entry the plan cancelled as working, on the
        other side of its new entry. beside_auto counts these ids as the plan's, never the user's.
        {} for a click's row or no order id."""
        rec = self._load().get(ticker) or {}
        if rec.get("origin") != "auto" or not isinstance(order_id, int) or isinstance(order_id, bool):
            return {}
        ids = [i for i in rec.get("auto_order_ids") or [] if isinstance(i, int) and not isinstance(i, bool)]
        return {"auto_order_ids": ids if order_id in ids else ids + [order_id]}

    def place(self, ticker: str, side: str, expected: Any) -> dict:
        ticker, side = str(ticker or "").upper().strip(), str(side or "").upper().strip()
        if self.demo:
            return self._refuse(ticker, "Demo mode: no orders and no Schwab calls.")
        if side not in OTHER:
            return self._refuse(ticker, "Pick long or short.")
        view = self._view()                 # may ask Edge Scanner (feed spacing); no lock held
        orders = self._orders()
        fresh = self._orders_fresh()
        with self._lock:
            try:
                recs = self._load()
                self._settle(recs)
                blocked = self._blocked_names()
            except Exception as e:
                return self._refuse(ticker, f"Not sent: {e}."[:300])
            rec = recs.get(ticker) or {}
            entry = self._entry_state(rec, orders)
            why = self._place_refusal(view, ticker, side, rec, entry, orders, blocked, fresh)
            if why:
                return self._refuse(ticker, why)
            req, why = self._claim_send(view, ticker, side, expected)
            if why:
                return self._refuse(ticker, why)
        return self._send(ticker, side, req)

    def cancel(self, ticker: str, order_id: Optional[int] = None) -> dict:
        """Cancel the row's entry through the dashboard's own Cancel entry path. No arming needed:
        cancelling an entry only removes risk (app.py /api/ticket/cancel). `order_id` is the entry
        the caller saw (Flat all, companion/plan_flat.py): a different one on the row refuses."""
        ticker = str(ticker or "").upper().strip()
        if self.demo:
            return self._refuse(ticker, "Demo mode: no orders and no Schwab calls.")
        with self._lock:
            try:
                recs = self._load()
                self._settle(recs)
                rec = recs.get(ticker) or {}
            except Exception as e:
                return self._refuse(ticker, f"Not cancelled: {e}."[:300])
            if rec.get("taken"):
                return self._refuse(ticker, self._taken(ticker, rec))
            if rec.get("state") in BUSY:
                return self._refuse(ticker, f"{ticker}: the last click is still running.")
            oid = rec.get("order_id")
            if not oid or rec.get("state") not in (SENT, RED):
                return self._refuse(ticker, "Nothing to cancel on this row.")
            if order_id is not None and oid != order_id:
                return self._refuse(ticker, f"The row's entry is now order {oid}, not {order_id}. Look again.")
            # The click takes the row before its request: whatever Schwab answers, the armed plan
            # leaves this row today (ruling of 2026-11-13 16:17 UTC).
            self._put_click(ticker)
        try:
            r = self.trader.cancel_entry(int(oid))
        except Exception as e:
            r = {"ok": False, "error": f"Cancel failed: {e}"[:300]}
        if r.get("ok"):
            with self._lock:
                if rec.get("state") == RED:
                    # A row that stopped after a flip stays stopped for the day (README), even once
                    # its entry is cancelled: only the user's ticket or thinkorswim acts on it.
                    self._put(ticker, state=RED, order_id=None,
                              text="Cancelled, nothing filled. The row stays stopped for today after the flip.")
                else:
                    self._put(ticker, state=NONE, order_id=None, text="Cancelled, nothing filled.")
        return {**r, "ticker": ticker}

    def flip(self, ticker: str, expected: Any) -> dict:
        """Cancel the resting entry, wait for Schwab to confirm it with nothing filled, then place
        the other side. `expected` is the other side's numbers as the page showed them."""
        ticker = str(ticker or "").upper().strip()
        if self.demo:
            return self._refuse(ticker, "Demo mode: no orders and no Schwab calls.")
        view = self._view()
        orders = self._orders()
        fresh = self._orders_fresh()
        with self._lock:
            try:
                recs = self._load()
                self._settle(recs)
                blocked = self._blocked_names()
            except Exception as e:
                return self._refuse(ticker, f"Not flipped: {e}."[:300])
            rec = recs.get(ticker) or {}
            entry = self._entry_state(rec, orders)
            why = self._flip_refusal(view, ticker, rec, entry, orders, blocked, fresh)
            if why:
                return self._refuse(ticker, why)
            old = rec["side"]
            new = OTHER[old]
            row = self._find_row(view, ticker)
            n = self._numbers(row, new) if row else None
            if n is None or not self._same(expected, n):
                return self._refuse(ticker, "The plan changed since the page showed it. Review and click again.")
            oid = int(rec["order_id"])
            # The flip counts from the click: a flip that stops half-way still used one.
            self._put_click(ticker, state=FLIPPING, flips=int(rec.get("flips") or 0) + 1,
                            text=f"Flipping to {new.lower()}: cancelling the {old.lower()} entry.")
        log.warning("OPENING PLAN flip %s: cancel %s entry %s, then %s", ticker, old, oid, new)
        try:
            c = self.trader.cancel_entry(oid)
        except Exception as e:
            c = {"ok": False, "error": f"Cancel failed: {e}"[:300]}
        if not c.get("ok"):
            err = str(c.get("error") or c.get("status") or "no answer")
            with self._lock:
                if err.startswith("Another order action is in progress"):
                    # Refused before any request (Trader's own lock): nothing changed at Schwab.
                    self._put(ticker, state=SENT, flips=int(rec.get("flips") or 0), text="")
                    return self._refuse(ticker, f"Not flipped: {err} The {old.lower()} entry still rests.")
                text = (f"Flip stopped: {err.rstrip('.')}. Nothing new was placed. Check the {ticker} "
                        "order and position in thinkorswim.")
                self._put(ticker, state=RED, text=text, red_why=None)
            return self._refuse(ticker, text, red=True, cancel=c)
        # Confirmed: Schwab says CANCELED with nothing filled (Trader.cancel_entry). Check again
        # before the new side: the click's rules hold at the moment of the send, not of the click.
        view = self._view()
        orders = self._orders()
        fresh = self._orders_fresh()
        with self._lock:
            try:
                blocked = self._blocked_names()
            except Exception:
                blocked = None                       # refuses: "not confirmed"
            # The same list checks as Place (architect's review of PR #19): a fresh order list, and
            # since brief 25 the side rule for the new side (the cancelled entry is the plan's).
            why = (ORDERS_OLD if not fresh else
                   self._beside(ticker, new, {"order_id": oid, "side": old}, orders, fresh)
                   or self._send_refusal(view, ticker, new, blocked))
            if why:
                self._put(ticker, state=NONE, order_id=None,
                          text=f"Cancelled the {old.lower()} entry. Did not place the {new.lower()}: {why}")
                return self._refuse(ticker, f"Cancelled the {old.lower()} entry. Did not place the "
                                            f"{new.lower()}: {why}", cancel=c)
            req, why = self._claim_send(view, ticker, new, expected, flip_from=old)
            if why:
                self._put(ticker, state=NONE, order_id=None, text=f"Cancelled the {old.lower()} entry. {why}")
                return self._refuse(ticker, f"Cancelled the {old.lower()} entry. {why}", cancel=c)
        # The open of 2026-12-16: ORCL broke the other way, Ash's Flip cancelled the short, then
        # refused the long because the ask was already past its level, and placed nothing. A flip
        # comes when the price has crossed back, so the new side is often through by the send. As
        # the armed plan's send does (limit_guards, change 2 of Ash's "do all 5"): through the level
        # but not past its limit, it goes as a LIMIT at the limit with its stop attached; past the
        # limit it is refused and the words say Chase (Ash's card pick "All three fixes", Edge
        # Trader project thread, 2026-12-16 21:54:50 UTC).
        with break_entry.limit_guards():
            r = self._send(ticker, new, req)
        if not r.get("ok"):
            # Only a send refused for a price past its limit, with nothing live (_send set the row
            # NONE), points to Chase. Any other refusal keeps _send's own words (a price at the new
            # side's stop is no chase; an unclear answer says "the order MAY be live").
            err = str(r.get("error") or "")
            with self._lock:
                nothing = (self._load().get(ticker) or {}).get("state") == NONE and PAST_LIMIT in err
                if nothing:
                    text = (f"Cancelled the {old.lower()} entry. The {new.lower()} was not sent: "
                            f"{str(r.get('error') or r.get('status') or 'no answer').rstrip('.')}. Nothing rests "
                            f"on {ticker} now: use Chase {new.lower()} to enter at the price.")
                    self._put(ticker, text=text)
            log.warning("OPENING PLAN flip %s: cancelled the %s entry, the %s was not sent: %s", ticker,
                        old.lower(), new.lower(), str(r.get("error") or r.get("status") or "no answer")[:300])
            if nothing:
                return {**r, "error": text, "cancel": c}
        return {**r, "cancel": c}

    # ---- the size switch (Ash, 2026-11-18 22:34:51 UTC) --------------------------------------

    def set_size(self, name: Any, save: Optional[Callable[[str, str], None]] = None) -> dict:
        """Ash's "1 share" / "Full" switch: the stage every later Place, Place all 4, Flip and Chase
        click uses. Nothing is sent and nothing resting changes. Full needs the cover watch
        (EDGE_TRADER_PLAN_FLAT=1, brief 19 Part C), as a playbook stage above 1 share does. A click
        that began on the other size is refused by its own check (the page sends the shares it showed)."""
        key = str(name or "").strip().lower()
        if key not in plan_size.SWITCH:
            return {"ok": False, "error": "Pick 1 share or Full."}
        if key != "1_share" and not self.full_ok:
            return {"ok": False, "error": "Full needs Flat all and the cover watch on (EDGE_TRADER_PLAN_FLAT=1)."}
        with self._lock:
            if save is not None:
                try:
                    save(plan_size.SWITCH_KEY, key)
                except Exception as e:
                    return {"ok": False, "error": f"Not saved: {e}."[:300]}
            self.stage = plan_size.SWITCH[key]
        log.warning("OPENING PLAN size switch: %s", plan_size.label(self.stage))
        return {"ok": True, "size_switch": key, "size_stage": plan_size.label(self.stage)}

    # ---- the A1 page's clicks (Ash's go 2026-11-18 20:00:20 UTC) ------------------------------

    def place_all(self, picks: Any) -> dict:
        """Place all 4: one click, each pick through Place's own checks, in the order sent (rank
        order on the page), one at a time under Trader's lock. Ash, 2026-11-18 13:40:22 UTC: "I
        should have a button at the top which can arm and place all 4 orders". Each pick carries the
        side and numbers the page showed (`expected`), and any difference refuses that pick only.
        A pick refused or not sent does not stop the others; Schwab's 429 stops the rest."""
        if self.demo:
            return {"ok": False, "error": "Demo mode: no orders and no Schwab calls.", "results": []}
        if not isinstance(picks, list) or not picks:
            return {"ok": False, "error": "No picks to place.", "results": []}
        if len(picks) > 8:
            return {"ok": False, "error": "Too many picks in one click.", "results": []}
        seen, results, stopped = set(), [], ""
        # One Schwab quotes call for all the picks, reused by their sends while young (Ash's card
        # pick "One quote call for all 4", 2026-11-19 16:13:44 UTC; break_entry.shared_quotes).
        names = [str(p.get("ticker") or "") for p in picks if isinstance(p, Mapping)]
        for p in picks:
            if not isinstance(p, Mapping):
                results.append(self._refuse("", "A pick must be an object."))
                continue
            ticker = str(p.get("ticker") or "").upper().strip()
            if ticker in seen:
                results.append(self._refuse(ticker, f"{ticker} was already in this click."))
                continue
            seen.add(ticker)
            if stopped:
                results.append(self._refuse(ticker, stopped))
                continue
            try:
                with break_entry.shared_quotes(names):
                    r = self.place(ticker, p.get("side"), p.get("expected"))
            except Exception as e:                   # place reports its own errors; this is a bug
                log.exception("place all: %s", ticker)
                r = self._refuse(ticker, f"Error while placing ({e}). Check thinkorswim."[:300])
            results.append(r)
            if r.get("status") == "RATE_LIMITED" or "429" in str(r.get("error") or ""):
                stopped = "Not sent: Schwab is throttling (429), so Place all stopped."
        ok = all(r.get("ok") for r in results)
        log.warning("OPENING PLAN place all: %s", ", ".join(
            f"{r.get('ticker')} {'ok' if r.get('ok') else 'refused'}" for r in results))
        return {"ok": ok, "results": results,
                "error": "" if ok else f"{sum(1 for r in results if not r.get('ok'))} of {len(results)} not placed."}

    def take(self, ticker: str, on: bool = True) -> dict:
        """Take control of a pick, or give it back (Ash, 2026-11-18 13:40:22 UTC: "buttons to take
        control of one"). A taken pick: the plan's Place, Flip, Chase and Cancel refuse, and Flat all
        leaves it (companion/plan_flat.py). Nothing is sent; the orders on it stay as they are. Like
        any click it takes the row from the armed plan for the day (_put_click)."""
        ticker = str(ticker or "").upper().strip()
        if not ticker:
            return self._refuse(ticker, "No pick named.")
        if self.demo:
            return self._refuse(ticker, "Demo mode: nothing is saved.")
        with self._lock:
            try:
                recs = self._load()
            except Exception as e:
                return self._refuse(ticker, f"Not saved: {e}."[:300])
            rec = recs.get(ticker) or {}
            if rec.get("state") in BUSY:
                return self._refuse(ticker, f"{ticker}: the last click is still running.")
            self._put_click(ticker, taken=bool(on))
        log.warning("OPENING PLAN %s %s", "take" if on else "give back", ticker)
        return {"ok": True, "ticker": ticker, "taken": bool(on)}

    def _chase_click_refusal(self, view, ticker: str, side: str, rec: Mapping, entry: Mapping,
                             orders: list[dict], blocked: Optional[set], fresh: bool) -> str:
        """Why a Chase on this side can't go now (before the quote), or "". The price check is the
        click's own (chase()); the page offers Chase only once the price is past the entry."""
        if rec.get("taken"):
            return self._taken(ticker, rec)
        state = entry["state"]
        if state in BUSY:
            return f"{ticker}: the last click is still running."
        if state == RED:
            return rec.get("red_why") or f"{ticker} stopped after a flip today. Use the ticket or thinkorswim for it."
        if state == UNKNOWN:
            return f"{ticker}: the last entry's outcome is not confirmed. Check thinkorswim, then press Resolve."
        if not fresh:
            return ORDERS_OLD
        if (entry.get("filled") or 0) > 0:
            return f"{ticker} has filled. Manage it on the dashboard or in thinkorswim."
        if state == SENT and not entry["done"]:
            if not entry["resting"]:
                return f"{ticker}'s entry is not resting unfilled at Schwab. Check thinkorswim."
            if rec.get("side") != side:
                return f"{ticker}'s entry is {str(rec.get('side') or '').lower()}: chase that side, or flip."
        why = self._beside(ticker, side, rec, orders, fresh)
        if why:
            return why
        return self._send_refusal(view, ticker, side, blocked)

    def chase(self, ticker: str, side: str, expected: Any) -> dict:
        """Chase (Ash, 2026-11-18 14:01:28 UTC): the price is past the entry and nothing filled, so
        cancel the resting entry (if one rests), confirm it with nothing filled, and send a
        LIMIT 0.1% past the price (break_entry.chase_levels), always a LIMIT with its stop attached,
        also when the price is back inside by the send (break_entry.make_plan), its stop still the 09:30 minute's
        other side. "Chase again" is the same click on the chase order. Shares: the
        plan's shares for the side, made smaller so the dollar risk does not grow (the stop is
        farther away), never more; then the size stage (1 share at the test stage).
        `expected` is {"stop", "shares"} as the page showed the side."""
        ticker, side = str(ticker or "").upper().strip(), str(side or "").upper().strip()
        if self.demo:
            return self._refuse(ticker, "Demo mode: no orders and no Schwab calls.")
        if side not in OTHER:
            return self._refuse(ticker, "Pick long or short.")
        view = self._view()
        orders = self._orders()
        fresh = self._orders_fresh()
        with self._lock:
            try:
                recs = self._load()
                self._settle(recs)
                blocked = self._blocked_names()
            except Exception as e:
                return self._refuse(ticker, f"Not sent: {e}."[:300])
            rec = recs.get(ticker) or {}
            entry = self._entry_state(rec, orders)
            why = self._chase_click_refusal(view, ticker, side, rec, entry, orders, blocked, fresh)
            if why:
                return self._refuse(ticker, why)
            row = self._find_row(view, ticker)
            n = self._numbers(row, side) if row else None
            if n is None or not isinstance(expected, Mapping) or _dec(expected.get("stop")) != Decimal(n["stop"]) \
                    or expected.get("shares") != n["shares"]:
                return self._refuse(ticker, "The plan changed since the page showed it. Review and click again.")
            resting = rec.get("order_id") if entry["state"] == SENT and entry["resting"] else None
        # The price, read once now (one Schwab quote); the send reads it again (break_entry.prepare).
        try:
            q = self.trader.quote(ticker, max_age=0)
        except Exception as e:
            return self._refuse(ticker, f"Not sent: no quote ({e})."[:300])
        level, stop = Decimal(n["trigger"]), Decimal(n["stop"])
        bid, ask = _dec(q.get("bid")), _dec(q.get("ask"))
        if q.get("realtime") is not True or bid is None or ask is None or not 0 < bid <= ask:
            return self._refuse(ticker, "Schwab's quote is not usable (not real-time, or no bid and ask). Nothing was sent.")
        past = ask >= level if side == "LONG" else bid <= level
        if not past:
            px = ask if side == "LONG" else bid
            return self._refuse(ticker, f"Price {px} is back inside the {side.lower()} level {n['trigger']}: no chase. "
                                        "Use Place.")
        try:
            trig, lim = break_entry.chase_levels(side, bid, ask)
        except ValueError as e:
            return self._refuse(ticker, f"Not sent: {e}.")
        rps_level, rps_chase = abs(level - stop), abs(lim - stop)
        plan_n = int(n["plan_shares"])
        smaller = int((Decimal(plan_n) * rps_level / rps_chase).to_integral_value(rounding="ROUND_FLOOR")) \
            if rps_chase > 0 else 0
        qty, _why = plan_size.shares(min(plan_n, smaller), self.stage, price=lim)
        if qty < 1:
            return self._refuse(ticker, f"0 shares at the chase price {break_entry.fmt(lim)} for this risk. Nothing was sent.")
        try:
            # The chase's own trigger is its entry price: the 5% target counts from there.
            req = break_entry.build_request(ticker, side, trig, stop, qty, cap=abs(lim - trig),
                                            target=break_entry.target_for(side, trig))
        except ValueError as e:
            return self._refuse(ticker, f"Could not build the order: {e}")
        chase_rec = {"trigger": req["trigger"], "limit": req["limit"], "stop": req["stop"],
                     "target": req.get("target_price"), "shares": qty,
                     "at": self._now().isoformat(timespec="seconds")}
        c = None
        if resting:
            with self._lock:
                recs = self._load()
                rec = recs.get(ticker) or {}
                if rec.get("order_id") != resting or rec.get("state") != SENT or rec.get("taken"):
                    return self._refuse(ticker, "The row changed since the click began. Look again.")
                self._put_click(ticker, state=FLIPPING, text=f"Chasing: cancelling the {side.lower()} entry.")
            log.warning("OPENING PLAN chase %s: cancel entry %s, then %s at %s", ticker, resting, side, req["trigger"])
            try:
                c = self.trader.cancel_entry(int(resting))
            except Exception as e:
                c = {"ok": False, "error": f"Cancel failed: {e}"[:300]}
            if not c.get("ok"):
                err = str(c.get("error") or c.get("status") or "no answer")
                with self._lock:
                    if err.startswith("Another order action is in progress"):
                        self._put(ticker, state=SENT, text="")
                        return self._refuse(ticker, f"Not chased: {err} The entry still rests.")
                    text = (f"Chase stopped: {err.rstrip('.')}. Nothing new was placed. Check the {ticker} "
                            "order and position in thinkorswim.")
                    self._put(ticker, state=RED, text=text, red_why=None)
                return self._refuse(ticker, text, red=True, cancel=c)
        with self._lock:
            blocked = self._blocked_names()
            if blocked is None or ticker in blocked:
                self._put(ticker, state=NONE, order_id=None,
                          text="Cancelled the entry. Did not chase: an earlier order is not confirmed.")
                return self._refuse(ticker, "Did not chase: an earlier order's outcome is not confirmed.", cancel=c)
            held = self.held()
            if held:
                self._put(ticker, state=NONE, order_id=None, text=f"Cancelled the entry. Did not chase: {held}")
                return self._refuse(ticker, f"Did not chase: {held}", cancel=c)
            self._put_click(ticker, state=SENDING, side=side, ticket_id=req["ticket_id"], order_id=None,
                            target=req.get("target_price"), click_chase=chase_rec, chases_click=int(rec.get("chases_click") or 0) + 1,
                            text=f"Sending the {side.lower()} chase at {req['trigger']}, limit {req['limit']}.")
        log.warning("OPENING PLAN %s %s chase: trigger %s limit %s stop %s, %s sh (plan %s)", side, ticker,
                    req["trigger"], req["limit"], req["stop"], qty, plan_n)
        with break_entry.click_chase():
            r = self._send(ticker, side, req)
        return {**r, "chase": chase_rec, **({"cancel": c} if c else {})}


    # ---- the armed plan's twins (Step 6, brief 16 item 5) ------------------------------------

    def _auto_refusal(self, ticker: str, side: str, rec: Mapping, entry: Mapping, orders: list[dict],
                      blocked: Optional[set], fresh: bool) -> tuple[str, str, str]:
        """Place's row checks without Step 2's view: the tape's own tests (executor.py) replace
        "the row's first minute is final and fresh". The plan sends only on an empty row.
        A hold comes first (Flat all's batch, Step 9; a hold that cannot be read refuses): the
        automatic twins do not go through _send_refusal (architect, 2026-11-13 16:25 UTC).
        Returns (why, wait, side), ("", "", "") when the send may go. `wait` is "" for a refusal
        (the plan leaves the pick for the day), WAIT_ALL when no pick may go on this reading (an old
        order list or account read) and WAIT_NAME when only this name waits (its side is not clear).
        `side` is plan_side's code when the side rule answered (brief 25), else ""."""
        held = self.held()
        if held:
            return held, "", ""
        gone = self._replaced_text(ticker)
        if gone:
            return gone, "", ""                      # the plan leaves the pick for the day
        if rec.get("origin") == "click":
            return CLICK_TAKES_ROW, "", ""
        if rec:
            return f"{ticker} already has an entry record today ({rec.get('state')}).", "", ""
        if not self._armed():
            return "ARM is off on the dashboard.", "", ""
        if not self._market_open():
            return "The market is closed.", "", ""
        why = self._schwab_block(ticker)
        if why:
            return why, "", ""                       # the plan leaves the pick for the day
        if not fresh:
            return ORDERS_OLD, WAIT_ALL, ""
        if blocked is None:
            return ("An earlier order's outcome is not confirmed. Check thinkorswim, then press Resolve on the "
                    "dashboard."), "", ""
        if ticker in blocked:
            return (f"An earlier {ticker} order's outcome is not confirmed. Check thinkorswim, then press "
                    "Resolve."), "", ""
        # Brief 25 rule B, in place of "one entry per name" (Ash, 2026-11-13 20:01:19 UTC, and his card
        # pick "Plan trades beside you", 20:04:42 UTC; architect, 21:31 UTC): the plan's entry goes
        # beside the user's own trades on the same side, never on the other side, and waits while the
        # side is not clear. The row is empty here, so the plan holds no share of the name.
        positions, pfresh = self._positions_read()
        try:
            ps = plan_side.plan_shares(rec, orders)
            code, text = plan_side.manual_refusal(ticker, side, positions, orders, pfresh, fresh, ps.ids, ps.held)
        except Exception as e:                       # when unsure, send nothing
            code, text = plan_side.NOT_CLEAR, f"Could not read your {ticker} position and orders ({e}). Nothing was sent."[:300]
        if code == plan_side.OK:
            return "", "", ""
        if code == plan_side.OTHER_SIDE:
            return text, "", code
        return text, WAIT_ALL if text in (plan_side.ORDERS_OLD, plan_side.POSITIONS_OLD) else WAIT_NAME, code

    def _replaced_text(self, ticker: str) -> str:
        """Why the armed plan leaves `ticker`: the user swapped it out of today's plan (override, 09:25 to
        09:30 ET), or the override records do not read (when unsure, refuse). "" otherwise."""
        if self._replaced is None:
            return ""
        try:
            if ticker in self._replaced():
                return f"{ticker} was swapped out of today's plan by your override. The armed plan leaves it."
        except Exception as e:
            return f"The override records could not be read ({type(e).__name__}). Nothing was sent."
        return ""

    def _row_disagrees(self, view: Optional[Mapping], ticker: str, side: str, o: Mapping) -> str:
        """Step 2's row, when its 09:30 bar is final: its trigger and stop within one cent of the
        tape's (brief 16 item 5). "" when they agree or the row is not final. Only the trigger and
        stop are compared; the shares are the armed plan's own (BREAK_MAX_SHARES)."""
        row = self._find_row(view or {}, ticker)
        if row is None or (row.get("bar") or {}).get("state") != "FINAL":
            return ""
        # Trigger and stop only, never the shares: since the fit rule (opening_plan/fit.py) a row
        # with no account reading has no shares, and that must not skip this check.
        s = row.get(side.lower())
        t0, s0 = (_dec(s.get("entry")), _dec(s.get("stop"))) if isinstance(s, Mapping) else (None, None)
        if t0 is None or s0 is None:
            return ""
        n = {"trigger": str(t0.quantize(Decimal("0.01"))), "stop": str(s0.quantize(Decimal("0.01")))}
        cent = Decimal("0.01")
        trig, stop = Decimal(str(o["trigger"])), Decimal(str(o["stop"]))
        if abs(Decimal(n["trigger"]) - trig) > cent or abs(Decimal(n["stop"]) - stop) > cent:
            return (f"The open tape and Edge Scanner's 09:30 bar disagree for {ticker}: tape trigger {trig} stop "
                    f"{stop}, plan row trigger {n['trigger']} stop {n['stop']}. The armed plan sent nothing for it.")
        return ""

    def burst_clear(self) -> bool:
        """Nothing that makes every pick wait: Trader's order lock is free, and Schwab's order list and
        positions are fresh. The armed plan's burst runs only then (plan_auto/burst.py); otherwise its
        step stays one pick at a time, as before. No Schwab call."""
        lk = getattr(self.trader, "_send_lock", None)
        try:
            if lk is not None and lk.locked():
                return False
            return bool(self._orders_fresh()) and self._positions_read()[1]
        except Exception:
            return False

    def _burst_busy(self, ticker: str) -> bool:
        """trader_busy for a send of the armed plan's burst (send_gate.burst): the other picks' holds do
        not count, only the lock itself or this ticker's own hold. Only a hint, as trader_busy."""
        lk = getattr(self.trader, "_send_lock", None)
        try:
            return bool(lk is not None and (lk.held_for(ticker) if hasattr(lk, "held_for") else lk.locked()))
        except Exception:
            return False

    def trader_busy(self) -> bool:
        """Trader's order lock is held right now (a click, a ticket send or Flat all). Only a hint:
        Trader.submit and cancel_entry still refuse if it is taken after this check."""
        lk = getattr(self.trader, "_send_lock", None)
        try:
            return bool(lk is not None and lk.locked())
        except Exception:
            return False

    def place_auto(self, ticker: str, side: str, o: Mapping, pick: Optional[Mapping] = None,
                   view: Optional[Mapping] = None, log: Optional[Callable[..., None]] = None,
                   stage: Any = plan_size.ONE_SHARE) -> dict:
        """Place's twin for the armed plan: Step 3's break entry from the open tape's final range.
        `o` is engine.order_for of that range (trigger, stop, cap, shares). At the 1-share `stage`
        shares are capped by BREAK_MAX_SHARES; above it (_auto_shares) they are the card's shares at
        that stage, never more than `o`'s. The entry carries the 5% target in one OCO with the stop,
        as a click's does. `view` is Step 2's view from the feed's last answer (the executor's);
        this twin never asks Edge Scanner, and None or {} means no row check. Answers Trader.submit's
        dict, plus `not_sent` when no request left (then `again` and `busy`: Trader's own lock was
        busy, so the pick may try on a later reading)."""
        ticker, side = str(ticker or "").upper().strip(), str(side or "").upper().strip()
        log = log or (lambda event, **kw: None)
        if self.demo:
            return self._refuse(ticker, "Demo mode: no orders and no Schwab calls.", not_sent=True)
        if side not in OTHER:
            return self._refuse(ticker, "Pick long or short.", not_sent=True)
        if side == "LONG" and ((view or {}).get("calm") or {}).get("calm") is True:
            # The engine never asks for a long on a calm day; this holds even if it did.
            return self._refuse(ticker, CALM_NO_LONG, not_sent=True)
        if (self._burst_busy(ticker) if send_gate.in_burst() else self.trader_busy()):
            # Before the row is claimed: a busy lock writes and removes no SENDING record.
            return self._refuse(ticker, TRADER_BUSY, not_sent=True, again=True, busy=True)
        orders = self._orders()
        fresh = self._orders_fresh()
        with self._lock:
            try:
                recs = self._load()
                self._settle(recs)
                blocked = self._blocked_names()
            except Exception as e:
                return self._refuse(ticker, f"Not sent: {e}."[:300], not_sent=True)
            rec = recs.get(ticker) or {}
            entry = self._entry_state(rec, orders)
            why, wait, side_rule = self._auto_refusal(ticker, side, rec, entry, orders, blocked, fresh)
            if why:
                # An old order list (or account read) is a wait, not a refusal for the day: `again`
                # (not `busy`), so the pick tries on a later reading until the watch ends; nothing is
                # ever sent on an old list (architect's live-test notes N1, 2026-11-13 20:12 UTC). A
                # side that is not clear (brief 25) is a wait of this name only: `this_name`.
                # `log_fields` is what the plan's log keeps in place of the words: plan_side's text
                # can name the shares the user holds by hand, so the log gets its code and the side
                # (architect, 2026-11-13 21:53 and 21:59 UTC). The page keeps the words.
                logged = None if not side_rule or why in (ORDERS_OLD, plan_side.POSITIONS_OLD) else \
                    {"why": f"the side rule said {side_rule}", "side_rule": side_rule, "side": side.lower()}
                return self._refuse(ticker, why, not_sent=True, again=bool(wait), this_name=wait == WAIT_NAME,
                                    side_rule=side_rule, log_fields=logged)
            shares, card, size_why = self._auto_shares(view, ticker, side, o, stage)
            if shares < 1:
                return self._refuse(ticker, f"0 shares for the {side.lower()} side at this risk.", not_sent=True)
            red = self._row_disagrees(view, ticker, side, o)
            if red:
                self._put(ticker, state=RED, side=side, origin="auto", kind="break", order_id=None,
                          text=red, red_why=f"{ticker}: the tape and the plan row disagree. Use the ticket or "
                                            "thinkorswim for it today.")
                return self._refuse(ticker, red, not_sent=True, red=True)
            try:
                # Ash, project thread "Redesign the opening plan as one-click placement", 2026-11-18
                # 23:46:05 UTC: every plan order is a trigger bracket with a target 5% from its entry
                # and the stop. The armed send joins the clicks (pick "Full for clicks and Arm",
                # 2026-11-19 22:05:02 UTC).
                req = break_entry.build_request(ticker, side, o["trigger"], o["stop"], shares, cap=o["cap"],
                                                target=break_entry.target_for(side, o["trigger"]))
            except ValueError as e:
                return self._refuse(ticker, f"Could not build the order: {e}", not_sent=True)
            sent_at = self._now().isoformat(timespec="milliseconds")
            rng = {"high": None if pick is None else str(pick.get("high")),
                   "low": None if pick is None else str(pick.get("low"))}
            self._put(ticker, state=SENDING, side=side, ticket_id=req["ticket_id"], order_id=None, origin="auto",
                      kind="break", range=rng, sent_at=sent_at, flips=int(rec.get("flips") or 0),
                      sent={"ticket_id": req["ticket_id"], "trigger": req["trigger"], "limit": req["limit"],
                            "stop": req["stop"], "target": req.get("target_price"), "shares": shares},
                      target=req.get("target_price"),
                      text=f"Sending the {side.lower()} break entry (armed plan).")
        log("send_start", side=side.lower(), trigger=req["trigger"], limit=req["limit"], stop=req["stop"],
            target=req.get("target_price"), shares=shares, plan_shares=int(o["shares"]), card_shares=card,
            size=plan_size.switch_name(stage), size_why=size_why, ticket_id=req["ticket_id"])
        logging.getLogger("companion.plan_auto").warning(
            "ARMED PLAN %s %s break: trigger %s limit %s stop %s, %s sh", side, ticker, req["trigger"],
            req["limit"], req["stop"], shares)
        r = self._send(ticker, side, req)
        log("send_answer", ok=bool(r.get("ok")), status=r.get("status"), order_id=r.get("order_id"),
            ticket_id=req["ticket_id"])
        if self.trader.store.get_ticket(req["ticket_id"]) is None:
            # Trader.submit refused before recording the intent: no request left (CONTRIBUTING rule 4).
            again = str(r.get("error") or "").startswith("Another submission is in progress")
            with self._lock:
                recs = self._load()
                if again:
                    recs.pop(ticker, None)       # Trader's lock was busy (a click): the row is as before
                    self._save(recs)
            return {**r, "not_sent": True, "again": again, "busy": again}
        return r

    def _auto_shares(self, view: Optional[Mapping], ticker: str, side: str, o: Mapping,
                     stage: Any) -> tuple[int, Optional[int], str]:
        """(shares to send, the card's shares or None, why) for an armed send at `stage`.

        1 share: min(o's shares, BREAK_MAX_SHARES), as before. Above it (Ash's pick "Full for clicks
        and Arm", project thread, 2026-11-19 22:05:02 UTC): the stage of the smaller of the card's
        shares (the row Ash sees, fitted to the account, opening_plan/fit.py) and o's shares (risk per
        pick over the final range's risk per share), inside the ticket's limits (plan_size.shares). A
        card with no shares for this side (no row, or no account reading) sends 1 share and says so:
        the plan never sizes above what the page showed."""
        plan_n = int(o["shares"])
        one = min(plan_n, break_entry.BREAK_MAX_SHARES)
        try:
            stage = plan_size.parse_stage(stage)
        except ValueError:
            return one, None, "the size stage is not readable: 1 share"
        if stage == plan_size.ONE_SHARE:
            return one, None, ""
        row = self._find_row(view or {}, ticker)
        s = row.get(side.lower()) if row is not None else None
        card = s.get("shares") if isinstance(s, Mapping) else None
        if isinstance(card, bool) or not isinstance(card, int) or card < 0:
            return one, None, "the card shows no shares for this side: 1 share"
        n, why = plan_size.shares(min(plan_n, card), stage, price=o["trigger"])
        return n, card, why

    def cancel_auto(self, ticker: str, why: str = "", log: Optional[Callable[..., None]] = None,
                    log_fields: Optional[Mapping] = None) -> dict:
        """Cancel's twin for the armed plan: only the plan's own resting entry, through
        Trader.cancel_entry (which reads it back until Schwab says CANCELED with nothing filled).
        `not_sent` when nothing reached Schwab, with `busy` when Trader's lock was the reason.
        `why` goes on the row; `log_fields` (with its own `why`), when given, is what the plan's
        cancel_start line keeps in its place (brief 30: the side rule's words can name the user's
        own shares, so the log gets its code and the side)."""
        ticker = str(ticker or "").upper().strip()
        log = log or (lambda event, **kw: None)
        if self.demo:
            return self._refuse(ticker, "Demo mode: no orders and no Schwab calls.", not_sent=True)
        if self.trader_busy():
            return self._refuse(ticker, TRADER_BUSY, not_sent=True, busy=True)
        if not self._orders_fresh():
            # The plan acts on no old list, cancels included: a wait, tried on a later reading (N1).
            return self._refuse(ticker, ORDERS_OLD_AUTO_CANCEL, not_sent=True, again=True)
        with self._lock:
            try:
                rec = self._load().get(ticker) or {}
            except Exception as e:
                return self._refuse(ticker, f"Not cancelled: {e}."[:300], not_sent=True)
            oid = rec.get("order_id")
            if rec.get("origin") != "auto" or rec.get("state") != SENT or not oid:
                return self._refuse(ticker, "No resting entry of the armed plan on this row.", not_sent=True)
        log("cancel_start", order_id=oid, **(dict(log_fields) if log_fields else {"why": why}))
        try:
            r = self.trader.cancel_entry(int(oid))
        except Exception as e:
            r = {"ok": False, "error": f"Cancel failed: {e}"[:300]}
        log("cancel_answer", ok=bool(r.get("ok")), status=r.get("status"), order_id=oid)
        if not r.get("ok") and str(r.get("error") or "").startswith("Another order action is in progress"):
            return {**r, "ticker": ticker, "not_sent": True, "busy": True}
        if r.get("ok"):
            with self._lock:
                self._put(ticker, state=NONE, order_id=None,
                          text=f"Cancelled by the armed plan, nothing filled{': ' + why if why else ''}.")
        return {**r, "ticker": ticker}

    def beside_auto(self, ticker: str) -> tuple[str, str, str]:
        """Brief 30: brief 25's side rule (plan_side.manual_refusal) for the armed plan's OWN resting
        entry on this row, on that entry's side: (code, text, side). OK when the row is not the plan's
        resting entry, or the user is on the same side or not in the name; OTHER_SIDE when the user
        trades the other side of the name; NOT_CLEAR when it cannot tell (an old order list or
        account read, both sides, an order that is not a plain buy or sell, a rule that raises: its
        traceback goes to the server log, as _swap_side and _chase_beside). The poller's last reads
        only: no Schwab call, no Edge Scanner call. Every order the plan placed on the name today is
        the plan's (auto_order_ids, with the entry's tree and its Add stop stops), never the user's."""
        ticker = str(ticker or "").upper().strip()
        orders = self._orders()
        fresh = self._orders_fresh()
        with self._lock:
            rec = dict(self._load().get(ticker) or {})
        side = str(rec.get("side") or "")
        if rec.get("origin") != "auto" or rec.get("state") != SENT or not rec.get("order_id"):
            return plan_side.OK, "", side
        positions, pfresh = self._positions_read()
        try:
            ps = plan_side.plan_shares(rec, orders)
            if ps.state == plan_side.UNCLEAR:
                # Accepted, and the poller's list does not show it yet (its own code and calm words,
                # review 1), or shows no fill count: the plan can't tell its shares from the user's,
                # so it cancels nothing on this read.
                return plan_side.NOT_CLEAR, (ps.text if ps.listed else plan_side.ENTRY_NOT_LISTED), side
            earlier = list(rec.get("auto_order_ids") or []) + list(rec.get("plan_stop_ids") or [])
            ids = set(ps.ids) | plan_side.plan_ids(rec.get("order_id"), orders, earlier)
            code, text = plan_side.manual_refusal(ticker, side, positions, orders, pfresh, fresh, ids, ps.held)
        except Exception as e:                       # when unsure, cancel nothing (CONTRIBUTING rule 4)
            _log.exception("armed plan: the side rule failed for %s's resting entry", ticker)
            return plan_side.NOT_CLEAR, f"Could not read your {ticker} position and orders ({e}).", side
        return code, text, side

    def red_auto(self, ticker: str, text: str) -> None:
        """The armed plan turns a row red for the day (an unconfirmed cancel, the tape and the row
        disagreeing). Its entry's Cancel works as on any red row."""
        ticker = str(ticker or "").upper().strip()
        with self._lock:
            if (self._load().get(ticker) or {}).get("origin") != "auto":
                return                                   # a click took the row: the plan leaves it
            self._put(ticker, state=RED, text=text,
                      red_why=f"{ticker}: the armed plan stopped on this row. Use the ticket or thinkorswim for it today.")

    @staticmethod
    def _order_numbers(o: Mapping) -> dict:
        """A break entry's own prices as Schwab lists it: trigger (stopPrice), limit (price), stop
        (the attached STOP child's stopPrice). Missing values are None."""
        def find_stop(node):
            for ch in node.get("childOrderStrategies") or []:
                if ch.get("orderType") == "STOP" and ch.get("stopPrice") is not None:
                    return ch.get("stopPrice")
                hit = find_stop(ch)
                if hit is not None:
                    return hit
            return None
        return {"trigger": o.get("stopPrice"), "limit": o.get("price"), "stop": find_stop(o)}

    def auto_entry(self, ticker: str, recs: Mapping, orders: list[dict]) -> dict:
        """The pick's real entry for the engine (engine.py "entry"): none, working, filled, ended,
        unclear; and for the executor, hand (a click's entry: the plan leaves it), busy and red."""
        rec = recs.get(ticker) or {}
        if not rec:
            return {"state": "none"}
        base = {"origin": rec.get("origin"), "kind": rec.get("kind") or "break", "side": str(rec.get("side") or "").lower(),
                "order_id": rec.get("order_id"), "flips": int(rec.get("flips") or 0),
                "relevels": int(rec.get("relevels") or 0), "sent_at": rec.get("sent_at"),
                "wait_from": rec.get("wait_from"), "high": (rec.get("range") or {}).get("high"),
                "low": (rec.get("range") or {}).get("low"), "text": rec.get("text") or ""}
        if rec.get("origin") != "auto":
            return {**base, "state": "hand"}
        state = rec.get("state")
        if state in BUSY:
            return {**base, "state": "busy"}
        if state == UNKNOWN:
            return {**base, "state": "unclear"}
        if state == RED:
            return {**base, "state": "red"}
        if state != SENT:
            return {**base, "state": "ended"}
        sent = rec.get("sent") or {}
        nums = ({k: sent.get(k) for k in ("trigger", "limit", "stop")}
                if sent.get("ticket_id") == rec.get("ticket_id") else {})
        o = self._order(rec, orders)
        if o is None or self._acknowledging(o, rec):
            # Accepted with an order id; the poller's list does not show it yet, or shows it as not
            # yet acknowledged within ACK_WAIT_S of the send.
            return {**base, **nums, "shares": sent.get("shares"), "state": "working" if nums else "busy"}
        d = self._describe(o)
        if d["filled"] is None:
            return {**base, "state": "unclear"}
        if d["filled"] > 0 or d["order_status"] == "FILLED":
            return {**base, "state": "filled", "filled": d["filled"]}
        if d["ended"]:
            return {**base, "state": "ended"}
        if not d["resting"]:
            return {**base, "state": "unclear"}
        got = {k: v for k, v in self._order_numbers(o).items() if v is not None}
        return {**base, **nums, **got, "shares": sent.get("shares"), "state": "working"}

    def _acknowledging(self, o: Mapping, rec: Mapping) -> bool:
        """The plan's own order, nothing filled, in ACKNOWLEDGING at most ACK_WAIT_S after its send."""
        if o.get("status") not in ACKNOWLEDGING or _num(o.get("filledQuantity")) != 0:
            return False
        try:
            sent_at = datetime.fromisoformat(str(rec.get("sent_at")))
            return 0 <= (self._now() - sent_at).total_seconds() <= ACK_WAIT_S
        except (TypeError, ValueError):
            return False                   # no send time: when unsure, unclear

    def records(self) -> dict:
        """Today's row records (a copy), after the UNKNOWN rows follow their tickets."""
        with self._lock:
            recs = self._load()
            self._settle(recs)
            return json.loads(json.dumps(recs))

    # ---- Step 7: the armed plan's flip and re-level (brief 17) -------------------------------

    def _swap_refusal(self, ticker: str, side: str, kind: str, rec: Mapping, entry: Mapping,
                      orders: list[dict], blocked: Optional[set], fresh: bool, limit: int) -> str:
        """Why the armed plan may not cancel this row's entry to place `side` now, or ""."""
        what = "flip" if kind == "flip" else "re-level"
        if entry["state"] in BUSY:
            return f"{ticker}: the last action is still running."
        if rec.get("origin") != "auto":
            # A click takes the row for the day (architect's ruling, 2026-11-13 16:17 UTC); a row
            # with no origin is not the plan's either (when unsure, refuse).
            return CLICK_TAKES_ROW
        if entry["state"] == RED:
            return rec.get("red_why") or f"{ticker} stopped after a flip today. Use the ticket or thinkorswim for it."
        if entry["state"] == UNKNOWN:
            return f"{ticker}: the last entry's outcome is not confirmed. Check thinkorswim, then press Resolve."
        if not fresh:
            return ORDERS_OLD
        if entry["state"] != SENT or not entry["resting"]:
            return f"{ticker} has no resting, unfilled entry to {what}."
        if rec.get("kind") == "chase":
            return f"{ticker}'s entry was chased: a chased entry is never flipped or re-levelled (brief 18)."
        old = rec.get("side")
        if old not in OTHER or side != (OTHER[old] if kind == "flip" else old):
            return f"{ticker}: a {what} of the {str(old).lower()} entry can't place {side.lower()}."
        used = int(rec.get("flips" if kind == "flip" else "relevels") or 0)
        if used >= limit:
            return (f"{ticker}: {used} of {limit} flips used today (automatic.max_flips in playbook.json)."
                    if kind == "flip" else
                    f"{ticker}: {used} of {limit} re-levels used today (armed.relevels_per_pick in playbook.json).")
        return self._swap_send_refusal(ticker, blocked)

    def _swap_send_refusal(self, ticker: str, blocked: Optional[set]) -> str:
        """The click's send rules that are not about Step 2's row (the tape's own tests replace
        those, brief 16 item 5) or about the user's own trades on the name (_swap_side, brief 25):
        ARM, regular hours, an unclear order, a name Schwab takes no online opening order for."""
        why = self._schwab_block(ticker)
        if why:
            return why
        if not self._armed():
            return "ARM is off on the dashboard."
        if not self._market_open():
            return "The market is closed."
        if blocked is None:
            return "An earlier order's outcome is not confirmed. Check thinkorswim, then press Resolve on the dashboard."
        if ticker in blocked:
            return f"An earlier {ticker} order's outcome is not confirmed. Check thinkorswim, then press Resolve."
        return ""

    def _swap_side(self, ticker: str, side: str, rec: Mapping, orders: list[dict], fresh: bool) -> tuple[str, str]:
        """Brief 25's side rule for the NEW side of the armed plan's flip or re-level: (code, text)
        from plan_side.manual_refusal, code OK, OTHER_SIDE or NOT_CLEAR. The row's own entry, its
        stop and the order a confirmed cancel ended are the plan's (plan_side.plan_shares), never
        the user's. Asked twice, before the cancel and again under the lock just before the send
        (architect, 2026-11-13 21:31 UTC). Same side as the user, or not in the name: OK."""
        positions, pfresh = self._positions_read()
        try:
            ps = plan_side.plan_shares(rec, orders)
            return plan_side.manual_refusal(ticker, side, positions, orders, pfresh, fresh, ps.ids, ps.held)
        except Exception as e:                    # when unsure, refuse (CONTRIBUTING rule 4)
            _log.exception("armed plan: the side rule failed for %s", ticker)
            return plan_side.NOT_CLEAR, f"Could not read your {ticker} position and orders ({e}). Nothing was sent."[:300]

    def _paused(self) -> bool:
        """The app's 429 pause (the poller sets Trader.cooldown_left)."""
        try:
            left = self.trader.cooldown_left() if self.trader.cooldown_left else 0
            return bool(left and left > 0)
        except Exception:
            return False

    def flip_auto(self, ticker: str, side: str, o: Mapping, kind: str = "flip", limit: int = 0,
                  rng: Optional[Mapping] = None,
                  recheck: Callable[[], tuple[str, str]] = lambda: ("", ""),
                  may_cancel: Callable[[int], bool] = lambda order_id: True,
                  log: Optional[Callable[..., None]] = None, times: Optional[dict] = None,
                  view: Optional[Mapping] = None,
                  wait: Callable[..., str] = lambda reason="busy": (
                      "another order action holds Trader's lock" if reason == "busy" else
                      "Schwab's order list is old" if reason == "orders_old" else
                      "your side of the name is not clear")) -> dict:
        """Flip's twin for the armed plan (Step 7, brief 17 item 2), and the re-level (item 4).

        kind "flip" cancels the row's resting entry and places the other side; "relevel" places
        the same side again from a new range. `o` is the new entry from the tape's range
        (engine.order_for: trigger, stop, cap, shares; shares capped by BREAK_MAX_SHARES), `rng`
        that range ({"high", "low"}), `limit` the flips (automatic.max_flips) or re-levels
        (armed.relevels_per_pick) allowed. Flips share one count per row per day with the click's Flip.

        `may_cancel(order_id)` is asked once, just before the claim: the plan's one automatic
        cancel attempt per order id (architect's ruling, 2026-11-13 15:47 UTC, brief 14). The
        cancel goes through Trader.cancel_entry, which reads the order back until Schwab says
        CANCELED with nothing filled. Only then `recheck()` runs, with no lock held (it may read the
        tape and reserve the send's bounds): ("", "") to go on, or (why, code) with code
        "disarmed", "watch" (the fast watch ended during the cancel), "traded" or another word
        ("held" is the desk's own, from Flat all's hold). Then the click's checks run again on a fresh order
        list, Step 2's final row in `view` must agree with the tape (as place_auto; None or {} means no
        row check, and the desk never asks Edge Scanner here), and Trader.submit sends.

        Trader's lock busy (another order action, architect's review 1 of Step 6, must 1): before the
        claim, the answer is `busy` with no record written and no line logged, and nothing reached
        Schwab. After the confirmed cancel, the row says the plan places the other side when the
        action ends, and `wait("busy")` runs once per tick while the lock stays busy: "" to look again,
        or why to stop (the row then says the cancel went through and nothing rests). When the lock is
        free, recheck() and the checks run again before the send.

        Schwab's order list old (ORDERS_OLD; architect's notes on the live test, 2026-11-13 20:12 UTC,
        N1: the poller holds itself to 70 calls a minute with the order calls counted in it, so the
        list can be 10 to 16 s late). Nothing is ever sent on an old list, and an old list is a wait,
        never an end. Before the claim the answer is `again` with code "orders_old", no record
        written and no line logged, and the next reading decides again. After the confirmed cancel
        the flip waits as for the lock, `wait("orders_old")` once per tick, with one row line; when
        the list is fresh, recheck() and the checks run again before the send.

        The user's own trades on the name (brief 25, companion/plan_side.py; architect, 2026-11-13
        21:31 UTC): _swap_side asks plan_side.manual_refusal about the NEW side twice, before the
        cancel and again under the lock just before the send. Same side as the user, or not in the
        name: it goes. Before the cancel nothing is written, no line is logged and `may_cancel` is
        not asked, so the order keeps its one automatic cancel: the other side answers code
        "other_side" (the entry stays); a side that is not clear answers `again` with code
        "not_clear" and `this_name` (only this pick waits, as Step 6's WAIT_NAME), or code
        "positions_old" when Schwab's positions are old (every pick waits), and the next reading
        decides again. After the confirmed cancel the other side places nothing and the row says
        why (code "other_side"); a side that is not clear is a wait as for an old list,
        `wait("not_clear")` once per tick, until it is clear, the plan is disarmed or the fast
        watch ends.

        Flat all's hold (`held()`, Step 9): first of all, before the cancel, the answer is `held` with
        no record written and no line logged. After the confirmed cancel it is checked on each pass,
        before the busy wait, and again under the lock just before the send: nothing is placed and
        the row says "Cancelled by the armed plan, nothing rests." with the hold's reason.

        Returns {"ok", "ticker", "side", "kind", "stage", "code", "error", "red", "unclear",
        "throttled", "filled", "again", "busy", "this_name", "cancel_not_sent", "not_sent", "cancel",
        "send", "cancelled_order_id", "times"}.
        stage: "refused" (nothing reached Schwab), "cancel" (the cancel did not confirm: the row is
        red), "recheck" (cancelled, nothing placed), "send" (Trader.submit answered, in "send";
        `not_sent` when it refused before any request left). `cancelled_order_id` is the order the
        confirmed cancel ended, and None until Schwab has said CANCELED with nothing filled."""
        ticker, side = str(ticker or "").upper().strip(), str(side or "").upper().strip()
        times = dict(times or {})
        out = {"ok": False, "ticker": ticker, "side": side, "kind": kind, "stage": "refused", "code": "",
               "error": "", "red": False, "unclear": False, "throttled": False, "filled": False,
               "again": False, "busy": False, "this_name": False, "cancel_not_sent": False, "not_sent": False,
               "cancel": None, "send": None, "cancelled_order_id": None, "times": times, "log_fields": None}

        def side_fields(code: str, why: str = "") -> dict:
            # What the plan's log keeps of the side rule's answer, as Step 6's place_auto (8f6b68c): the
            # code and the new side, never plan_side's words (they can name the user's own shares).
            return {"why": why or f"the side rule said {code}", "side_rule": code, "side": side.lower()}

        def done(**kw) -> dict:
            out.update(kw)
            if log is not None:
                try:
                    # The lane's log names the ticker itself; no order body goes in (brief 14 rule 9).
                    # With `log_fields`, its `why` goes in place of `error`: the side rule's words can name
                    # the user's own shares (architect, 2026-11-13 21:59 and 22:55 UTC).
                    fields = {k: v for k, v in out.items() if k not in ("ticker", "cancel", "send", "log_fields")}
                    lf = out.get("log_fields")
                    if lf:
                        fields.update(error=lf["why"], side_rule=lf.get("side_rule"))
                    log(f"{kind}_auto", **fields,
                        cancel_status=(out["cancel"] or {}).get("status"),
                        send_status=(out["send"] or {}).get("status"),
                        new_order_id=(out["send"] or {}).get("order_id"))
                except Exception:
                    _log.exception("could not log the armed plan's %s", kind)
            return out

        def stamp(name: str) -> None:
            times[name] = self._now().isoformat(timespec="milliseconds")

        if self.demo:
            return done(error="Demo mode: no orders and no Schwab calls.")
        if side not in OTHER or kind not in ("flip", "relevel"):
            return done(error="A flip or re-level needs a side and a kind.")
        what = "flip" if kind == "flip" else "re-level"
        count = "flips" if kind == "flip" else "relevels"
        held = self.held()
        if held:
            # Flat all is running (Step 9's hold, companion/plan_flat.py): no new entry, so no cancel
            # that would need one. First, before the cancel, with no record written and no line
            # logged (architect, 2026-11-13 17:42 UTC, after Step 9 merged).
            out.update(code="held", error=held)
            return out
        if self.trader_busy():
            # Another order action holds Trader's lock: nothing would reach Schwab. Before the claim,
            # so no record is written and removed and no line is logged on each try; the plan waits a
            # tick (architect's review 1 of Step 6, 2026-11-13 16:45 UTC, must 1).
            out.update(code="busy", error=TRADER_BUSY, again=True, busy=True, cancel_not_sent=True)
            return out
        orders = self._orders()
        fresh = self._orders_fresh()
        with self._lock:
            try:
                recs = self._load()
                self._settle(recs)
                blocked = self._blocked_names()
            except Exception as e:
                return done(error=f"Not done: {e}."[:300])
            rec = recs.get(ticker) or {}
            entry = self._entry_state(rec, orders)
            why = self._swap_refusal(ticker, side, kind, rec, entry, orders, blocked, fresh, limit)
            if why == ORDERS_OLD:
                # An old list is a wait (architect's notes on the live test, 2026-11-13 20:12 UTC, N1):
                # nothing reached Schwab and nothing is written. No line per try either, since it can
                # last 15 s while the poller waits under its 70 calls a minute; the lane says it once
                # and the next reading decides again.
                out.update(code="orders_old", error=why, again=True)
                return out
            if why:
                return done(error=why, again=entry["state"] in BUSY)
            # Brief 25: the user's own trades on the name, for the NEW side (architect, 2026-11-13
            # 21:31 UTC). Before may_cancel, so a refusal keeps the order's one automatic cancel; no
            # record written and no line logged (it can last minutes), the lane says it once.
            s_code, s_text = self._swap_side(ticker, side, rec, orders, fresh)
            if s_code != plan_side.OK:
                # Step 6's wait words (2ca2073): an old read is a wait of every pick (WAIT_ALL), a side
                # that is not clear on this name a wait of this pick only (`this_name`, WAIT_NAME).
                word = {ORDERS_OLD: "orders_old", plan_side.POSITIONS_OLD: "positions_old"}.get(s_text, "not_clear")
                out.update(code="other_side" if s_code == plan_side.OTHER_SIDE else word, error=s_text,
                           again=s_code == plan_side.NOT_CLEAR,
                           this_name=s_code == plan_side.NOT_CLEAR and word == "not_clear",
                           log_fields=None if word != "not_clear" else side_fields(s_code))
                return out
            try:
                shares = min(int(o["shares"]), break_entry.BREAK_MAX_SHARES)
                if shares < 1:
                    raise ValueError("0 shares at this risk")
                req = break_entry.build_request(ticker, side, o["trigger"], o["stop"], shares, cap=o["cap"])
            except (KeyError, TypeError, ValueError) as e:
                return done(error=f"Could not build the {side.lower()} order: {e}")
            old, oid = rec["side"], int(rec["order_id"])
            used = int(rec.get(count) or 0)
            if not may_cancel(oid):
                return done(error=f"The armed plan already tried to cancel {ticker}'s order {oid} once. "
                                  "It stays as it is; its Cancel button works.")
            # Counted from the claim, as the click's Flip: a flip that stops half-way still used one.
            # The id it cancels stays the plan's (auto_order_ids, brief 30 review 1): the poller's list
            # can show it working for up to 5 s after the new entry, on the other side.
            self._put(ticker, state=FLIPPING, **{count: used + 1}, **self._auto_ids(ticker, oid),
                      text=f"The armed plan is {'flipping to ' + side.lower() if kind == 'flip' else 're-levelling'}: "
                           f"cancelling the {old.lower()} entry.")
        _log.warning("OPENING PLAN armed %s %s: cancel %s entry %s, then %s", what, ticker, old, oid, side)
        stamp("cancel_start")
        try:
            c = self.trader.cancel_entry(oid)
        except Exception as e:
            c = {"ok": False, "error": f"Cancel failed: {e}"[:300]}
        stamp("cancel_answered")
        out["cancel"] = c
        if not c.get("ok"):
            err = str(c.get("error") or c.get("status") or "no answer")
            with self._lock:
                if err.startswith("Another order action is in progress"):
                    # Refused before any request (Trader's own lock, taken after trader_busy() looked):
                    # nothing changed at Schwab. Busy like the check above, so no log line either.
                    self._put(ticker, state=SENT, **{count: used}, text="")
                    out.update(code="busy", error=TRADER_BUSY, again=True, busy=True, cancel_not_sent=True,
                               cancel=c)
                    return out
                filled = "filled before the cancel" in err
                throttled = "HTTP 429" in err or self._paused()
                # Nothing sent ("Could not read the order", "Not cancelled:") or a fill: clear
                # answers. Anything else may or may not have cancelled at Schwab: unclear.
                clear = filled or err.startswith("Could not read the order") or err.startswith("Not cancelled:")
                text = (f"The armed plan's {what} stopped: {err.rstrip('.')}. Nothing new was placed. Check the "
                        f"{ticker} order and position in thinkorswim.")
                self._put(ticker, state=RED, text=text, red_why=None)
            return done(stage="cancel", error=text, red=True, filled=filled, throttled=throttled,
                        unclear=throttled or not clear)
        stamp("cancel_confirmed")
        # The id the confirmed cancel ended. A chase handed this flip (Step 8) skips only that id in
        # its check for other working orders on the name (architect's Step 8 review, 17:07 UTC).
        out["cancelled_order_id"] = oid
        # Confirmed: Schwab says CANCELED with nothing filled; nothing rests. The send half may meet
        # Trader's lock held by another order action (a click, a Flat all): Trader would refuse the
        # send. Then the flip waits for it here, one `wait()` (a tick) at a time, with one row line
        # and no record write or log line per try, and checks everything again when it is free
        # (architect's review 1 of Step 6, 2026-11-13 16:45 UTC, must 1). There is no state to resume
        # on a later step: the executor treats a FLIPPING row as ended.
        waiting = ""
        mine = {"order_id": oid, "side": old}     # the plan's ids on the name: the ended entry and its stop
        side_wait = ""                            # the lock's side check said "not clear": wait first
        while True:
            held = self.held()
            # What the send waits for, if anything: Trader's lock, then a fresh order list (N1), then
            # which side the user is on (brief 25).
            pause = "" if held else "busy" if self.trader_busy() else "" if self._orders_fresh() else "orders_old"
            s_code, s_text = plan_side.OK, ""
            if not held and not pause:
                s_code, s_text = ((plan_side.NOT_CLEAR, side_wait) if side_wait else
                                  self._swap_side(ticker, side, mine, self._orders(), True))
                side_wait = ""
                if s_code == plan_side.NOT_CLEAR:
                    pause = "not_clear"
            if held:
                # Flat all started during the cancel: nothing new goes while it runs, and the batch
                # disarms the plan first (Step 6's before_batch). Checked before the busy wait, since
                # the batch's own cancels hold Trader's lock (architect, 17:42 UTC).
                why, code = held, "held"
            elif pause:
                if waiting != pause:
                    waiting = pause
                    stamp(f"{pause}_from")
                    text = (f"The armed plan cancelled the {old.lower()} entry. It places the {side.lower()} "
                            + ("when the order action in progress ends." if pause == "busy" else
                               "when Schwab's order list is fresh again." if pause == "orders_old" else
                               f"once it can tell which side you trade {ticker} on: {s_text}"))
                    with self._lock:
                        now_rec = self._load().get(ticker) or {}
                        if now_rec.get("origin") == "auto" and now_rec.get("state") == FLIPPING:
                            self._put(ticker, text=text)
                try:
                    why = wait(pause)
                except Exception as e:                # a bug in the caller: stop waiting, place nothing
                    _log.exception("armed plan wait failed")
                    why = (f"the wait for the order action failed ({e})" if pause == "busy" else
                           f"the wait for a fresh order list failed ({e})" if pause == "orders_old" else
                           f"the wait for your side of {ticker} failed ({e})")
                if not why:
                    continue
                code = pause
            elif s_code == plan_side.OTHER_SIDE:
                # The user took the other side of the name during the cancel: no send (brief 25).
                why, code = s_text, "other_side"
            else:
                if waiting:
                    stamp(f"{waiting}_until")
                    waiting = ""
                try:
                    why, code = recheck()
                except Exception as e:                    # a bug in the caller: never place on it
                    _log.exception("armed plan recheck failed")
                    why, code = f"the check before placing failed ({e})", "error"
            stamp("recheck_done")
            orders = self._orders()
            fresh = self._orders_fresh()
            # Step 2's row from the view the executor took at the start of the step, from the feed's last
            # answer: the worker never asks Edge Scanner (architect's review 1 of Step 6, must 2). None or
            # {} means no row check, as in place_auto.
            with self._lock:
                now_rec = self._load().get(ticker) or {}
                if now_rec.get("origin") != "auto" or now_rec.get("state") != FLIPPING:
                    # A click took the row between the cancel and here (architect's ruling, 2026-11-13
                    # 16:17 UTC: a click takes the row for the day), or the row changed some other way.
                    # Nothing is placed and nothing of that record is touched.
                    why = (f"a click took the {ticker} row" if now_rec.get("origin") != "auto"
                           else f"the {ticker} row changed during the cancel (now {now_rec.get('state') or 'NONE'})")
                    return done(stage="recheck", code="click" if now_rec.get("origin") != "auto" else "row",
                                error=f"cancelled by the armed plan; {why}, so the plan placed nothing and leaves it")
                if not why:
                    held = self.held()                    # a batch that started during the recheck
                    if held:
                        why, code = held, "held"
                if not why and not fresh:
                    # The list went old after the look at the top (N1): nothing is sent on it. Back to
                    # the top, which waits for a fresh one a tick at a time (the lock is let go here).
                    continue
                if not why:
                    # Brief 25 again, on this list, just before the send: the user may have traded the
                    # name during the recheck. Not clear: back to the top, which waits a tick first.
                    s_code, s_text = self._swap_side(ticker, side, mine, orders, fresh)
                    if s_code == plan_side.NOT_CLEAR:
                        side_wait = s_text
                        continue
                    if s_code == plan_side.OTHER_SIDE:
                        why, code = s_text, "other_side"
                if not why:
                    try:
                        blocked = self._blocked_names()
                    except Exception:
                        blocked = None                    # refuses: "not confirmed"
                    why = self._swap_send_refusal(ticker, blocked)
                    code = "refused" if why else ""
                if not why:
                    red = self._row_disagrees(view, ticker, side, o)
                    if red:
                        text = f"Cancelled the {old.lower()} entry by the armed plan. {red}"
                        self._put(ticker, state=RED, order_id=None, text=text,
                                  red_why=f"{ticker}: the tape and the plan row disagree. Use the ticket or "
                                          "thinkorswim for it today.")
                        return done(stage="recheck", code="disagree", error=text, red=True)
                if why:
                    text = (f"Cancelled by the armed plan, nothing rests: {why}." if code == "disarmed" else
                            f"Cancelled by the armed plan, nothing rests. {why}" if code == "held" else
                            f"Cancelled the {old.lower()} entry by the armed plan; {why}, so nothing rests."
                            if code in ("traded", "busy", "watch", "orders_old", "not_clear") else
                            f"Cancelled the {old.lower()} entry by the armed plan. Did not place the {side.lower()}: {why}")
                    self._put(ticker, state=NONE, order_id=None, text=text)
                    # The row (the page) and the answer's `error` keep the words; the plan's log and its
                    # leave line keep `log_fields` (architect, 2026-11-13 21:59 and 22:55 UTC).
                    lf = (side_fields("other_side", f"cancelled the {old.lower()} entry; the {side.lower()} was "
                                                    "not placed: the side rule said other_side")
                          if code == "other_side" else side_fields("not_clear", text) if code == "not_clear" else None)
                    return done(stage="recheck", code=code, error=text, log_fields=lf)
                stamp("send_start")
                self._put(ticker, state=SENDING, side=side, ticket_id=req["ticket_id"], order_id=None, origin="auto",
                          kind="break", range=dict(rng) if rng else rec.get("range"), sent_at=times["send_start"],
                          wait_from=None,
                          sent={"ticket_id": req["ticket_id"], "trigger": req["trigger"], "limit": req["limit"],
                                "stop": req["stop"], "shares": shares},
                          text=f"The armed plan cancelled the {old.lower()} entry; sending the {side.lower()} break entry.")
            _log.warning("OPENING PLAN armed %s %s %s break: trigger %s limit %s stop %s, %s sh", what, side, ticker,
                         req["trigger"], req["limit"], req["stop"], shares)
            # The same send_start and send_answer lines as place_auto: the executor's poller hold reads
            # the plan's last send from send_start (Step 6, 8f6b68c), so a flip's send inside the hold
            # moves its end, never past its latest end (architect, 2026-11-13 22:55 UTC).
            if log is not None:
                try:
                    log("send_start", side=side.lower(), kind=kind, trigger=req["trigger"], limit=req["limit"],
                        stop=req["stop"], shares=shares, plan_shares=int(o["shares"]), ticket_id=req["ticket_id"])
                except Exception:
                    _log.exception("could not log the armed plan's %s send", kind)
            r = self._send(ticker, side, req)
            stamp("answered")
            if log is not None:
                try:
                    log("send_answer", kind=kind, ok=bool(r.get("ok")), status=r.get("status"),
                        order_id=r.get("order_id"), ticket_id=req["ticket_id"])
                except Exception:
                    _log.exception("could not log the armed plan's %s answer", kind)
            not_sent = self.trader.store.get_ticket(req["ticket_id"]) is None
            if not_sent and str(r.get("error") or "").startswith("Another submission is in progress"):
                # Trader's lock was taken between trader_busy() and the send: no request left and no
                # ticket was recorded, so the same request may go later. Back to FLIPPING and wait.
                with self._lock:
                    now_rec = self._load().get(ticker) or {}
                    if now_rec.get("origin") == "auto" and now_rec.get("state") == NONE:
                        self._put(ticker, state=FLIPPING, order_id=None, text="")
                    # else a click took the row meanwhile: the check above returns without a send
                waiting = ""
                continue
            break
        with self._lock:
            if r.get("ok") and r.get("order_id"):
                text = (f"Flipped by the armed plan ({used + 1} of {limit})." if kind == "flip" else
                        f"Re-levelled by the armed plan: the range is now {(rng or {}).get('high')} / "
                        f"{(rng or {}).get('low')}.")
                # The row's own line (brief 17 item 6): kept for this order only, since _entry_state
                # shows Schwab's status as the text of a sent row.
                self._put(ticker, text=text, auto_note=text, auto_note_for=r.get("order_id"))
            elif (self._load().get(ticker) or {}).get("state") == NONE:
                self._put(ticker, text=f"Cancelled the {old.lower()} entry by the armed plan. The {side.lower()} "
                                       f"was not placed: {r.get('error') or r.get('status')}")
        return done(stage="send", ok=bool(r.get("ok") and r.get("order_id")), send=r, not_sent=not_sent,
                    error=r.get("error") or "")

    # ---- the armed plan's capped chase (Step 8, brief 18; companion/plan_auto/chase.py) --------

    def _chase_refusal(self, ticker: str, side: str, rec: Mapping, entry: Mapping, orders: list[dict],
                       blocked: Optional[set], fresh: bool, quote_tries: int,
                       cancelled_order_id: Any = None) -> tuple[str, str, str]:
        """Why the plan can't chase this row now, as _auto_refusal's (why, wait, side): ("", "", "")
        when it can; `wait` "" for a refusal (the plan leaves the pick), WAIT_ALL when no pick may go
        on this reading (an old order list or account read) and WAIT_NAME when only this name waits
        (the user's side on it is not clear); `side` is plan_side's code when the side rule answered,
        else "" (Step 6 d77a859: the log keeps the code, never the words). Like _auto_refusal, except
        that a row whose plan entry ended unfilled (a flip cancelled it, brief 17) may be chased, once.
        A hold comes first (Flat all's batch, Step 9; a hold that cannot be read refuses), as in
        _auto_refusal: the chase does not go through _send_refusal (architect, 2026-11-13 17:42 UTC).
        The user's own trades on the name: brief 25's rule B (_chase_beside), in place of "one entry
        per name" (architect, 2026-11-13 21:31 UTC, N3 of review 3 of PR #25)."""
        held = self.held()
        if held:
            return held, "", ""
        if rec and rec.get("origin") != "auto":
            return CLICK_TAKES_ROW, "", ""           # a click takes the row for the day (brief 14)
        state = entry["state"]
        if state in BUSY:
            return f"{ticker}: an action on this row is still running.", "", ""
        if state == RED:
            return rec.get("red_why") or f"{ticker} is stopped for today.", "", ""
        if state == UNKNOWN:
            return f"{ticker}: the last entry's outcome is not confirmed. Check thinkorswim, then press Resolve.", "", ""
        if state == SENT and not entry["done"]:
            return f"{ticker} already has an entry today (resting or filled).", "", ""
        if int(rec.get("chases") or 0) >= CHASES_PER_ROW:
            return f"{ticker} was already chased today (one chase per pick per day).", "", ""
        if self._chase_tries.get(self._key() + ticker, 0) >= quote_tries:
            return (f"{ticker}: the chase was refused at the send {quote_tries} times today "
                    "(armed.chase_quote_tries in playbook.json). The armed plan leaves it."), "", ""
        if not self._armed():
            return "ARM is off on the dashboard.", "", ""
        if not self._market_open():
            return "The market is closed.", "", ""
        why = self._schwab_block(ticker)
        if why:
            return why, "", ""                       # the plan leaves the pick for the day
        if not fresh:
            return ORDERS_OLD, WAIT_ALL, ""
        if blocked is None:
            return ("An earlier order's outcome is not confirmed. Check thinkorswim, then press Resolve on the "
                    "dashboard."), "", ""
        if ticker in blocked:
            return f"An earlier {ticker} order's outcome is not confirmed. Check thinkorswim, then press Resolve.", "", ""
        code, text = self._chase_beside(ticker, side, rec, orders, fresh, cancelled_order_id)
        if code == plan_side.OK:
            return "", "", ""
        if code == plan_side.OTHER_SIDE:
            return text, "", code
        return text, WAIT_ALL if text in (plan_side.ORDERS_OLD, plan_side.POSITIONS_OLD) else WAIT_NAME, code

    def _chase_beside(self, ticker: str, side: str, rec: Mapping, orders: list[dict], fresh: bool,
                      cancelled_order_id: Any = None) -> tuple[str, str]:
        """Brief 25 rule B before each chase order (companion/plan_side.py; Ash, project thread,
        2026-11-13 20:01:19 UTC, and Ash's card pick "Plan trades beside you", 20:04:42 UTC): the chase
        goes beside the user's own trades on the same side (OK), never on the other side
        (OTHER_SIDE: the pick is left), and waits while the side is not clear or the account read is
        old (NOT_CLEAR). The row's own entry and its tree are the plan's, never the user's. So is
        `cancelled_order_id`, the entry the plan's own flip cancelled, confirmed by Trader.cancel_entry
        (CANCELED, nothing filled): the poller's list, up to 5 s old, may still show it and its stop
        working (architect's review 1 of PR #25, 2026-11-13 17:08 UTC). When unsure, send nothing."""
        positions, pfresh = self._positions_read()
        try:
            ps = plan_side.plan_shares(rec, orders)
            ids = set(ps.ids)
            if cancelled_order_id is not None:
                ids |= plan_side.plan_ids(int(cancelled_order_id), orders)
            return plan_side.manual_refusal(ticker, side, positions, orders, pfresh, fresh, ids, ps.held)
        except Exception as e:                       # when unsure, refuse (CONTRIBUTING rule 4)
            # The server log tells a rule that raised from a side that is not clear, as Step 7's
            # _swap_side (architect's review 5 of PR #25, 2026-11-13 23:53 UTC); the plan's own log
            # line stays "the side rule said not_clear".
            _log.exception("armed plan: the chase's side rule failed for %s", ticker)
            return plan_side.NOT_CLEAR, f"Could not read your {ticker} position and orders ({e}). Nothing was sent."[:300]

    def chase_wait(self, ticker: str, side: str, cancelled_order_id: Any, why: str,
                   log_fields: Optional[Mapping] = None) -> None:
        """A chase Step 7's flip handed over could not go on its reading for a passing reason: it
        waits, and the plan offers the pick to the chase again on each later reading until the watch
        ends (companion/plan_auto/chase.py offers; architect's live test notes, N1 and N4). `why` is
        the page's words; `log_fields`, when given, is what the plan's log keeps in their place (the
        side rule's code and side, Step 6 d77a859)."""
        ticker = str(ticker or "").upper().strip()
        with self._lock:
            self._chase_waits[self._key() + ticker] = {"side": str(side or "").lower(),
                                                      "cancelled_order_id": cancelled_order_id, "why": str(why),
                                                      "log_fields": dict(log_fields) if log_fields else None}

    def chase_waits(self) -> dict:
        """Today's waiting chases, by ticker (a copy)."""
        key = self._key()
        with self._lock:
            return {k[len(key):]: dict(v) for k, v in self._chase_waits.items() if k.startswith(key)}

    def drop_chase_wait(self, ticker: str) -> None:
        ticker = str(ticker or "").upper().strip()
        with self._lock:
            self._chase_waits.pop(self._key() + ticker, None)

    def note_rejected(self, order_id: Any, through: bool) -> tuple[int, int]:
        """Count a plan entry Schwab rejected (once per order id): today's (all, already through)."""
        with self._lock:
            day = self._rejects.setdefault(self._key(), {})
            day[str(order_id)] = bool(through)
            return len(day), sum(1 for t in day.values() if t)

    def chase_retry_left(self, ticker: str, seconds: float) -> float:
        """Seconds before this row may read Schwab's quote for a chase again: after a try refused
        after the quote for a passing reason, `seconds` (playbook.json armed.chase_retry_seconds), so
        the armed.chase_quote_tries tries are not used up in about a second (architect's review 1 of
        PR #25, 2026-11-13 17:08 UTC). 0 when it may."""
        ticker = str(ticker or "").upper().strip()
        with self._lock:
            at = self._chase_tried_at.get(self._key() + ticker)
        if at is None:
            return 0.0
        return max(0.0, float(seconds) - (self._now() - at).total_seconds())

    def chase_auto(self, ticker: str, side: str, o: Mapping, *, quote_tries: int, pick: Optional[Mapping] = None,
                   view: Optional[Mapping] = None, log: Optional[Callable[..., None]] = None,
                   wait_s: Optional[float] = None, cancelled_order_id: Any = None) -> dict:
        """place_auto's twin for the chase: chase_entry's LIMIT at the cap with its stop attached.

        `o` is engine.order_for of the tape's final range (trigger, limit, stop, cap, shares); shares
        are capped by BREAK_MAX_SHARES. The record keeps origin "auto", kind "chase", the range,
        sent_at, wait_from (the send: the engine's pullback wait counts from it, engine._follow),
        wait_until (wait_from + wait_s, shown on the row), the chases used and `sent`.

        Answers Trader.submit's dict, plus `not_sent` when no request left. Then `again` says the
        reason passes (Trader's lock, an old quote, the price back inside the level, an old order
        list): the row is put back exactly as it was and the pick may try on a later reading, at most
        `quote_tries` times after a quote (playbook.json armed.chase_quote_tries). `busy` says
        Trader's lock was held (by a click): nothing was written or spent, and the worker waits a
        tick (review 1 of Step 6). `view` is the executor's cached view; None or {} skips the row
        check, never a GET. Otherwise the row keeps "Not sent" and the plan leaves
        it. `quoted` says Schwab's quote was read (one call). `cancelled_order_id`: after Step 7's
        flip, the entry its confirmed cancel ended (see _chase_beside). `this_name` with `again`:
        only this name waits, since the user's side on it is not clear (brief 25, N3), as
        place_auto's answer (Step 6). `side_rule` and `log_fields` on a side-rule refusal, as
        place_auto's (Step 6 d77a859): the log keeps `log_fields`, never `error`'s words."""
        ticker, side = str(ticker or "").upper().strip(), str(side or "").upper().strip()
        log = log or (lambda event, **kw: None)
        if self.demo:
            return self._refuse(ticker, "Demo mode: no orders and no Schwab calls.", not_sent=True)
        if side not in OTHER:
            return self._refuse(ticker, "Pick long or short.", not_sent=True)
        # Architect's review 1 of Step 6 (2026-11-13 16:45 UTC): a busy Trader lock is not an action.
        # Checked before any record or log line, so a click holding the lock costs the row nothing:
        # no SENDING record, no chase and no quote try used. A hint only: Trader.submit still refuses
        # on a race (below).
        # Flat all's hold before the lock: its batch may hold Trader's lock, and the reason is the
        # hold, not a click to wait for (architect, 2026-11-13 17:42 UTC). Checked again under the
        # desk's lock in _chase_refusal, for a batch that starts in between.
        held = self.held()
        if held:
            return self._refuse(ticker, held, not_sent=True, held=True)
        if self.trader_busy():
            return self._refuse(ticker, TRADER_BUSY, not_sent=True, busy=True, again=True)
        orders = self._orders()
        fresh = self._orders_fresh()
        # No fallback to self._view(): in the armed path that is Edge Scanner's picks GET (review 1,
        # must 2). The executor hands its cached view; None or {} means no row check (logged once
        # by the executor).
        with self._lock:
            try:
                recs = self._load()
                self._settle(recs)
                blocked = self._blocked_names()
            except Exception as e:
                return self._refuse(ticker, f"Not sent: {e}."[:300], not_sent=True)
            prior = json.loads(json.dumps(recs[ticker])) if ticker in recs else None
            rec = recs.get(ticker) or {}
            entry = self._entry_state(rec, orders)
            why, wait, side_rule = self._chase_refusal(ticker, side, rec, entry, orders, blocked, fresh,
                                                       int(quote_tries), cancelled_order_id=cancelled_order_id)
            if why:
                # A wait (an old order list or account read; the user's side on this name not clear,
                # `this_name`, N3) costs no Schwab call and no try, as place_auto's (Step 6).
                # `log_fields` as place_auto's (Step 6 d77a859; architect's review 4 of PR #25,
                # 2026-11-13 22:20 UTC): plan_side's words can name the shares the user holds by hand,
                # so the plan's log gets the side rule's code and the side. The page keeps the words.
                logged = None if not side_rule or why in (ORDERS_OLD, plan_side.POSITIONS_OLD) else \
                    {"why": f"the side rule said {side_rule}", "side_rule": side_rule, "side": side.lower()}
                return self._refuse(ticker, why, not_sent=True, again=bool(wait), this_name=wait == WAIT_NAME,
                                    side_rule=side_rule, log_fields=logged)
            shares = min(int(o["shares"]), break_entry.BREAK_MAX_SHARES)
            if shares < 1:
                return self._refuse(ticker, f"0 shares for the {side.lower()} side at this risk.", not_sent=True)
            red = self._row_disagrees(view, ticker, side, o)
            if red:
                self._put(ticker, state=RED, side=side, origin="auto", kind="chase", order_id=None,
                          text=red, red_why=f"{ticker}: the tape and the plan row disagree. Use the ticket or "
                                            "thinkorswim for it today.")
                return self._refuse(ticker, red, not_sent=True, red=True)
            try:
                req = chase_entry.build_request(ticker, side, o["trigger"], o["stop"], shares, o["cap"])
            except ValueError as e:
                return self._refuse(ticker, f"Could not build the chase: {e}", not_sent=True)
            now = self._now()
            sent_at = now.isoformat(timespec="milliseconds")
            wait_until = (now + timedelta(seconds=float(wait_s))).isoformat(timespec="milliseconds") if wait_s else None
            rng = {"high": None if pick is None else str(pick.get("high")),
                   "low": None if pick is None else str(pick.get("low"))}
            self._put(ticker, state=SENDING, side=side, ticket_id=req["ticket_id"], order_id=None, origin="auto",
                      kind="chase", range=rng, sent_at=sent_at, wait_from=sent_at, wait_until=wait_until,
                      chases=int(rec.get("chases") or 0) + 1, flips=int(rec.get("flips") or 0),
                      sent={"ticket_id": req["ticket_id"], "trigger": req["trigger"], "limit": req["limit"],
                            "stop": req["stop"], "shares": shares, "cap": req["cap"]},
                      text=f"Sending the {side.lower()} chase: limit {req['limit']}, cap {req['cap']} (armed plan).")
        # Step 6's send_start and send_answer lines with kind "chase", as Step 7's flip (715f048): the
        # executor's poller hold reads the plan's last send from send_start (Step 6, 8f6b68c), so a
        # chase inside the hold moves its end to 60 s after the send, never past its latest end
        # (architect, 2026-11-13 23:30 UTC).
        log("send_start", kind="chase", side=side.lower(), trigger=req["trigger"], cap=req["cap"], limit=req["limit"],
            stop=req["stop"], shares=shares, plan_shares=int(o["shares"]), ticket_id=req["ticket_id"],
            send_at=sent_at)
        logging.getLogger("companion.plan_auto").warning(
            "ARMED PLAN %s %s chase: trigger %s cap %s limit %s stop %s, %s sh", side, ticker, req["trigger"],
            req["cap"], req["limit"], req["stop"], shares)
        r = self._send(ticker, side, req)
        log("send_answer", kind="chase", ok=bool(r.get("ok")), status=r.get("status"), order_id=r.get("order_id"),
            ticket_id=req["ticket_id"], error=str(r.get("error") or "")[:300] or None,
            answer_at=self._now().isoformat(timespec="milliseconds"))
        if self.trader.store.get_ticket(req["ticket_id"]) is None:
            # Trader.submit refused before recording the intent: no request left (CONTRIBUTING rule 4).
            busy = str(r.get("error") or "").startswith(SUBMIT_BUSY)     # lost the race for Trader's lock
            again = bool(r.get("again")) or busy
            if again:
                with self._lock:
                    recs = self._load()
                    if prior is None:
                        recs.pop(ticker, None)
                    else:
                        recs[ticker] = prior
                    self._save(recs)
                    if r.get("quoted") and not busy:
                        k = self._key() + ticker
                        self._chase_tries[k] = self._chase_tries.get(k, 0) + 1
                        self._chase_tried_at[k] = self._now()
            return {**r, "not_sent": True, "again": again, "quoted": bool(r.get("quoted")), "busy": busy}
        return r

    @staticmethod
    def _chase_text(rec: Mapping, entry: Mapping) -> str:
        """The row's line for a chase of the armed plan (brief 18 item 6), "" for anything else."""
        # Only the plan's own chase: a click on the row takes it for the day (brief 14, architect's
        # ruling 2026-11-13 16:17 UTC), and its entry is then the click's, not "chased".
        if rec.get("origin") != "auto" or rec.get("kind") != "chase" or not rec.get("order_id"):
            return ""
        sent = rec.get("sent") or {}
        text = f"Chased by the armed plan: limit {sent.get('limit')}, cap {sent.get('cap')}."
        until = rec.get("wait_until")
        if entry.get("resting") and until:
            try:
                at = datetime.fromisoformat(str(until)).astimezone(ET)
                text += f" It waits for a pullback until {at:%H:%M:%S} ET, then the plan cancels it."
            except ValueError:
                pass
        return text


def register(app, trader, poller, guard, demo: bool = False, env: Mapping[str, str] = os.environ,
             now: Optional[Callable[[], datetime]] = None) -> bool:
    """Add the row buttons' endpoints when EDGE_TRADER_PLAN_BUTTONS=1, EDGE_TRADER_BREAK_ENTRY=1 and
    the Opening plan is on. Otherwise nothing is added: the routes answer 404 and the page shows no buttons.
    Returns True when they were added. In demo (with the flag on too) the rows show invented
    entries and every click is refused, like every other order action in demo."""
    view = getattr(app.state, "opening_plan_view", None)
    if view is None or not enabled(env):
        return False
    now = now or getattr(app.state, "opening_plan_now", None) or (lambda: datetime.now(timezone.utc))
    from . import plan_flat
    try:
        flips = max_flips()
        stage = plan_size.load_stage()
        if stage != plan_size.ONE_SHARE and not plan_flat.enabled(env):
            # Brief 19 Part C: no stage above 1 share without the partial-fill cover watch.
            raise ValueError(f"size.stage {plan_size.label(stage)} needs the cover watch "
                             f"({plan_flat.FLAT_FLAG}=1)")
    except Exception as e:
        # A bad playbook never stops Edge Trader: no buttons, and the log says why.
        log.error("opening plan buttons are off: %s", e)
        return False
    if demo:
        # Invented entries so the screen shows each state; every click is still refused.
        recs, orders = demo_entries(env)
        desk = PlanDesk(trader, view, lambda: orders, flips, now=now,
                        armed=lambda: True, market_open=lambda: True, demo=True, stage=stage,
                        replaced=getattr(app.state, "opening_plan_replaced", None),
                        positions=lambda: dict(plan_flat.DEMO_POSITIONS),
                        prices=plan_price.demo(now, env.get(plan_price.DEMO_ENV)))
        desk._mem = {desk._key(): recs}
    else:
        desk = PlanDesk(trader, view, poller._merged_orders, flips, now=now,
                        orders_fresh=lambda: poller._fresh("orders_today"), stage=stage,
                        blocks=getattr(app.state, "schwab_blocks", None),
                        replaced=getattr(app.state, "opening_plan_replaced", None),
                        positions=lambda: plan_side.account_positions(poller.account),
                        positions_fresh=lambda: poller._fresh("account"),
                        prices=held_prices(poller, trader, env))
        try:
            desk.recover()
        except Exception as e:
            # Records that don't read: every click refuses until they do (_load raises).
            log.error("opening plan: could not check the entry records at startup: %s", e)

    # Ash's size switch (plan_size.SWITCH): the saved choice replaces the playbook's stage. Full
    # only with the cover watch on, like any stage above 1 share.
    desk.full_ok = plan_flat.enabled(env)
    store = getattr(trader, "store", None)
    try:
        saved = (store.get_setting(plan_size.SWITCH_KEY) or "") if store is not None else ""
    except Exception as e:
        saved = ""
        log.error("opening plan: the size switch could not be read (%s); the playbook's stage stays", e)
    if saved in plan_size.SWITCH and (saved == "1_share" or desk.full_ok):
        desk.stage = plan_size.SWITCH[saved]
    elif saved:
        log.error("opening plan: size switch %r ignored; the playbook's stage %s stays", saved,
                  plan_size.label(desk.stage))

    async def body(request: Request) -> dict:
        guard(request)
        try:
            b = await request.json()
        except ValueError:
            raise HTTPException(400, "send JSON")
        if not isinstance(b, dict):
            raise HTTPException(400, "send a JSON object")
        return b

    # Plain worker threads: a click waits on Schwab, and the screen keeps updating meanwhile.
    @app.get("/api/opening-plan/entries")
    def opening_plan_entries():
        return JSONResponse(desk.state(), headers={"Cache-Control": "no-store"})

    @app.post("/api/opening-plan/place")
    async def opening_plan_place(request: Request):
        b = await body(request)
        return await run_in_threadpool(desk.place, b.get("ticker"), b.get("side"), b.get("expected"))

    @app.post("/api/opening-plan/cancel")
    async def opening_plan_cancel(request: Request):
        b = await body(request)
        return await run_in_threadpool(desk.cancel, b.get("ticker"))

    @app.post("/api/opening-plan/flip")
    async def opening_plan_flip(request: Request):
        b = await body(request)
        return await run_in_threadpool(desk.flip, b.get("ticker"), b.get("expected"))

    # The A1 page (Ash's go 2026-11-18 20:00:20 UTC): Place all 4, Chase, Take control.
    @app.post("/api/opening-plan/place-all")
    async def opening_plan_place_all(request: Request):
        b = await body(request)
        return await run_in_threadpool(desk.place_all, b.get("picks"))

    @app.post("/api/opening-plan/chase")
    async def opening_plan_chase(request: Request):
        b = await body(request)
        return await run_in_threadpool(desk.chase, b.get("ticker"), b.get("side"), b.get("expected"))

    @app.post("/api/opening-plan/take")
    async def opening_plan_take(request: Request):
        b = await body(request)
        return await run_in_threadpool(desk.take, b.get("ticker"), b.get("on") is not False)

    @app.post("/api/opening-plan/size")
    async def opening_plan_size(request: Request):
        b = await body(request)
        return desk.set_size(b.get("size"), save=getattr(store, "set_setting", None))

    app.state.opening_plan_desk = desk
    # Step 9: Flat all and the cover watch, only with EDGE_TRADER_PLAN_FLAT=1 as well (plan_flat.py).
    plan_flat.register(app, trader, poller, guard, desk, demo=demo, env=env, now=now)
    return True


def held_prices(poller, trader, env: Mapping[str, str] = os.environ) -> plan_price.Prices:
    """Brief 29 part B: the quotes Edge Trader already holds, never a new call. The poller's batched
    Schwab quotes, the last ticket or click quote, and the open tape's last reading (tape.peek:
    only while the shadow or the armed plan asks Edge Scanner for it)."""
    from .opening_plan import tape as tape_mod
    url = (env.get("EDGE_SCANNER_URL") or "").strip()
    return plan_price.Prices(poller_quotes=lambda: getattr(poller, "quotes", None) or {},
                             click_cache=lambda: getattr(trader, "_quote_cache", None) or {},
                             tape=lambda: tape_mod.peek(url) if url else None)


DEMO_NO_ENTRIES_ENV = "EDGE_TRADER_PLAN_DEMO_NO_ENTRIES"   # demo only: no invented entries


def demo_entries(env: Mapping[str, str] = os.environ) -> tuple[dict, list[dict]]:
    """`--demo` only: AAAA has a resting long entry (Cancel and Flip work), BBBB's flip stopped on a
    fill (red), CCCC's long filled 1 share beside 100 bought by hand (brief 25). Order ids and fills are invented; nothing reaches Schwab.
    With DEMO_NO_ENTRIES_ENV=1 there are none, so the A1 page shows the morning before Place all 4."""
    if env.get(DEMO_NO_ENTRIES_ENV) == "1":
        return {}, []
    recs = {"AAAA": {"state": SENT, "side": "LONG", "ticket_id": "demo-aaaa", "order_id": 9001, "flips": 0,
                     "target": "44.61"},     # the 5% target of level 42.49 (break_entry.target_for)
            # Brief 25: CCCC's long filled 1 share and its stop works; 100 more were bought by hand.
            "CCCC": {"state": SENT, "side": "LONG", "ticket_id": "demo-cccc", "order_id": 9003, "flips": 0},
            "BBBB": {"state": RED, "side": "SHORT", "ticket_id": "demo-bbbb", "order_id": 9002, "flips": 1,
                     "text": "Flip stopped: 1 shares filled before the cancel. Its stop is live. Nothing new "
                             "was placed. Check the BBBB order and position in thinkorswim."}}
    orders = [{"orderId": 9001, "status": "WORKING", "filledQuantity": 0, "orderStrategyType": "TRIGGER",
               "orderLegCollection": [{"instruction": "BUY", "instrument": {"symbol": "AAAA"}}]},
              {"orderId": 9002, "status": "FILLED", "filledQuantity": 1, "orderStrategyType": "TRIGGER",
               "orderLegCollection": [{"instruction": "SELL_SHORT", "instrument": {"symbol": "BBBB"}}]},
              {"orderId": 9003, "status": "FILLED", "filledQuantity": 1, "orderStrategyType": "TRIGGER",
               "orderActivityCollection": [{"executionType": "FILL", "executionLegs": [
                   {"quantity": 1, "price": 71.85, "time": "2026-11-13T14:31:20+0000"}]}],
               "orderLegCollection": [{"instruction": "BUY", "instrument": {"symbol": "CCCC"}}],
               "childOrderStrategies": [{"orderId": 9004, "status": "WORKING", "orderType": "STOP", "quantity": 1,
                                         "stopPrice": 71.19, "orderStrategyType": "SINGLE",
                                         "orderLegCollection": [{"instruction": "SELL", "quantity": 1,
                                                                 "instrument": {"symbol": "CCCC"}}]}]}]
    if env.get(chase_entry.FLAG) == "1":
        # AAAA's demo numbers (companion/opening_plan/demo_feed.py): level 42.49, stop 41.92, cap 0.06.
        until = datetime.now(ET).replace(hour=9, minute=33, second=5, microsecond=0)   # demo 09:31:05 + 120 s
        recs["AAAA"].update(origin="auto", kind="chase", chases=1, wait_until=until.isoformat(),
                            sent={"ticket_id": "demo-aaaa", "trigger": "42.49", "limit": "42.55", "stop": "41.92",
                                  "shares": 1, "cap": "0.06"})
    return recs, orders
