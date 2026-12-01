"""The Opening plan's rows: break levels, stops and shares for the day's OV picks. Pure, no I/O.

Display only (Step 2 of "OV Entries: Failure Handling and Step-by-Step Build", Ash's go
2026-11-13 12:59 UTC). Nothing here places, changes or cancels an order.

The rule is the research's OR1 break (ov-research/opening_drive/engine.py and setups.py,
`orb` with n=1), the same as the UX page "OV Pick Orders" panel A1:
- long entry: one cent above the 09:30 ET minute's high; its stop is the minute's low;
- short entry: one cent below the minute's low; its stop is the minute's high;
- the research keeps the stop at least 2% of daily ATR from the entry. Here that is a mark on
  the row, never a silent change: the stop stays at the other side and the row says the
  research would have widened it, and to what (architect's call, 2026-11-13).
Prices are whole cents: a long entry rounds up, a short entry down, and each stop rounds away
from its entry, so a sub-penny high or low never puts a level inside the minute.

Shares = floor(risk per pick / risk per share), inside bracket.py's caps (MAX_SHARES,
MAX_NOTIONAL). On a calm SPY day (RV20 at or below the playbook's calm_rv20_max) the row has no
long shares and its shorts use the full risk (playbook size.calm_rule "no_longs": Ash's rule of
2026-11-17, applied on his go of 2026-11-19 22:33:09 UTC; it replaced half size on both sides).
When the calm flag is not known, the row shows the full size and nothing sends.

"An incomplete view never looks complete" (CONTRIBUTING.md rule 3): every number carries its age,
an old answer is marked old, and a missing number is missing, never zero.

From 09:00 ET until the 09:25 freeze (brief 21, Ash's ask of 2026-11-13 15:17 UTC: "start
populating from 9:00 ET just like the edge scanner does"), a day without frozen picks shows Edge
Scanner's preview: state PREVIEW, never OK, and its rows in view["preview"]["rows"], never in
view["rows"]. So no gate, button, shadow or probe that reads view["rows"] or tests for "OK" can
take a preview row for a pick. The frozen picks replace it, as before. Only the opening probe reads
the preview's names, to preview them (no order) for their margin rates (brief 23).

view["buying_power"] shows Schwab's day-trading buying power, buying power and equity from the
account read Edge Trader already makes, with the time read. On screen only.

Before the 09:30 minute there is no range, so no exact share count (brief 22, Ash's ask of
2026-11-13 17:18 UTC: "what would be the shares that would be purchased, including accounting
for margin"). Preview rows, and frozen rows still waiting for the minute, carry an estimate in
row["estimate"]: the risk used over a typical first minute (playbook size.estimate, from the 2026
study), its usual range, and the most an equal share of buying power buys at the
row's price. It is never a size: row["long"], row["short"] and row["shares"] stay empty until the
minute gives levels, so no button, send, shadow or probe can read an estimate. A frozen row with
levels keeps its shares; it only gets a note when they are above the buying power maximum.

Brief 31 (Ash's pick "Buying power with each name's rate", 2026-11-16 15:58:21 UTC, after
day-trading buying power read 0 at 09:18 ET and every estimate showed 0): the maximum stands on
Schwab's buying power and day-trading buying power, each with this name's own rate from the
morning's probe previews (preview_rates.PreviewRates.today(), handed in as a plain mapping), and a
number at 0 beside one above 0 is left out and said. Still display only.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Optional
from zoneinfo import ZoneInfo

# Only the two caps, so the plan's share counts match what the ticket would allow. bracket.py
# is pure (no I/O); nothing that sends an order is imported here.
from ..bracket import MAX_NOTIONAL, MAX_SHARES

ET = ZoneInfo("America/New_York")
CENT = Decimal("0.01")
PLAYBOOK_FILE = Path(__file__).resolve().parent / "playbook.json"

# Row states of the first minute.
WAITING = "WAITING"      # before the bar starts
NO_DATA = "NO_DATA"      # after it started, nothing from Edge Scanner yet
SO_FAR = "SO_FAR"        # not final: the minute so far, or the bar from the snapshot not confirmed yet
FINAL = "FINAL"          # the minute's bar
NO_LIVE = "NO_LIVE"      # Edge Scanner sends no first minute for this row
BAD = "BAD"              # Edge Scanner sent numbers that can't be a bar

# View states.
OK = "OK"
STALE = "STALE"
NO_ANSWER = "NO_ANSWER"
NOT_SET_UP = "NOT_SET_UP"
NO_PICKS = "NO_PICKS"
NOT_TODAY = "NOT_TODAY"
PREVIEW = "PREVIEW"      # brief 21: Edge Scanner's preview before the freeze, display only

# Edge Scanner serves its preview from 09:00 ET (scanner/ov_picks_route.py PREVIEW_FROM) until the
# 09:25 ET freeze (ov_picks/contract.py PREVIEW_BEFORE_ET). The plan checks both on its own clock
# as well, so a preview never shows after the freeze.
PREVIEW_FROM_ET = time(9, 0)
FREEZE_ET = time(9, 25)
PREVIEW_TEXT = "Preview, not locked. Picks freeze at 09:25 ET."
PREVIEW_OLD_AFTER_S = 120   # Edge Scanner's card says the same after 2 minutes (dashboard view.ts PREVIEW_STALE_MS)
PREVIEW_LEVELS = ("atr", "pm_high", "pm_low", "last")
BALANCES_OLD_AFTER_S = 30   # the account is read every 5 s (poller.py INTERVALS); start number
ESTIMATE_SHOWS = ("range", "cautious", "none")     # playbook size.estimate.show (brief 22, Ash's card)
ESTIMATE_ROW_STATES = (WAITING, NO_DATA, NO_LIVE)  # frozen rows with no first minute yet get an estimate
# size.calm_rule: what a calm SPY day does. "no_longs": no long entries, shorts at the full risk
# (Ash's rule of 2026-11-17, his go to apply it 2026-11-19 22:33:09 UTC). The only value.
CALM_RULES = ("no_longs",)


@dataclass(frozen=True)
class Playbook:
    """The playbook file, checked. Every list, time and number of the plan comes from it."""
    name: str
    rank_from: int
    rank_to: int
    bar_start_et: time
    bar_minutes: int
    offset: Decimal
    min_stop_atr: Decimal
    calm_rv20_max: Decimal
    calm_rule: str
    rv20_through_max_days: int
    flat_et: time
    picks_path: str
    clock_path: str
    picks_every_seconds: float
    clock_every_seconds: float
    timeout_seconds: float
    stale_after_seconds: float
    clock_old_after_seconds: float
    estimate_show: str
    estimate_first_minute_atr: Decimal
    estimate_wide_atr: Decimal
    estimate_narrow_atr: Decimal


def load_playbook(path: Path = PLAYBOOK_FILE) -> Playbook:
    """Read and check the playbook. Raises ValueError with what is wrong."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        lst, lvl, ent, size, ext, feed = (raw[k] for k in ("list", "level", "entry", "size", "exit", "feed"))
        est = size["estimate"]
        pb = Playbook(
            name=str(raw["name"]),
            rank_from=int(lst["rank_from"]), rank_to=int(lst["rank_to"]),
            bar_start_et=time.fromisoformat(lvl["bar_start_et"]), bar_minutes=int(lvl["bar_minutes"]),
            offset=Decimal(str(ent["offset"])), min_stop_atr=Decimal(str(ent["min_stop_atr"])),
            calm_rv20_max=Decimal(str(size["calm_rv20_max"])),
            calm_rule=str(size["calm_rule"]),
            rv20_through_max_days=int(size["rv20_through_max_days"]),
            flat_et=time.fromisoformat(ext["flat_et"]),
            picks_path=str(feed["picks_path"]), clock_path=str(feed["clock_path"]),
            picks_every_seconds=float(feed["picks_every_seconds"]),
            clock_every_seconds=float(feed["clock_every_seconds"]),
            timeout_seconds=float(feed["timeout_seconds"]),
            stale_after_seconds=float(feed["stale_after_seconds"]),
            clock_old_after_seconds=float(feed["clock_old_after_seconds"]),
            estimate_show=str(est["show"]["value"]),
            estimate_first_minute_atr=Decimal(str(est["first_minute_atr"]["value"])),
            estimate_wide_atr=Decimal(str(est["wide_atr"]["value"])),
            estimate_narrow_atr=Decimal(str(est["narrow_atr"]["value"])))
    except (KeyError, TypeError, ValueError, InvalidOperation) as e:
        raise ValueError(f"playbook {path}: {type(e).__name__}: {e}") from e
    if lst.get("source") != "ov_picks":
        raise ValueError("playbook: list.source must be ov_picks (the only list Edge Scanner serves here)")
    if ent.get("stop") != "other_side":
        raise ValueError("playbook: entry.stop must be other_side (the only stop this plan knows)")
    # Edge Scanner's picks route serves the 09:30 ET minute only (scanner/ov_picks_live.py BAR_ET).
    if pb.bar_start_et != time(9, 30) or pb.bar_minutes != 1:
        raise ValueError("playbook: Edge Scanner serves only the 09:30 ET one-minute bar")
    if not 1 <= pb.rank_from <= pb.rank_to:
        raise ValueError("playbook: ranks must run from 1 up")
    if not (pb.offset > 0 and pb.min_stop_atr >= 0 and pb.calm_rv20_max > 0):
        raise ValueError("playbook: offset and calm_rv20_max must be above 0")
    if pb.calm_rule not in CALM_RULES:
        raise ValueError(f"playbook: size.calm_rule must be one of {', '.join(CALM_RULES)}")
    if min(pb.picks_every_seconds, pb.clock_every_seconds, pb.timeout_seconds,
           pb.stale_after_seconds, pb.clock_old_after_seconds) <= 0 or pb.rv20_through_max_days < 1:
        raise ValueError("playbook: feed times must be above 0")
    if pb.timeout_seconds >= pb.picks_every_seconds:
        raise ValueError("playbook: the time limit must be shorter than the picks spacing")
    if pb.estimate_show not in ESTIMATE_SHOWS:
        raise ValueError(f"playbook: size.estimate.show must be one of {', '.join(ESTIMATE_SHOWS)}")
    if not 0 < pb.estimate_narrow_atr < pb.estimate_first_minute_atr < pb.estimate_wide_atr:
        raise ValueError("playbook: size.estimate needs 0 < narrow_atr < first_minute_atr < wide_atr")
    return pb


