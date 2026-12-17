"""Swap one Opening plan pick for another name from OV's ranked list, 09:25 to 09:30 ET.

Ash, project thread "Swap Opening plan picks and cancel orders", 2026-12-17 13:09 UTC: "once the
opening plan pick is in place, i should be able to change the ticker picked, kinda like override,
click on ticker, edit that box with new ticker and the new ticker gets selected to be traded for
that morning as part of opening plan. this is between 9:25 and 9:30".

What it is. The plan's four rows are OV's ranks 1 to 4 (playbook list.rank_from to rank_to). An
override puts another name of the same ranked list into one slot for the ET day. The name takes the
slot's place with its own levels and 09:30 minute from Edge Scanner's picks answer, which already
carries them for every ranked name, so this makes no new request. Everything that reads the view's
rows (the page, Place, Place all 4, Flip, Chase, Take, Flatten) sees the swapped name and only it.

The armed plan takes the swapped pick (Ash, 2026-12-17 13:14:57 UTC: "actually B, armed plan should
take that pick"). Edge Scanner's opening recorder prices only OV's top 4, so a change tells it the
swapped-in names first (feed.Feed.post_names, POST /api/v2/ov-picks/plan-names, Edge Scanner PR
"plan names"): it records them with the top picks and its open tape serves them as `extra`, which the
tape reader (tape.py) takes as picks only while a name is swapped in here. If Edge Scanner does not
take the name the swap is refused and nothing changes (when unsure, refuse). The armed plan never
sends the name swapped out (PlanDesk._auto_refusal, `replaced`). A name outside OV's ranked list is
refused: Edge Scanner serves no levels for it (a later step, with Ash's go).

Rules, all in words on the refusal:
- only from 09:25:00 ET, when the picks freeze, until 09:30:00 ET, when the opening minute starts.
  The armed plan acts from 09:30:59 at the earliest (playbook armed.early_rest_et) and a click needs
  the final 09:30 bar, so nothing has been ordered on any slot while this is open;
- a slot with an order record today (sent, unclear, stopped, flipped, taken) is not swapped, and a
  name with an order record is not swapped in;
- a name already in the plan (another slot's pick or override) is not swapped in twice;
- the swap is kept for the ET day in Edge Trader's settings table (a restart keeps it) and can be
  reset to OV's pick in the same window.

The ranked list is frozen at 09:25 (Edge Scanner ov_picks/CONTRACT.md: picks.json is written once;
the 09:26 re-check never replaces it), so a swapped-in name stays on it. As a guard only: should the
name not be on the list, or be another slot's own pick, its row shows no levels and says so.

Pure apart from its settings reads and writes. No order code (tests/test_opening_plan.py checks the
imports of this package).
"""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime, time
from typing import Any, Callable, Mapping, Optional
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
KEY = "opening_plan_overrides:{day}"       # Edge Trader's settings table: one JSON per ET day
OPEN_ET = time(9, 25)                      # the picks freeze (Edge Scanner ov_picks/contract.py)
CLOSE_ET = time(9, 30)                     # the opening minute starts; Ash: "between 9:25 and 9:30"
MAX_NAMES = 25                             # ranked names the page offers beyond the slots
TICKER = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def parse_ticker(text: Any) -> str:
    """A ticker as typed, upper case. Raises ValueError for anything that is not one."""
    t = str(text or "").strip().upper().lstrip("$")
    if not TICKER.match(t):
        raise ValueError("Type a ticker, like NVDA.")
    return t


def window_reason(now: datetime) -> str:
    """"" while overrides may change, else why not."""
    at = now.astimezone(ET)
    if at.weekday() >= 5:
        return "Not a market day."
    if at.time() < OPEN_ET:
        return f"Overrides open at {OPEN_ET:%H:%M} ET, when the picks freeze."
    if at.time() >= CLOSE_ET:
        return f"Overrides closed at {CLOSE_ET:%H:%M} ET, when the opening minute started."
    return ""


def _name(row: Any) -> str:
    return str(row.get("ticker") or "").upper() if isinstance(row, Mapping) else ""


def _rank(row: Mapping) -> Optional[int]:
    r = row.get("rank")
    return r if isinstance(r, int) and not isinstance(r, bool) else None


def ranked(body: Any) -> list[Mapping]:
    """The ranked list of today's frozen picks answer, or []."""
    day = body.get("day") if isinstance(body, Mapping) else None
    if not isinstance(day, Mapping) or not day.get("has_picks"):
        return []
    return [p for p in day.get("picks") or [] if isinstance(p, Mapping) and _name(p) and _rank(p) is not None]


def used(rec: Any) -> bool:
    """True when a row's record means the plan or the user already did something on the name today."""
    if not isinstance(rec, Mapping) or not rec:
        return False
    return bool(rec.get("order_id") or rec.get("taken") or int(rec.get("flips") or 0)
                or rec.get("state") not in (None, "", "NONE"))


