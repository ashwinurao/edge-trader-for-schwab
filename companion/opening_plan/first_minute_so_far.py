"""The 09:30 minute so far, for the estimated shares during the first minute. Pure, no I/O.

Ash, project thread "Update plan shares live in the first minute", 2026-12-01 22:14:02 UTC: "during
the first minute after open, can the opening plan continuosuly update the shares count top right
with the latest figure based on the 1st min range known so far? it can update every 2-3 secs ...
since our risk will be the full 1st min bar, when there is an update to the price breaking top or
bottom of the bar within that 1st min it can update.. this is only needed during the first min
after open".

Where the minute comes from: the A1 charts' bars (bars.py), Edge Scanner's Alpaca 1-minute bars with
the minute still forming (Alpaca's own bar widened by the latest trade, Edge Scanner's
scanner/plan_bars.py). The A1 page asks for them every 2 s, and the view reads the last answer the
charts got (Bars.peek), so this adds no Schwab call and no Edge Scanner call. Its high and low move
only when a trade breaks them, so the estimate moves when the price breaks the top or the bottom.

When: from the bar's start (playbook bar_start_et, 09:30:00 ET) and before UNTIL_MINUTES after it,
and only for a card that has no 09:30 bar of its own from Edge Scanner yet (plan.py decides that).
Ash asked for the first minute; after 09:31:00 the same bar, now whole, stays the best estimate for
the few seconds until Edge Scanner's own bar comes, so the card does not jump back to the typical
bar in between. UNTIL_MINUTES = 5 matches Edge Scanner's snapshot asks, which stop at 09:35 ET
(its PR #45).

An answer older than MAX_AGE_S is not used (the card falls back to the typical bar, estimate_fit.py):
10 s, the age the A1 page's own price line accepts (opening_plan_a1.html livePrice).

Display only, like every estimate: plan.py puts the bar on the waiting rows for estimate_fit.py,
never in a row's own bar, sides or shares, so nothing that sends an order reads it.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping, Optional

from .bars import et_epoch
from .plan import ET

MAX_AGE_S = 10.0
UNTIL_MINUTES = 5


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def bars_by_name(answer: Optional[Mapping], now: datetime, pb) -> dict:
    """{ticker: {open, high, low, close, forming, as_of_et}} of each name's 09:30 bar so far in a
    bars answer ({"bars": {ticker: {"bars": [...], "at_et", "age_s", "error"}}}, bars.Bars or
    bars.demo_bars), or {} outside the window. A name with no usable 09:30 bar, or an answer older
    than MAX_AGE_S, is left out."""
    now_et = now.astimezone(ET)
    start = datetime.combine(now_et.date(), pb.bar_start_et, tzinfo=ET)
    if not start <= now_et < start + timedelta(minutes=UNTIL_MINUTES):
        return {}
    names = (answer or {}).get("bars") if isinstance(answer, Mapping) else None
    if not isinstance(names, Mapping):
        return {}
    t930 = et_epoch(start)
    out = {}
    for ticker, got in names.items():
        if not isinstance(got, Mapping) or not _num(got.get("age_s")) or got["age_s"] > MAX_AGE_S:
            continue
        bar = next((b for b in got.get("bars") or [] if isinstance(b, Mapping) and b.get("time") == t930), None)
        if bar is None or not all(_num(bar.get(k)) for k in ("open", "high", "low", "close")):
            continue
        if not 0 < bar["low"] <= bar["high"]:
            continue
        out[str(ticker).upper()] = {"open": float(bar["open"]), "high": float(bar["high"]),
                                    "low": float(bar["low"]), "close": float(bar["close"]),
                                    "forming": bar.get("forming") is True, "as_of_et": got.get("at_et")}
    return out
