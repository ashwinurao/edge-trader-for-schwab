# Contributing to Edge Trader for Schwab

Thanks for helping. Bug reports, fixes and features are all welcome. This page covers how to set up,
what to test, and what a pull request needs before it can be merged.

**Security problems:** please do not open a public issue. Follow [SECURITY.md](SECURITY.md) and use
GitHub's private vulnerability reporting.

## What the project cares about

These decide most review questions:

1. **Every order is the user's click.** Nothing places, replaces or cancels an order on its own: no
   automation, no retries of an order request, no background jobs that trade. There are three
   exceptions, each the user's opt-in. "Auto B/E 1R", chosen per ticket: it moves that
   ticket's own fixed stop to break-even once at +1R, never loosens a stop and is never retried.
   "Send when hit", ticked per spread stop (upstream v1.3.0, `companion/spreads/spread_stop.py`;
   allowed in this fork by Ash on 2026-11-09, fork PR #12): when the app-watched stop fires, the app
   sends that spread's close once, only while it runs, never retried. The armed plan (OV entries
   Step 6, `companion/plan_auto/`, `EDGE_TRADER_PLAN_AUTO=1`), armed for one day by the user's Arm
   click that shows its bounds and size: from 09:31 ET it sends that day's Opening plan break entries (a name the user swapped in between
   09:25 and 09:30 ET included, never the one swapped out; Ash, 2026-12-17 13:14:57 UTC)
   at the size of that click (1 share, or at Full each card's shares, never above the risk's shares;
   Ash's pick "Full for clicks and Arm", 2026-11-19 22:05:02 UTC) with the 5% target and the stop, all picks of one reading at once (one hold per name on Trader's order lock, `companion/send_gate.py`;
   Ash's go "do all 5", 2026-11-19 17:02:46 UTC), a pick through its trigger but inside its limit as a
   LIMIT at the limit, and cancels one that has not filled after the pullback wait or at the end of the
   fast watch, or (calm SPY day: no longs, shorts at the full risk; Ash, 2026-11-19 22:33:09 UTC) a
   short that has not triggered once the long trigger trades first, once per order. With its own switch on (`EDGE_TRADER_PLAN_AUTO_FLIP=1`, Step 7,
   `companion/plan_auto/flip.py`) it may also cancel its own resting, untriggered entry and place
   the other side (a flip, at most 3 a row a day, counted with the Flip button) or the same side
   from a moved 09:30 bar (a re-level, at most once a pick a day), each only after Schwab confirms
   the cancel with nothing filled, so never two entries at once. It never retries, exits or moves a
   stop, and chases only with Step 8's own switch; one Disarm click stops it, so does a Flat all
   click (before Flat all builds its list), and an unclear answer, a 429 or a reached bound disarms
   it. It arms only at the 1-share size stage. A Place, Flip or Cancel click on a row makes that
   row the user's for the day, and the plan never acts on it again (`PlanDesk._put_click`). Its
   capped chase (Step 8, `EDGE_TRADER_PLAN_AUTO_CHASE=1`) sends, for a pick already at or past its
   trigger, one 1-share limit entry at the trigger plus the cap with its stop attached, once per
   pick a day; the plan cancels it like its other entries. With its early rest on
   (`EDGE_TRADER_PLAN_EARLY_REST=1`; Ash's go 2026-12-02 15:28:41 UTC, time 09:30:59 picked
   15:43:23 UTC) it sends the same entry from 09:30:59 ET on the first minute so far from Edge
   Scanner's trade prints, so it rests before the minute ends; the 09:30 bar then moves it only
   through Step 7's re-level. Like Place, they never take the other
   side of a name the user trades by hand (brief 25, `companion/plan_side.py`). When the user takes
   the other side of a name after the plan's own entry already rests there, the plan cancels that
   unfilled entry (Step 6's cancel, once per order) and leaves the pick for the day; it never cancels
   an entry the user clicked (brief 30, `companion/plan_auto/beside.py`; Ash's card pick
   2026-11-14 04:15:56 UTC). Ash's go for this exception
   is quoted in the pull request that adds it. Any other change that would act without a click will
   not be merged. No order request (place, replace, cancel, preview) is ever tried again. Only two
   reads of the order path are: the click's quote and a read of one order are sent once more, at
   once, when Schwab drops the connection before any answer (reset, aborted, refused), never after a
   timeout or an HTTP answer and never during a 429 pause (`companion/read_retry.py`, brief 26, Ash's
   go 2026-11-13 20:01 UTC). The poller never tries again.
2. **Protection is never removed first.** Exits change in place with one replace request, including
   Close, which replaces the working stop with a market order. Never cancel the stop and then send
   a new order, and never cancel an exit until the close has filled. A new exit next to working
   exits may be rejected as oversold with the old exits still working (seen 2026-11-06 on shorts,
   Ash's approval is in that PR): HTTP 201 does not mean accepted, so read the order's status. A new
   entry's status is read about 0.3 s and 1 s after its 201 (`Trader._read_after_send`).
3. **An incomplete view never looks complete.** P&L carries its coverage (matched, estimated,
   unresolved, stale); unknown is never shown as zero; a stale connection disables order buttons.
4. **When unsure, refuse.** An order with an unclear outcome blocks further orders for that symbol
   until Schwab confirms it or the user presses Resolve. An option counts as its underlying
   (`trading._name`), so an unclear option also blocks the stock and its other contracts.
5. **REST for orders, the order list and the account.** Schwab's streamer is used for quotes only
   (`companion/quote_stream.py`, `EDGE_TRADER_QUOTE_STREAM`, default `on`): Ash's pick "Stream
   quotes + fill doorbell", project thread, 2026-11-23 20:44:39 UTC, after his words at 19:53 UTC:
   "ignore the other app, it wont use this schwab connection". Upstream's rule was REST only (Schwab
   allows one streamer per user and another app may hold it). A stream quote stands in for a REST
   quote only while the stream is live and has a full quote for every symbol; anything else is REST.
   The stream's `ACCT_ACTIVITY` events only make the REST order list read sooner (`Poller.ring`); the
   order's state always comes from REST.
6. **Local first.** The server listens on `127.0.0.1` only. A new network call needs an issue first.
7. **Small and focused.** One pull request, one change.

## Setting up

Requirements: Python 3.11 or newer. On Windows, run `setup.bat` once and `launch.bat` to start. By hand:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env            # your own Schwab app key and secret
.venv/bin/python -m companion.login
.venv/bin/python -m companion
```

A new install is always empty. For UI work without a Schwab account, `python -m companion --demo`
shows invented data, never connects to Schwab, refuses every order action and keeps its own throwaway
database (`data/demo.db`). `scripts/capture_screenshots.py` retakes the README screenshots from it.

**Never use or commit real data**: not in tests, fixtures, screenshots or issues.

## Tests

CI runs these on every pull request, and they must pass:

```bash
python -m pytest -q
```

What to add:

- **A fix:** a test that fails without it.
- **Order logic** (`companion/trading.py`, `companion/bracket.py`): tests against the fake broker in
  `tests/test_trading.py` (`Broker` simulates working orders, fills and replaces; `oversold=True`
  is the rejection Schwab gave on 2026-11-06, and the default `auto_cancel` is the older
  cancel-on-new-order assumption). Cover the unhappy paths: no answer, HTTP 5xx, HTTP 201 then
  rejected, partial fills, a position that changed in between.
- **P&L** (`companion/pnl.py`): fills with hand-worked expected values.
- **A UI change:** a screenshot from `--demo` in the pull request.

## Where things live

- `companion/schwab.py`: the Schwab clients (built on [Schwabdev](https://github.com/tylerebowers/Schwabdev)),
  each with an allowlist of the API methods it may call.
- `companion/poller.py`: the polling threads and their shared request budget: the main loop, and the
  order lane (the account and today's order list on their own Schwab client, `LANE`).
- `companion/view.py`, `companion/orders.py`, `companion/pnl.py`: dashboard state, order trees, the FIFO ledger.
- `companion/bracket.py`: sizing and the bracket order. `companion/trading.py`: every order action.
- `companion/break_entry.py`: the Break entry (a stop-limit entry with its stop attached, OV entries
  Step 3): its start numbers, the 1-share cap, the 5-second quote rule and `build_request()`, the
  request shape the Opening plan buttons use. Off unless `EDGE_TRADER_BREAK_ENTRY=1`.
- `companion/plan_auto/`: the armed plan (OV entries Step 6, rule 1's third exception): `arming.py`
  (the Arm window, refusals and bounds), `executor.py` (the worker thread, the panel and its routes),
  `handlers.py` (one handler per decision kind; Steps 7 and 8 add theirs), `flip.py` (Step 7: the
  automatic flip and re-level, behind `EDGE_TRADER_PLAN_AUTO_FLIP=1`), `beside.py` (brief 30: it
  cancels its own resting entry when the user takes the other side of that name). It sends and cancels only
  through `companion/plan_entries.py` and so through `Trader.submit` and `Trader.cancel_entry`.
- `companion/opening_plan/overrides.py`: the pick swap (Ash, 2026-12-17 13:14:57 UTC): from 09:25:00 to
  09:30:00 ET one OV-ranked name takes a card's place for the day, recorded in the settings store, and
  the armed plan sends it (never the swapped-out name). It places and cancels nothing itself; its only
  call out is `POST /api/v2/ov-picks/plan-names` to Edge Scanner on your click (`feed.Feed.post_names`).
- `companion/opening_plan/`: the Opening plan. `plan.py` builds the view, `fit.py` fits each row's
  shares to the account, `bars.py` reads the charts' 1-minute bars from Edge Scanner (Alpaca, no Schwab call), `routes.py`
  serves the A1 page (`static/opening_plan_a1.html`), the table (`static/opening_plan.html`) and the
  vendored chart library (`static/vendor/`, see its `VENDORED.md`). It imports no order code.
- `companion/plan_entries.py`, `companion/plan_flat.py`: the plan's clicks (Place, Place all 4, Cancel,
  Flip, Chase, Take; Flat all, Flatten, Cancel stop), each through `Trader.submit` or `Trader.cancel_entry`.
- `companion/schwab_blocks.py`: the names Schwab takes no online opening order for today, from a
  preview's reject or a rejected order's words (`BLOCK_TEXTS`). The plan's clicks and the armed plan
  refuse them. A new text joins `BLOCK_TEXTS` only once Schwab has been seen to send it.
- `companion/plan_side.py`, `companion/plan_close.py`: the Opening plan beside your own trades on the
  same name (brief 25): which side you are on, which shares are the plan's (told apart by the plan's
  own stop and its 5% target), and Flat all's close of only the plan's shares, inside Trader's
  one-at-a-time lock: the close, cancelling a part-filled entry's rest before it, resizing the plan's
  stop to every filled share, and cancelling a target Schwab left working.
- `companion/app.py`: the local FastAPI server. `companion/static/index.html`: the whole UI.
- `companion/floating.py`: the always-on-top windows (pywebview).

## Pull requests

- Branch from `main` and keep the change focused.
- Fill in every section of the pull request template; write "None" rather than deleting one.
  Agents also follow [CLAUDE.md](CLAUDE.md).
- Describe what changed and why, and how you tested it.
- Say so if the change adds a dependency, a network call, file access outside the app folder, or a
  database change. New dependencies need a reason.
- Never include `.env` files, tokens, account numbers, databases or real screenshots.

## Code style

Match the code around you. Comments explain why something is done, not what the next line does.
User-facing text is plain and specific: say what happened and what to do next.

## Questions

Ask in [Discussions](https://github.com/simonro/edge-trader-for-schwab/discussions). Never paste real
account details.