def apply(body: Any, slots: Mapping[int, Mapping], lo: int, hi: int) -> Any:
    """Edge Scanner's picks answer with each override put into its slot: the chosen name's own pick
    row (levels, first minute) under the slot's rank, marked row["override"]. `lo` and `hi` are the
    playbook's ranks. Anything not usable is returned as it came. Never changes `body`."""
    if not slots or not isinstance(body, Mapping):
        return body
    picks = ranked(body)
    if not picks:
        return body
    day = body["day"]
    by_name = {_name(p): p for p in picks}
    natural = {_rank(p): p for p in picks if lo <= _rank(p) <= hi}
    pulled: set[str] = set()                    # names that now sit in a slot, so not also in the list
    seen_override: set[str] = set()
    made: dict[int, dict] = {}
    for slot in sorted(slots):
        name = str(slots[slot].get("ticker") or "").upper()
        nat = natural.get(slot)
        frm = _name(nat) if nat is not None else str(slots[slot].get("from") or "")
        cand = by_name.get(name)
        why = ""
        if cand is None:
            why = f"{name} is not on today's ranked list any more. Reset this pick."
        elif lo <= _rank(cand) <= hi and cand is not nat:
            why = f"{name} is now OV's own pick {_rank(cand)}. Reset this pick."
        elif name in seen_override:
            why = f"{name} is already another pick's override. Reset this pick."
        seen_override.add(name)
        if why:
            # No levels and no first minute: the row waits and refuses (build_row says NO_LIVE).
            made[slot] = {"rank": slot, "ticker": name, "levels": {},
                          "override": {"from": frm, "ok": False, "text": why}}
            continue
        pulled.add(name)
        made[slot] = {**cand, "rank": slot, "override": {"from": frm, "ok": True, "ov_rank": _rank(cand), "text": ""}}
    out: list[Any] = []
    for p in day.get("picks") or []:
        if isinstance(p, Mapping) and _rank(p) in made and _rank(p) in natural and natural[_rank(p)] is p:
            out.append(made.pop(_rank(p)))
        elif isinstance(p, Mapping) and _name(p) in pulled:
            continue
        else:
            out.append(p)
    out.extend(made[s] for s in sorted(made))      # a slot with no natural pick today
    return {**body, "day": {**day, "picks": out}}


