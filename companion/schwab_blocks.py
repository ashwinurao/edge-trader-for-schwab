"""Names Schwab will not take an online opening order for today, from its own words.

The open of 2026-12-16: Schwab rejected every opening order for CBRS, the armed plan's and five
Place clicks, with "Opening transactions for this security must be placed with a broker. Contact
us at 1-800-...". The opening probe's previews (companion/open_probe.py) had got the same answer
10 times from 09:01 ET, but nothing read a preview's reject, so the plan sent it and Place let the
clicks go. Ash's card pick "All three fixes" (Edge Trader project thread, 2026-12-16 21:54:50 UTC):
"preview rejections block a name".

A name is blocked for the rest of the ET day when Schwab gave one of BLOCK_TEXTS:
- as a reject of one of today's previews of it, either side (preview_rates.PreviewRates.reject_texts);
- or as the statusDescription of a rejected order of it (note(), from the Opening plan's rows).
Schwab's words name the security, not a side, so both sides are blocked. While blocked, Place,
Flip, Chase and the armed plan send nothing for the name and say why (plan_entries.py).

Only texts that say the account cannot open the name online count. A reject about the price
("The stop price must be above the current ask ..."), the account's own position ("... not allowed
to create boxed positions") or a manual review word never blocks: those change within seconds or
depend on what the user holds. A new text joins BLOCK_TEXTS only once Schwab has been seen to send
it, named here with the day it was seen. In memory: a restart forgets an order's block until the
next reject, and the previews' blocks come back with the next probe window.
"""
from __future__ import annotations

import threading
from datetime import date, datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

# Lower case, matched as a part of Schwab's text. Seen: 2026-12-16, CBRS (previews and orders).
BLOCK_TEXTS = ("opening transactions for this security must be placed with a broker",)
MAX_TEXT = 200          # the words kept and shown, as preview_rates keeps them


def blocking(text) -> bool:
    """Does this Schwab text say the account cannot open the name online?"""
    t = " ".join(str(text or "").lower().split())
    return any(b in t for b in BLOCK_TEXTS)


def refusal(ticker: str, said: str) -> str:
    """The words a refused click or plan send shows."""
    return (f"Schwab takes no online opening orders for {ticker} today. It said: \"{said}\" "
            "Nothing was sent. The plan leaves this name.")


class NameBlocks:
    """Today's blocked names. Thread safe: the order list notes, every click and the armed plan read."""

    def __init__(self, reject_texts: Optional[Callable[[str, datetime], list]] = None) -> None:
        """`reject_texts(symbol, when)` gives the reject texts of today's previews of a symbol
        (PreviewRates.reject_texts), or None when no previews are read."""
        self._lock = threading.Lock()
        self._day: Optional[date] = None
        self._noted: dict[str, str] = {}
        self._reject_texts = reject_texts

    def note(self, ticker: str, text, when: datetime) -> bool:
        """Keep a rejected order's text when it blocks. Returns True when the name is (now) blocked by it."""
        if not blocking(text):
            return False
        day = when.astimezone(ET).date()
        with self._lock:
            if self._day != day:
                self._day, self._noted = day, {}
            self._noted.setdefault(str(ticker or "").upper().strip(), " ".join(str(text).split())[:MAX_TEXT])
        return True

    def why(self, ticker: str, when: datetime) -> str:
        """Schwab's own blocking words for this name today, or "" when it is not blocked. A preview
        store that fails to read blocks nothing (the order's own reject still does)."""
        t = str(ticker or "").upper().strip()
        day = when.astimezone(ET).date()
        with self._lock:
            if self._day == day and t in self._noted:
                return self._noted[t]
        if self._reject_texts is None or not t:
            return ""
        try:
            texts = self._reject_texts(t, when) or []
        except Exception:
            return ""
        said = next((x for x in texts if blocking(x)), None)
        return " ".join(str(said).split())[:MAX_TEXT] if said else ""