# ---------------------------------------------------------------- numbers

def to_dec(value: Any) -> Optional[Decimal]:
    """A finite number as Decimal, else None (bools, text, NaN and Infinity are not prices)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def parse_risk(value: Any) -> Optional[Decimal]:
    """Risk per pick as typed: None for blank. Raises ValueError for anything else that is not
    a dollar amount above 0 and at most $100,000 (the ticket's own bound, app.py ui_prefs_set)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    d = to_dec(value.strip().lstrip("$").replace(",", "") if isinstance(value, str) else value)
    if d is None or not Decimal("0") < d <= Decimal("100000"):
        raise ValueError("Risk per pick must be a dollar amount above $0 and at most $100,000.")
    return d.quantize(CENT)


def side_levels(high: Decimal, low: Decimal, atr: Optional[Decimal], pb: Playbook) -> dict:
    """Entries, stops and risk per share of both sides of a bar. Hand-checked in the tests."""
    long_entry = (high + pb.offset).quantize(CENT, ROUND_CEILING)
    short_entry = (low - pb.offset).quantize(CENT, ROUND_FLOOR)
    long_stop = low.quantize(CENT, ROUND_FLOOR)
    short_stop = high.quantize(CENT, ROUND_CEILING)
    out = {"long": {"entry": long_entry, "stop": long_stop, "rps": long_entry - long_stop},
           "short": {"entry": short_entry, "stop": short_stop, "rps": short_stop - short_entry},
           "min_stop": None, "under_min_stop": None}      # None: no ATR, so it can't be checked
    if atr is not None and atr > 0:
        out["under_min_stop"] = False
        floor = atr * pb.min_stop_atr
        out["min_stop"] = floor
        for side, sign in (("long", -1), ("short", 1)):
            s = out[side]
            s["stop_atr_pct"] = s["rps"] / atr * 100
            if s["rps"] < floor:
                # The research's widened stop, shown as a note only; the plan keeps the other side.
                rounding = ROUND_FLOOR if sign < 0 else ROUND_CEILING
                s["research_stop"] = (s["entry"] + sign * floor).quantize(CENT, rounding)
                out["under_min_stop"] = True
    return out


def size(risk: Decimal, rps: Decimal, entry: Decimal) -> dict:
    """Whole shares for `risk` dollars at `rps` risk per share, inside the ticket's caps."""
    if rps <= 0 or entry <= 0:
        return {"shares": None, "capped": None}
    n = int((risk / rps).to_integral_value(rounding=ROUND_FLOOR))
    capped = None
    by_notional = int((MAX_NOTIONAL / entry).to_integral_value(rounding=ROUND_FLOOR))
    if n > MAX_SHARES:
        n, capped = MAX_SHARES, f"capped at the {MAX_SHARES:,} share limit"
    if n > by_notional:
        n, capped = by_notional, f"capped at the ${MAX_NOTIONAL:,.0f} notional limit"
    return {"shares": n, "capped": capped}


def nearer_side(high: Decimal, low: Decimal, close: Decimal) -> Optional[str]:
    """Which break the bar's close sits nearer: "long" (the high), "short" (the low) or "even"."""
    if close is None:
        return None
    up, down = high - close, close - low
    return "long" if up < down else "short" if down < up else "even"


# ---------------------------------------------------------------- calm flag

def calm_reading(clock: Optional[Mapping], ok_at: Optional[datetime], error: str,
                 now: datetime, pb: Playbook) -> dict:
    """The calm flag from Edge Scanner's clock answer: calm true or false, or null with why."""
    out = {"calm": None, "rv20": None, "through": None, "age_s": None, "text": "", "es_calm_max": None}
    if ok_at is not None:
        out["age_s"] = round((now - ok_at).total_seconds(), 1)
    spy_rv = (clock or {}).get("spy_rv") if isinstance(clock, Mapping) else None
    if clock is None or ok_at is None:
        why = f" ({error})" if error else ""
        out["text"] = (f"Calm flag not available: Edge Scanner's clock did not answer{why}. "
                       "The full size is shown and nothing sends; check the SPY RV20 badge in Edge Scanner.")
        return out
    if (now - ok_at).total_seconds() > pb.clock_old_after_seconds:
        out["text"] = (f"Calm flag not available: Edge Scanner's clock last answered "
                       f"{int((now - ok_at).total_seconds())} s ago. The full size is shown and nothing sends.")
        return out
    rv = to_dec((spy_rv or {}).get("rv20")) if isinstance(spy_rv, Mapping) else None
    if rv is None:
        out["text"] = ("Calm flag not available: Edge Scanner has no SPY RV20 yet. "
                       "The full size is shown and nothing sends.")
        return out
    out["rv20"] = float(rv)
    out["es_calm_max"] = spy_rv.get("calm_max")
    through = spy_rv.get("through")
    out["through"] = through
    try:
        through_day = date.fromisoformat(str(through)[:10])
    except ValueError:
        through_day = None
    today = now.astimezone(ET).date()
    if through_day is None or not 1 <= (today - through_day).days <= pb.rv20_through_max_days:
        out["text"] = (f"Calm flag not available: SPY RV20 {rv:.2f} runs through {through or 'an unknown day'}, "
                       f"not the last session before today. The full size is shown and nothing sends.")
        return out
    out["calm"] = rv <= pb.calm_rv20_max
    if out["calm"]:
        out["text"] = (f"Calm SPY day: RV20 {rv:.2f} (through {through}) is at or below "
                       f"{pb.calm_rv20_max}: no longs, shorts at the full risk.")
    else:
        out["text"] = (f"Not a calm SPY day: RV20 {rv:.2f} (through {through}) is above {pb.calm_rv20_max}. "
                       "Longs and shorts at the full risk.")
    return out


# ---------------------------------------------------------------- rows

def _as_of(trading_date: date, text: Any) -> Optional[datetime]:
    try:
        return datetime.combine(trading_date, time.fromisoformat(str(text)), tzinfo=ET)
    except ValueError:
        return None


def _live_note(row: Mapping) -> str:
    """Edge Scanner's own note on a blank first-minute column (why it is blank)."""
    for m in row.get("metrics") or []:
        if isinstance(m, Mapping) and isinstance(m.get("live"), Mapping) and m.get("value") is None and m.get("note"):
            return str(m["note"])
    return ""


def _f(d: Optional[Decimal]) -> Optional[float]:
    return None if d is None else float(d)


def build_row(row: Mapping, trading_date: date, now: datetime, risk: Optional[Decimal],
              calm: Optional[bool], pb: Playbook, bp: Optional[Mapping] = None,
              rates: Optional[Mapping] = None) -> dict:
    """One plan row from one row of Edge Scanner's ranked list. `bp` is view["buying_power"], for
    the estimate (brief 22) and the buying power note; None makes both "not known". `rates` is
    PreviewRates.today() (brief 31); None or a name without previews is full margin."""
    name_rates = _name_rates(rates, row.get("ticker"))
    levels = row.get("levels") if isinstance(row.get("levels"), Mapping) else {}
    atr = to_dec(levels.get("atr"))
    if atr is not None and atr <= 0:
        atr = None
    out = {"rank": row.get("rank"), "ticker": row.get("ticker"), "atr": _f(atr),
           "bar": {"state": None, "high": None, "low": None, "close": None, "as_of_et": None,
                   "age_s": None, "unconfirmed": False, "text": ""},
           "long": None, "short": None, "rps": None, "nearer": None,
           "under_min_stop": None, "min_stop": None,
           "shares": {"state": None, "used": None, "full": None, "text": ""},
           "estimate": None, "buying_power_note": None}
    bar = out["bar"]
    start = datetime.combine(trading_date, pb.bar_start_et, tzinfo=ET)
    end = start + timedelta(minutes=pb.bar_minutes)
    fm = row.get("first_minute")
    if now < start:
        bar.update(state=WAITING, text=f"Waits for the {pb.bar_start_et:%H:%M} ET minute.")
    elif "first_minute" not in row:
        bar.update(state=NO_LIVE, text="Edge Scanner sends no first minute for this row (its picks file "
                                       "has no live column). No levels.")
    elif not isinstance(fm, Mapping):
        note = _live_note(row) or "No first-minute data from Edge Scanner yet."
        bar.update(state=NO_DATA, text=note)
    else:
        high, low, close = to_dec(fm.get("high")), to_dec(fm.get("low")), to_dec(fm.get("close"))
        if high is None or low is None or high < low or low <= 0:
            bar.update(state=BAD, text="Edge Scanner's first minute is not a usable bar (high below low, "
                                       "or a missing price). No levels.")
        else:
            bar.update(high=float(high), low=float(low), close=_f(close))
            as_of = row.get("first_minute_as_of")
            if as_of:
                at = _as_of(trading_date, as_of)
                bar["as_of_et"] = str(as_of)
                bar["age_s"] = round((now - at).total_seconds(), 1) if at else None
                # At the bar's end the values are the whole bar from Alpaca's snapshot, which Edge
                # Scanner sends before its bar request confirms it (Edge Scanner PR #45). Still
                # SO_FAR, so the order buttons wait for the confirmed bar (plan_entries.py).
                if at == end:
                    bar["unconfirmed"] = True       # the screen says "not confirmed", not "so far"
                    text = (f"The {pb.bar_start_et:%H:%M} ET bar from Edge Scanner's snapshot, not confirmed "
                            "yet. Edge Scanner's bar request confirms it within seconds.")
                else:
                    text = f"So far, to {as_of} ET. The bar replaces it just after {end:%H:%M} ET."
                bar.update(state=SO_FAR, text=text)
            else:
                bar.update(state=FINAL, text=f"The {pb.bar_start_et:%H:%M} ET bar, final.")
    if bar["high"] is None:
        out["shares"].update(state="NO_LEVELS", text="No levels yet, so no shares.")
        if bar["state"] in ESTIMATE_ROW_STATES:
            # Brief 22: an estimate in its own key; the row's shares stay empty.
            out["estimate"] = estimate_row(risk, calm, atr, to_dec(levels.get("last")), bp, pb, name_rates)
        return out

    high, low = Decimal(str(bar["high"])), Decimal(str(bar["low"]))
    lv = side_levels(high, low, atr, pb)
    for side in ("long", "short"):
        s = lv[side]
        out[side] = {"entry": _f(s["entry"]), "stop": _f(s["stop"]), "rps": _f(s["rps"]),
                     "stop_atr_pct": round(float(s["stop_atr_pct"]), 1) if "stop_atr_pct" in s else None,
                     "research_stop": _f(s.get("research_stop")), "shares": None, "capped": None}
    out["rps"] = _f(lv["long"]["rps"])
    out["min_stop"] = _f(lv["min_stop"])
    out["under_min_stop"] = lv["under_min_stop"]
    out["nearer"] = nearer_side(high, low, to_dec(bar["close"]))
    sh = out["shares"]
    if risk is None:
        sh.update(state="SET_RISK", text="Set the risk per pick above to see shares.")
        return out
    if calm is None:
        full = {k: size(risk, lv[k]["rps"], lv[k]["entry"]) for k in ("long", "short")}
        sh.update(state="CALM_UNKNOWN", full=_pair(full),
                  text=f"Calm flag not known: full ${risk:,.2f} shown. On a calm day the plan sends no longs. "
                       "Nothing sends until the flag is known.")
        for k in ("long", "short"):
            out[k]["capped"] = full[k]["capped"]
        out["buying_power_note"] = buying_power_note(out, bp, pb, name_rates)
        return out
    # Calm day (size.calm_rule "no_longs", Ash's go 2026-11-19 22:33:09 UTC): no long shares, shorts
    # at the full risk.
    got = {k: size(risk, lv[k]["rps"], lv[k]["entry"]) for k in ("long", "short")}
    if calm:
        got["long"] = {"shares": 0, "capped": None}
        out["long"]["calm_no_long"] = True
    for k in ("long", "short"):
        out[k]["shares"], out[k]["capped"] = got[k]["shares"], got[k]["capped"]
    sh.update(state="CALM" if calm else "FULL", used=_pair(got), text=(
        f"Calm day: no longs; shorts at ${risk:,.2f} at risk." if calm
        else f"${risk:,.2f} at risk."))
    if all(got[k]["shares"] == 0 for k in ("long", "short")):
        sh["text"] = (f"Calm day: no longs, and ${risk:,.2f} is less than one short share's risk "
                      f"(${lv['short']['rps']}): 0 shares." if calm else
                      f"${risk:,.2f} is less than one share's risk (${lv['long']['rps']}): 0 shares.")
    out["buying_power_note"] = buying_power_note(out, bp, pb, name_rates)
    return out


def _name_rates(rates: Optional[Mapping], ticker: Any) -> Optional[Mapping]:
    """One name's {"LONG", "SHORT"} entry of PreviewRates.today(), or None."""
    if not isinstance(rates, Mapping) or not ticker:
        return None
    got = rates.get(str(ticker).upper())
    return got if isinstance(got, Mapping) else None


def _pair(got: Mapping[str, Mapping]) -> dict:
    return {"long": got["long"]["shares"], "short": got["short"]["shares"]}


def _et_text(text: Any) -> Optional[str]:
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(ET).strftime("%H:%M:%S") if dt.utcoffset() is not None else None


def _instant(text: Any) -> Optional[datetime]:
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.utcoffset() is not None else None


def preview_view(preview: Any, now: datetime, pb: Playbook) -> Optional[dict]:
    """Edge Scanner's preview as the plan shows it, or None when it must not show: outside 09:00 to
    09:25 ET by this clock, not readable, or not today's (its trading date or its as_of)."""
    now_et = now.astimezone(ET)
    if not isinstance(preview, Mapping) or not preview.get("has_preview"):
        return None
    if not PREVIEW_FROM_ET <= now_et.time() < FREEZE_ET:
        return None
    as_of = _instant(preview.get("as_of"))
    if as_of is None or str(preview.get("trading_date")) != now_et.date().isoformat() \
            or as_of.astimezone(ET).date() != now_et.date():
        return None
    prev_at = _instant(preview.get("previewed_at"))
    rows = []
    for r in preview.get("picks") or []:
        if not isinstance(r, Mapping) or not isinstance(r.get("rank"), int) or isinstance(r.get("rank"), bool) \
                or not pb.rank_from <= r["rank"] <= pb.rank_to:
            continue
        levels = r.get("levels") if isinstance(r.get("levels"), Mapping) else {}
        row = {"rank": r["rank"], "ticker": r.get("ticker"), "top": bool(r.get("top"))}
        row.update({k: _f(to_dec(levels.get(k))) for k in PREVIEW_LEVELS})
        row.update(preview=True, text=PREVIEW_TEXT)
        rows.append(row)
    return {"trading_date": now_et.date().isoformat(), "as_of_et": as_of.astimezone(ET).strftime("%H:%M:%S"),
            "previewed_at_et": prev_at.astimezone(ET).strftime("%H:%M:%S") if prev_at else None,
            "as_of_age_s": round((now - as_of).total_seconds(), 1), "shadow": bool(preview.get("shadow")),
            "text": PREVIEW_TEXT, "rows": sorted(rows, key=lambda x: x["rank"])}


def buying_power(account: Optional[Mapping], now: datetime) -> dict:
    """The header's buying power line from the poller's last account read: Schwab's own numbers,
    or "not known" with why. Never a zero for a missing number (CONTRIBUTING.md rule 3).

    `account` is {"balances": currentBalances as view.py keeps them, "ok_at": when that read
    came, "private": Edge Trader runs with --private}."""
    out = {"state": "NOT_KNOWN", "day_trading": None, "buying_power": None, "equity": None,
           "read_at_et": None, "age_s": None, "text": ""}
    if isinstance(account, Mapping) and account.get("private"):
        out.update(state="HIDDEN", text="Buying power hidden: Edge Trader runs with --private.")
        return out
    bal = account.get("balances") if isinstance(account, Mapping) else None
    ok_at = account.get("ok_at") if isinstance(account, Mapping) else None
    if not isinstance(bal, Mapping) or not bal or not isinstance(ok_at, datetime):
        out["text"] = "Buying power not known: Edge Trader has not read the account yet."
        return out
    age = (now - ok_at).total_seconds()
    out.update(read_at_et=ok_at.astimezone(ET).strftime("%H:%M:%S"), age_s=round(age, 1))
    if age > BALANCES_OLD_AFTER_S:
        out["text"] = f"Buying power not known: Schwab's account was last read {int(age)} s ago."
        return out
    nums = {k: _f(to_dec(bal.get(f))) for k, f in (("day_trading", "dayTradingBuyingPower"),
                                                    ("buying_power", "buyingPower"), ("equity", "equity"))}
    if all(v is None for v in nums.values()):
        out["text"] = "Buying power not known: Schwab's account answer has none of the three numbers."
        return out
    out.update(state="OK", **nums)
    # Brief 31: on 2026-11-16 Schwab's day-trading number read 0 beside a buying power above 0.
    if nums["day_trading"] == 0 and (nums["buying_power"] or 0) > 0:
        out["text"] = "Schwab reports day-trading buying power as 0, so the plan's numbers use buying power."
    return out


# ---------------------------------------------------------------- estimates before the minute (brief 22)

_SHARE_WORDS = {1: "all", 2: "half", 3: "third", 4: "quarter"}

# Brief 31 (Ash's pick "Buying power with each name's rate", 2026-11-16 15:58:21 UTC): Schwab's two
# buying power numbers, each with the probe's rate pair measured against it (preview_rates.BALANCE).
# The order is the tie-break: on equal share counts, buying power is named as the one that decided.
BALANCES = (("buying_power", "bp", "buying power"), ("day_trading", "dt", "day-trading buying power"))
_NAME = {k: name for k, _, name in BALANCES}


def _share_word(n: int) -> str:
    return _SHARE_WORDS.get(n, f"1/{n} share")


def balances_counted(bp: Optional[Mapping]) -> dict:
    """Which of Schwab's two buying power numbers the maximum stands on (brief 31). Pure.

    A number counts when it is known and above 0. On 2026-11-16 at 09:18 ET Schwab's day-trading
    buying power read 0 while buying power was above 0, which made every estimate 0. Why Schwab
    reports that 0 is not confirmed (it may be a field Schwab does not fill), so the plan does not
    guess: a 0 beside a number that counts is left out and the text says so.
    - a known number below 0: state NONE, a true 0, and the text names it. Below 0 is Schwab saying
      the account is past a limit, so it is never left out (architect's review 1 of ET PR #41);
    - both count: both, each with its own rate; the smaller share count decides (bp_max);
    - one counts and the other is 0 or missing: that one alone, and `left_out` names the other;
    - both 0: state NONE, a true 0;
    - nothing to stand on otherwise (both missing, or one 0 and the other missing): NOT_KNOWN,
      never 0 for a missing number (CONTRIBUTING.md rule 3); HIDDEN with --private.
    State NONE's text is the whole sentence the row shows."""
    out = {"state": "NOT_KNOWN", "use": {}, "left_out": None, "text": ""}
    state = bp.get("state") if isinstance(bp, Mapping) else None
    if state == "HIDDEN":
        out.update(state="HIDDEN", text="Buying power maximum hidden: Edge Trader runs with --private.")
        return out
    if state != "OK":
        out["text"] = "Buying power maximum not known: buying power is not known."
        return out
    nums = {k: to_dec(bp.get(k)) for k, _, _ in BALANCES}
    below = [_NAME[k] for k, v in nums.items() if v is not None and v < 0]
    if below:
        out.update(state="NONE", text=f"Schwab reports {' and '.join(below)} as below 0, so buying power allows 0.")
        return out
    use = {k: v for k, v in nums.items() if v is not None and v > 0}
    if not use:
        known = [k for k, v in nums.items() if v is not None]
        if not known:
            out["text"] = "Buying power maximum not known: Schwab's account answer has no buying power number."
        elif len(known) == 1:
            other = next(k for k in nums if k not in known)
            out["text"] = (f"Buying power maximum not known: Schwab reports {_NAME[known[0]]} as 0 and sends "
                           f"no {_NAME[other]}.")
        else:
            out.update(state="NONE", text="Schwab reports buying power and day-trading buying power as 0, so "
                                          "buying power allows 0.")
        return out
    out.update(state="OK", use=use)
    if len(use) == 1:
        other = next(k for k in nums if k not in use)
        out["left_out"] = other
        out["text"] = (f"Schwab reports {_NAME[other]} as 0, so it is left out." if nums[other] is not None
                       else f"Schwab sends no {_NAME[other]}, so it is left out.")
    return out


def _rate_of(side_info: Any, pair: str) -> Optional[tuple[Decimal, Optional[str]]]:
    """(rate, preview time ET) of one side's counted rate of `pair`, as PreviewRates.side() gives it,
    or None. Only a finite number above 0 counts (brief 31 item 2); anything else is "no rate"."""
    try:
        got = side_info["rates"][pair]
        rate = got["rate"]
    except (KeyError, TypeError):
        return None
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or rate != rate \
            or rate in (float("inf"), float("-inf")) or rate <= 0:
        return None
    at = got.get("at_et") if isinstance(got, Mapping) else None
    return Decimal(str(rate)), (str(at) if at else None)


def name_rate(name_rates: Optional[Mapping], pair: str, side: Optional[str] = None
              ) -> Optional[tuple[Decimal, Optional[str]]]:
    """A name's counted rate of `pair` today. `name_rates` is {"LONG": side(), "SHORT": side()}
    from PreviewRates.today() for that name. A side ("LONG" or "SHORT") uses its own rate. No side
    (a row before the open): the HIGHER of the long and short rates, which sizes smaller (brief 31),
    and only when BOTH sides have one (brief 35); otherwise None. rate_need() says which is missing."""
    need = rate_need(name_rates, pair, side)
    return None if need["missing"] else need["known"][0][:2]


def rate_need(name_rates: Optional[Mapping], pair: str, side: Optional[str] = None) -> dict:
    """The rate a balance is worked at for one name and pair (briefs 31 and 35). Pure.

    A side asked ("LONG" or "SHORT") needs that side's counted rate. No side (a row before the
    open) needs BOTH: the higher decides, which sizes smaller. A needed side without a counted rate
    (its preview failed, was rejected, was dropped as bent, or did not go) counts as full margin,
    rate 1, so one side's rate alone never sizes the row: long 0.30 with no short rate works at 1,
    not 0.30 (architect, brief 35, 2026-11-16).

    Returns {"rate": the rate used, "known": [(rate, preview time ET, side), ...] of the needed
    sides that have one, "missing": the needed sides without one}."""
    sides = (side,) if side is not None else ("LONG", "SHORT")
    known, missing = [], []
    for sd in sides:
        got = _rate_of(name_rates.get(sd), pair) if isinstance(name_rates, Mapping) else None
        if got is None:
            missing.append(sd)
        else:
            known.append((got[0], got[1], sd))
    known.sort(key=lambda k: k[0], reverse=True)
    rate = max([k[0] for k in known] + ([Decimal(1)] if missing else []))
    return {"rate": rate, "known": known, "missing": missing}


def _rate_text(rate: Decimal) -> str:
    return f"{float(rate):.4g}"


def bp_max(bp: Optional[Mapping], price: Optional[Decimal], pb: Playbook,
           name_rates: Optional[Mapping] = None, side: Optional[str] = None) -> dict:
    """The most shares an equal share of buying power buys at `price` (briefs 22 and 31).

    Per balance that counts (balances_counted): floor(balance / the playbook's rank count /
    (price x this name's rate)), the rate from this morning's probe previews against that same
    balance (pair `bp` for buying power, `dt` for day-trading), through rate_need(). A needed side
    without a rate counts at rate 1, full margin; `rate_missing` names it and `rate_known` is False
    (brief 35: before the open both sides are needed). Both balances count: the smaller number decides and
    `decided_by` names it. Not known (never 0, never a guess) without a balance to stand on or a
    price; hidden with --private, because the number gives the balance away. On screen only."""
    ranks = pb.rank_to - pb.rank_from + 1
    out = {"state": "NOT_KNOWN", "shares": None, "decided_by": None, "rate": None, "rate_at_et": None,
           "rate_known": None, "rate_missing": None, "left_out": None, "text": ""}
    which = balances_counted(bp)
    if which["state"] in ("HIDDEN", "NOT_KNOWN"):
        out.update(state=which["state"], text=which["text"])
        return out
    if price is None or price <= 0:
        out["text"] = "Buying power maximum not known: no price for this row."
        return out
    if which["state"] == "NONE":
        out.update(state="OK", shares=0, text=which["text"])
        return out
    per = []
    for key, pair, name in BALANCES:
        if key not in which["use"]:
            continue
        need = rate_need(name_rates, pair, side)
        n = int((which["use"][key] / ranks / (price * need["rate"])).to_integral_value(rounding=ROUND_FLOOR))
        # `rate` is the counted rate the number stands on, None when it stands on full margin.
        on = need["known"][0] if need["known"] and need["known"][0][0] == need["rate"] else None
        per.append({"key": key, "name": name, "shares": n, "need": need, "on": on})
    win = min(per, key=lambda x: x["shares"])
    of = f"a {_share_word(ranks)} of {win['name']} at {price:,.2f}"
    text = f"Buying power allows {win['shares']:,}" + _rate_words(win["need"], win["on"], of)
    for other in per:
        if other is not win:
            # A balance worked without a rate says so even when it does not decide (architect's
            # review 1 of ET PR #41): at its own rate it might have been the smaller.
            text += (f" {other['name'][0].upper()}{other['name'][1:]} alone would allow {other['shares']:,}"
                     f"{_other_words(other['need'], other['on'])}, so {win['name']} decides.")
    if which["left_out"]:
        text += f" {which['text']}"
    missing = sorted({sd for x in per for sd in x["need"]["missing"]})
    out.update(state="OK", shares=win["shares"], decided_by=win["key"],
               rate=_f(win["on"][0]) if win["on"] else None,
               rate_at_et=win["on"][1] if win["on"] else None,
               rate_known=not missing, rate_missing=missing, left_out=which["left_out"], text=text)
    return out


def _when(at: Optional[str]) -> str:
    return f"preview {at[:5]} ET" if at else ""


def _rate_words(need: Mapping, on: Optional[tuple], of: str) -> str:
    """The deciding balance's words after "Buying power allows N" (briefs 31 and 35)."""
    known, missing = need["known"], need["missing"]
    if not missing:
        rate, at, _ = on
        when = f" ({_when(at)})" if at else ""
        return f": {of}, at Schwab's rate of {_rate_text(rate)} for this name{when}."
    if not known:
        return f" at full margin: this name's own rate is not known yet ({of})."
    rate, at, sd = known[0]
    miss = " and ".join(m.lower() for m in missing)
    if on is None:
        # The known side's rate is below full margin: the missing side may need more (brief 35).
        when = f", {_when(at)}" if at else ""
        return (f" at full margin: this name's {miss} rate is not known yet (its {sd.lower()} rate is "
                f"{_rate_text(rate)}{when}; {of}).")
    when = f" ({_when(at)})" if at else ""
    return (f": {of}, at Schwab's {sd.lower()} rate of {_rate_text(rate)} for this name{when}. "
            f"Its {miss} rate is not known yet.")


def _other_words(need: Mapping, on: Optional[tuple]) -> str:
    """What the balance that does not decide stands on, when it is not a full set of rates."""
    if not need["missing"]:
        return ""
    if not need["known"]:
        return " at full margin, its rate not known yet"
    miss = " and ".join(m.lower() for m in need["missing"])
    return f"{' at full margin' if on is None else ''}, its {miss} rate not known yet"


def _estimate_at(risk: Decimal, atr: Decimal, price: Decimal, bp_shares: Optional[int], pb: Playbook) -> dict:
    """One estimate at one risk: shares at the typical, wide and narrow first minute, each through
    size() at the row's price so the ticket's caps hold, and the headline: the smaller of the
    estimate and the buying power maximum, with which one decided."""
    def at(mult: Decimal) -> dict:
        return size(risk, atr * mult, price)
    if pb.estimate_show == "cautious":
        about, fewer, more = at(pb.estimate_wide_atr), None, None
    else:
        about, fewer, more = at(pb.estimate_first_minute_atr), at(pb.estimate_wide_atr), at(pb.estimate_narrow_atr)
    n = about["shares"]
    limited = bp_shares is not None and n is not None and bp_shares < n
    return {"risk": _f(risk), "about": n, "fewer": fewer and fewer["shares"], "more": more and more["shares"],
            "headline": bp_shares if limited else n, "limited_by": "buying_power" if limited else "estimate",
            "capped": next((x["capped"] for x in (about, fewer, more) if x and x["capped"]), None)}


def estimate_row(risk: Optional[Decimal], calm: Optional[bool], atr: Optional[Decimal],
                 price: Optional[Decimal], bp: Optional[Mapping], pb: Playbook,
                 name_rates: Optional[Mapping] = None) -> dict:
    """A row's estimated shares before the 09:30 minute (brief 22). Its own key, row["estimate"],
    never a size: `kind` says "estimate" and nothing that sends reads it.

    State FULL or CALM: `used` holds the estimate at the full risk (on a calm day for the shorts
    only: size.calm_rule "no_longs"). CALM_UNKNOWN: `full`, as the rows do. MISSING: no ATR, no price or
    no risk, said in `text`, never 0. OFF: size.estimate.show is "none". `bp_max` is bp_max() with
    the name's rates and no side (brief 31)."""
    mx = bp_max(bp, price, pb, name_rates)
    out = {"kind": "estimate", "show": pb.estimate_show, "state": None, "calm": calm,
           "used": None, "full": None, "bp_max": mx, "text": ""}
    if pb.estimate_show == "none":
        out.update(state="OFF", text="No share estimate before the 09:30 minute (playbook size.estimate.show is none).")
        return out
    missing = [w for w, v in (("no ATR from Edge Scanner", atr), ("no last price from Edge Scanner", price))
               if v is None or v <= 0]
    if risk is None:
        missing.append("no risk per pick set")
    if missing:
        out.update(state="MISSING", text=f"No estimate: {' and '.join(missing)}.")
        return out
    if calm is None:
        out.update(state="CALM_UNKNOWN", full=_estimate_at(risk, atr, price, mx["shares"], pb),
                   text=f"Calm flag not known: estimates at full ${risk:,.2f}. On a calm day the plan sends no longs.")
        return out
    out.update(state="CALM" if calm else "FULL", used=_estimate_at(risk, atr, price, mx["shares"], pb), text=(
        f"Estimate. Calm day: shorts only, ${risk:,.2f} at risk." if calm
        else f"Estimate. ${risk:,.2f} at risk."))
    return out


def estimate_header(pb: Playbook) -> dict:
    """What every estimate on the screen assumes, said once in the header."""
    ranks = pb.rank_to - pb.rank_from + 1
    bp = ("each name's own margin rate from this morning's Schwab previews (full margin until a name has "
          f"one), and an equal {_share_word(ranks)} of buying power per pick")
    if pb.estimate_show == "none":
        text = f"No share estimates before the 09:30 minute. The buying power maximum uses {bp}."
    elif pb.estimate_show == "cautious":
        text = (f"Estimated shares before the 09:30 minute assume a wide first minute of "
                f"{pb.estimate_wide_atr:g} x ATR (OV's 2026 top 4: three picks in four had a narrower one), {bp}.")
    else:
        text = (f"Estimated shares before the 09:30 minute assume a typical first minute of "
                f"{pb.estimate_first_minute_atr:g} x ATR (OV's 2026 top 4; usually {pb.estimate_narrow_atr:g} to "
                f"{pb.estimate_wide_atr:g} x ATR), {bp}.")
    return {"show": pb.estimate_show, "first_minute_atr": _f(pb.estimate_first_minute_atr),
            "wide_atr": _f(pb.estimate_wide_atr), "narrow_atr": _f(pb.estimate_narrow_atr),
            "per_pick_of": ranks, "text": text}


def buying_power_note(row: Mapping, bp: Optional[Mapping], pb: Playbook,
                      name_rates: Optional[Mapping] = None) -> Optional[dict]:
    """A note on a row with levels whose shares are above the buying power maximum at that side's
    entry, each side with its own rate (brief 31), or None. Display only: the row's shares are NOT
    changed (capping real sizes is ET #38, with Ash's own go). Calm flag not known: the full-size
    shares are checked."""
    sh = row.get("shares") or {}
    shown = sh.get("used") or sh.get("full")
    if not isinstance(shown, Mapping):
        return None
    over = {}
    for k in ("long", "short"):
        side = row.get(k) or {}
        mx = bp_max(bp, to_dec(side.get("entry")), pb, name_rates, k.upper())
        if mx["state"] == "OK" and isinstance(shown.get(k), int) and shown[k] > mx["shares"]:
            over[k] = mx
    if not over:
        return None
    if len(over) == 2 and over["long"]["shares"] == over["short"]["shares"]:
        what = f"{over['long']['shares']:,}"
    else:
        what = " and ".join(f"{m['shares']:,} {k}" for k, m in over.items())
    rate_known = all(m["rate_known"] for m in over.values())
    rates = {k: m["rate"] for k, m in over.items()}
    if any(r is None for r in rates.values()):
        how = "at full margin: this name's own rate is not known yet"
    elif len(set(rates.values())) == 1:
        how = f"at Schwab's rate of {_rate_text(Decimal(str(next(iter(rates.values())))))} for this name"
    else:
        how = "at Schwab's rates of " + " and ".join(f"{_rate_text(Decimal(str(r)))} {k}" for k, r in rates.items())
    text = f"Buying power allows at most {what} {how}."
    left = next((m for m in over.values() if m["left_out"]), None)
    if left:
        text += f" {balances_counted(bp)['text']}"
    return {"long": over["long"]["shares"] if "long" in over else None,
            "short": over["short"]["shares"] if "short" in over else None,
            "rate_known": rate_known, "text": text}


# The 09:26 re-check's sentence parts (ov-picks ov_picks/runner/morning.py compare_picks, joined
# with "; "). Ash, project thread "Explain the 09:26 re-check mismatch", 2026-11-19 00:53:08 UTC:
# "no need for that note on non-top 4 picks".
_RANKED_LIST_PART = re.compile(r"^the re-check's ranked list differs from row (\d+):")
_EARNINGS_LABEL_PART = re.compile(r"^(\S+)'s earnings label is ")


def settled_difference_for_plan(text: Any, rank_to: int, tickers: set) -> Optional[str]:
    """The parts of the 09:26 re-check's difference that touch the plan, or None when none does.

    Dropped: a ranked-list difference whose first changed row is below rank_to (rows 1 to rank_to
    are then the same in both lists), and an earnings label of a name the plan does not hold.
    Every other part stays, and so does a part this code does not know (when unsure, show it).
    No text at all keeps the note ("" here), since Edge Scanner said the re-check differs."""
    if not isinstance(text, str) or not text.strip():
        return ""
    kept = []
    for part in text.split("; "):
        m = _RANKED_LIST_PART.match(part)
        if m and int(m.group(1)) > rank_to:
            continue
        m = _EARNINGS_LABEL_PART.match(part)
        if m and m.group(1).upper() not in tickers:
            continue
        kept.append(part)
    return "; ".join(kept) if kept else None


def build_view(picks: Optional[Mapping], picks_ok_at: Optional[datetime], picks_error: str,
               clock: Optional[Mapping], clock_ok_at: Optional[datetime], clock_error: str,
               risk: Optional[Decimal], now: datetime, pb: Playbook, account: Optional[Mapping] = None,
               rates: Optional[Mapping] = None, fit: Optional[Mapping] = None,
               so_far: Optional[Mapping] = None) -> dict:
    """The whole screen: header facts, the calm flag and one row per pick of the playbook.

    `picks` is Edge Scanner's last good answer from GET /api/v2/ov-picks (scanner/ov_picks_route.py),
    `picks_ok_at` when it came, `picks_error` the last failure ("" when the last ask worked).
    `account` feeds the buying power line (buying_power()); None shows it as not known.
    `rates` is the probe's PreviewRates.today() (brief 31): ratios only, never a dollar amount.
    `fit` turns on the fit-the-account rule (fit.py, Ash's go 2026-11-18 20:00:20 UTC):
    {"account": the unmasked account read, "room_share", "unknown_rate", "reserved": names with a plan
    entry today}. None (the tests of the rows before it) leaves the risk shares as they are.
    `so_far` is {ticker: the 09:30 minute so far} (first_minute_so_far.bars_by_name, Ash 2026-12-01
    22:14:02 UTC): a card still waiting for its own bar is estimated on it. Display only.
    """
    now_et = now.astimezone(ET)
    view = {
        "playbook": {"name": pb.name, "ranks": [pb.rank_from, pb.rank_to],
                     "bar": f"{pb.bar_start_et:%H:%M} ET, {pb.bar_minutes} min",
                     "flat_et": f"{pb.flat_et:%H:%M}", "offset": float(pb.offset),
                     "min_stop_atr": float(pb.min_stop_atr), "calm_rv20_max": float(pb.calm_rv20_max),
                     "calm_rule": pb.calm_rule,
                     "refresh_seconds": pb.picks_every_seconds},
        "now_et": now_et.strftime("%H:%M:%S"), "today_et": now_et.date().isoformat(),
        "state": OK, "message": "", "notes": [], "stale": False,
        "source": {"ok_at_et": None, "age_s": None, "error": picks_error},
        "picks": None,
        "preview": None,
        "risk": {"per_pick": _f(risk)},
        "calm": calm_reading(clock, clock_ok_at, clock_error, now, pb),
        "buying_power": buying_power(account, now),
        "estimate": estimate_header(pb),
        "rows": [],
    }
    src = view["source"]
    if picks is None or picks_ok_at is None:
        view.update(state=NO_ANSWER, message=(
            f"No data: Edge Scanner has not answered yet ({picks_error}). The plan shows nothing "
            "until it does. Check that Edge Scanner is running and EDGE_SCANNER_URL is its LAN address."
            if picks_error else "No data yet: asking Edge Scanner for today's picks."))
        return view
    age = (now - picks_ok_at).total_seconds()
    src.update(ok_at_et=picks_ok_at.astimezone(ET).strftime("%H:%M:%S"), age_s=round(age, 1))
    if age > pb.stale_after_seconds:
        view["stale"] = True
        why = f" The last ask failed: {picks_error}." if picks_error else ""
        view["notes"].append(f"Old data: Edge Scanner last answered {int(age)} s ago, at "
                             f"{src['ok_at_et']} ET. Every number below is from then.{why}")
    if not picks.get("set_up") or picks.get("reason_code"):
        view.update(state=NOT_SET_UP, message=f"Edge Scanner: {picks.get('reason') or 'OV picks are not set up.'}")
        return view
    day = picks.get("day") if isinstance(picks.get("day"), Mapping) else None
    if day is None or not day.get("has_picks"):
        pv = preview_view(picks.get("preview"), now, pb)
        if pv is not None:
            # Display only: the rows stay out of view["rows"] and the state is not OK (brief 21).
            view.update(state=PREVIEW, message=PREVIEW_TEXT, preview=pv)
            for r in pv["rows"]:
                r["estimate"] = estimate_row(risk, view["calm"]["calm"], to_dec(r["atr"]), to_dec(r["last"]),
                                             view["buying_power"], pb, _name_rates(rates, r["ticker"]))
            if fit is not None:
                _estimate_fit(view, pv["rows"], now_et.date(), risk, pb, rates, fit, now, pv["as_of_et"][:5])
            if not pv["rows"]:
                view["notes"].append(f"No name ranked {pb.rank_from} to {pb.rank_to} in the preview as of "
                                     f"{pv['as_of_et'][:5]} ET.")
            if pv["as_of_age_s"] > PREVIEW_OLD_AFTER_S:
                view["notes"].append(f"No newer preview has come since {pv['as_of_et'][:5]} ET.")
            return view
        why = (day or {}).get("reason") or "no picks for the day."
        view.update(state=NO_PICKS, message=f"No picks yet: {why} Picks freeze at 09:25 ET.")
        return view
    try:
        trading_date = date.fromisoformat(str(day.get("trading_date")))
    except ValueError:
        view.update(state=NO_PICKS, message="Edge Scanner's answer has no usable trading date. No plan.")
        return view
    if trading_date != now_et.date():
        view.update(state=NOT_TODAY, message=(
            f"Edge Scanner's latest picks are for {trading_date}, not today ({now_et.date()}). "
            "No plan: today's picks freeze at 09:25 ET on a trading day."))
        return view
    view["picks"] = {"trading_date": trading_date.isoformat(), "frozen_at_et": _et_text(day.get("frozen_at")),
                     "late": bool(day.get("late")), "shadow": bool(day.get("shadow")),
                     "warmup_state": day.get("warmup_state")}
    if day.get("late"):
        view["notes"].append("The picks are late: the first scan ran after 09:25 ET.")
    if day.get("warmup_state") == "NOT_READY":
        view["notes"].append(f"The module's warmup was not ready: {day.get('warmup_reason') or 'no reason given'}.")
    rows = [r for r in day.get("picks") or [] if isinstance(r, Mapping)
            and isinstance(r.get("rank"), int) and pb.rank_from <= r["rank"] <= pb.rank_to]
    if day.get("settled_state") == "SETTLED_DIFF":
        diff = settled_difference_for_plan(day.get("settled_difference"), pb.rank_to,
                                           {str(r.get("ticker") or "").upper() for r in rows})
        if diff is not None:
            view["notes"].append(f"The 09:26 re-check differs: {diff}".strip())
    if not rows:
        view.update(state=NO_PICKS, message=f"No pick ranked {pb.rank_from} to {pb.rank_to} today.")
        return view
    if view["stale"]:
        view["state"] = STALE
    view["rows"] = [build_row(r, trading_date, now, risk, view["calm"]["calm"], pb, view["buying_power"], rates)
                    for r in rows]
    if fit is not None:
        from . import fit as fit_mod
        acct = buying_power(fit.get("account"), now)
        # Copies from before the fit (fit.apply writes the fitted shares into each side) for the
        # estimate below, which fits the waiting rows beside these.
        unfitted = [copy.deepcopy(b) for b in view["rows"] if b["bar"]["state"] not in ESTIMATE_ROW_STATES]
        view["fit"] = fit_mod.apply(view["rows"], acct, rates, pb.rank_to - pb.rank_from + 1,
                                    fit.get("room_share", fit_mod.ROOM_SHARE_DEFAULT),
                                    fit.get("unknown_rate", fit_mod.UNKNOWN_RATE_DEFAULT),
                                    fit.get("reserved") or (), balances_counted)
        # Rows still waiting for their 09:30 bar get the estimate that Place all 4 would size
        # (estimate_fit.py, Ash's pick 2026-11-19 14:19:00 UTC).
        waiting = [{"rank": b.get("rank"), "ticker": b.get("ticker"), "atr": b.get("atr"),
                    "last": _f(to_dec((a.get("levels") or {}).get("last"))) if isinstance(a.get("levels"), Mapping) else None,
                    "so_far": (so_far or {}).get(str(b.get("ticker") or "").upper())
                    if b["bar"]["state"] != WAITING else None,
                    "_row": b}
                   for a, b in zip(rows, view["rows"]) if b["bar"]["state"] in ESTIMATE_ROW_STATES]
        if waiting:
            _estimate_fit(view, waiting, trading_date, risk, pb, rates, fit, now, None, unfitted)
            for w in waiting:
                w["_row"]["estimate_fit"] = w.pop("estimate_fit", None)
                w.pop("_row")
    return view


def _estimate_fit(view: dict, rows: list, trading_date: date, risk: Optional[Decimal], pb: Playbook,
                  rates: Optional[Mapping], fit: Mapping, now: datetime, as_of_et: Optional[str],
                  fixed: list = ()) -> None:
    """Each of `rows` gets row["estimate_fit"] and the view gets the meter's header (estimate_fit.py).
    Display only: nothing that sends reads either key."""
    from . import estimate_fit
    view["estimate_fit"] = estimate_fit.apply(
        rows, trading_date, risk, view["calm"]["calm"], pb, view["buying_power"], rates, fit,
        buying_power(fit.get("account"), now), pb.rank_to - pb.rank_from + 1, build_row, balances_counted,
        as_of_et=as_of_et, fixed=tuple(fixed))