class Overrides:
    """The day's overrides: {slot rank: {"ticker", "from", "at"}}, in the settings table."""

    def __init__(self, store, now: Callable[[], datetime], demo: bool = False) -> None:
        self._store, self._now, self.demo = store, now, demo
        self._lock = threading.Lock()           # the record only, never held across a request
        self._change_lock = threading.Lock()    # one swap at a time, held across Edge Scanner's answer
        self._mem: dict[str, dict] = {}

    def _key(self) -> str:
        return KEY.format(day=self._now().astimezone(ET).date().isoformat())

    def _load(self) -> dict:
        if self.demo or self._store is None:
            return dict(self._mem.get(self._key()) or {})
        raw = self._store.get_setting(self._key()) or "{}"
        try:
            got = json.loads(raw)
        except ValueError:
            got = None
        if not isinstance(got, dict):
            # Never guess past a record that does not read: the caller refuses.
            raise RuntimeError("the Opening plan's override records do not read")
        return got

    def _save(self, recs: dict) -> None:
        if self.demo or self._store is None:
            self._mem[self._key()] = recs
            return
        self._store.set_setting(self._key(), json.dumps(recs, separators=(",", ":")))

    def slots(self) -> dict[int, dict]:
        """Today's overrides by slot rank. Raises RuntimeError when the record does not read."""
        with self._lock:
            return {int(k): dict(v) for k, v in self._load().items() if isinstance(v, Mapping)}

    def replaced(self) -> set[str]:
        """Names swapped out of the plan today (OV's pick the override took the slot from). The armed
        plan sends none of them. Raises when the record does not read: the caller refuses."""
        return {str(v.get("from") or "").upper() for v in self.slots().values() if v.get("from")}

    def swapped_in(self) -> dict[str, int]:
        """{name: the slot rank it took}. The open tape ranks a swapped-in name by its slot, so the
        armed plan's engine (which acts on the plan's ranks only) sees it."""
        return {str(v.get("ticker") or "").upper(): int(k) for k, v in self.slots().items()}

    # ---- what the page may do -----------------------------------------------------------

    def describe(self, body: Any, view_state: str, now: datetime, lo: int, hi: int) -> dict:
        """The view's "override" part: whether a swap works now and why not, the ranked names beyond the
        slots a swap may use, and each slot's override. Display only; the swap checks again."""
        try:
            slots = self.slots()
            err = ""
        except Exception as e:
            slots, err = {}, f"Override records could not be read ({e}). No swaps until they can."[:300]
        why = err or window_reason(now)
        if not why and view_state != "OK":
            why = "The picks are not frozen for today yet."
        names = []
        if not why:
            taken = {_name(p) for p in ranked(body) if lo <= _rank(p) <= hi}
            names = [{"ticker": _name(p), "rank": _rank(p)} for p in ranked(body)
                     if _rank(p) > hi and _name(p) not in taken][:MAX_NAMES]
        return {"open": not why, "reason": why, "from_et": f"{OPEN_ET:%H:%M}", "until_et": f"{CLOSE_ET:%H:%M}",
                "names": sorted(names, key=lambda n: n["rank"]),
                "slots": {str(s): {"ticker": v.get("ticker"), "from": v.get("from")} for s, v in slots.items()}}

    def change(self, slot: Any, name: Any, body: Any, view_state: str, now: datetime, lo: int, hi: int,
               records: Mapping[str, Mapping],
               tell: Optional[Callable[[list[str]], Optional[str]]] = None) -> dict:
        """Swap `slot` to `name`, or back to OV's pick when `name` is blank or the slot's own pick.
        `records` is the desk's entry records of today. `tell(names)` hands the swapped-in names to
        Edge Scanner's recorder and returns "" when it took them, else why not: a swap it refuses is
        not made; a reset is made whatever it answers (a name left over there is harmless, the tape
        reader takes only names swapped in here). Answers {"ok": True, ...} or {"ok": False, "error":
        words}. Nothing is saved on a refusal."""
        with self._change_lock:
            return self._change(slot, name, body, view_state, now, lo, hi, records, tell)

    def _change(self, slot, name, body, view_state, now, lo, hi, records, tell) -> dict:
        def no(text: str) -> dict:
            return {"ok": False, "error": text}
        why = window_reason(now)
        if why:
            return no(why)
        if view_state != "OK":
            return no("The picks are not frozen for today yet, so there is nothing to swap.")
        try:
            slot = int(slot)
        except (TypeError, ValueError):
            return no("Name the pick to change.")
        picks = ranked(body)
        natural = next((p for p in picks if _rank(p) == slot and lo <= slot <= hi), None)
        if natural is None:
            return no(f"There is no pick {slot} today.")
        try:
            clear = str(name or "").strip() == ""
            want = "" if clear else parse_ticker(name)
        except ValueError as e:
            return no(str(e))
        nat_name = _name(natural)
        if want == nat_name:
            clear = True
        try:
            recs = self.slots_raw()
        except Exception as e:
            return no(f"Not changed: {e}."[:300])
        mine = recs.get(str(slot)) or {}
        here = str(mine.get("ticker") or nat_name).upper()
        if used((records or {}).get(here)):
            return no(f"{here} already has an order or a click today, so its pick stays.")
        if clear:
            if not mine:
                return {"ok": True, "slot": slot, "ticker": nat_name, "from": nat_name, "changed": False}
            after = {k: v for k, v in recs.items() if k != str(slot)}
            note = self._tell(tell, after)
            self._put(after)
            return {"ok": True, "slot": slot, "ticker": nat_name, "from": nat_name, "changed": True,
                    **({"note": note} if note else {})}
        by_name = {_name(p): p for p in picks}
        cand = by_name.get(want)
        if cand is None:
            offer = [_name(p) for p in sorted(picks, key=_rank) if _rank(p) > hi][:8]
            more = f" Names on today's list: {', '.join(offer)}." if offer else ""
            return no(f"{want} is not on OV's ranked list today, so Edge Trader has no levels for it.{more}")
        if lo <= _rank(cand) <= hi:
            return no(f"{want} is already in the plan as OV's pick {_rank(cand)}.")
        other = {str(v.get("ticker") or "").upper() for k, v in recs.items() if k != str(slot)}
        if want in other:
            return no(f"{want} is already another pick's override.")
        if used((records or {}).get(want)):
            return no(f"{want} already has an order or a click today.")
        after = {**recs, str(slot): {"ticker": want, "from": nat_name,
                                     "at": now.astimezone(ET).isoformat(timespec="seconds")}}
        note = self._tell(tell, after, must=True)
        if note:
            return no(note)
        self._put(after)
        return {"ok": True, "slot": slot, "ticker": want, "from": nat_name, "changed": True}

    @staticmethod
    def _tell(tell, recs: Mapping, must: bool = False) -> str:
        """Hand the swapped-in names to Edge Scanner. "" when it took them (or there is no `tell`)."""
        if tell is None:
            return ""
        names = [str(v.get("ticker") or "").upper() for _, v in sorted(recs.items(), key=lambda kv: int(kv[0]))]
        try:
            why = tell(names) or ""
        except Exception as e:           # a request that fails is a refusal, never a crash
            why = f"Edge Scanner did not answer ({type(e).__name__})."
        if why and must:
            return f"{why} Nothing was changed."[:300]
        return f"Edge Scanner was not told ({why}); the plan is not affected."[:300] if why else ""

    def slots_raw(self) -> dict:
        """The record as stored ({str slot: {...}}). Raises RuntimeError when it does not read."""
        with self._lock:
            return {str(k): dict(v) for k, v in self._load().items() if isinstance(v, Mapping)}

    def _put(self, recs: dict) -> None:
        with self._lock:
            self._save(recs)
