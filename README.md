# Edge Trader for Schwab

[![CI](https://github.com/simonro/edge-trader-for-schwab/actions/workflows/ci.yml/badge.svg)](https://github.com/simonro/edge-trader-for-schwab/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/simonro/edge-trader-for-schwab)](https://github.com/simonro/edge-trader-for-schwab/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Watch the walkthrough on YouTube](https://img.shields.io/badge/YouTube-Watch_the_walkthrough-FF0000?logo=youtube&logoColor=white)](https://youtu.be/41VQNmCN2r4)

A local day-trading dashboard and one-click order ticket for a Charles Schwab account, built on the
Schwab Trader API. It shows your open positions with live R, open and realized P&L and every working
order, and lets you enter a fully protected bracket (entry, stop and target, sized from the dollars you
want to risk) and manage it with one click: stop to break-even, move the stop, trail it, replace the
target, take partials, cancel or close. It runs on your own computer, next to thinkorswim or your charts.

- **Your data stays on your computer.** No account with us, no cloud, no telemetry. The app talks only to Schwab.
- **Every order is your click.** No signals, no auto-trading. Two exceptions, both opt-in per trade: pick "Auto B/E 1R" on the ticket and the app moves that trade's stop to break-even once, when price reaches +1R; tick "Send when hit" on a spread's stop and the app sends that spread's close once, when the stop is reached.
- **Protection first.** Entries go in as one Schwab bracket, so the stop and target live at Schwab even if the app or your PC is off. Leaving out the stop is possible only when you size by quantity, and the ticket asks you to confirm it every time.
- **Honest numbers.** P&L comes from your own fills, and anything incomplete is labeled as such, never shown as complete.
- **Free and MIT licensed.** No paid tier.

**[Quick start](#quick-start)** · **[Your Schwab app](#your-schwab-app)** · **[Releases](https://github.com/simonro/edge-trader-for-schwab/releases)** · **[Privacy](#privacy-and-your-data)**

**What this is not:** not financial advice, not a signal service, not affiliated with or endorsed by
Charles Schwab. Every screenshot below is invented demo data, not anyone's real account.

![The dashboard: day trades on the left, the selected trade with its R ruler and actions in the middle, the New trade ticket on the right](docs/screenshot-dashboard.png)

[![Watch on YouTube: This Free Tool Is a Game Changer for thinkorswim Day Traders](docs/video-thumbnail.jpg)](https://youtu.be/41VQNmCN2r4)

**[Watch the walkthrough first](https://youtu.be/41VQNmCN2r4)** on the Tape to Edge YouTube channel: a full tour on a live account, from sizing the shares from your risk and sending the bracket to partials that rebuild your stop and target, then the setup and the limits.

## Built on Schwabdev

Edge Trader connects to Schwab through **[Schwabdev](https://github.com/tylerebowers/Schwabdev)** by
**Tyler Bowers** (MIT licence), the Python client for the Schwab Trader API. Schwabdev handles the
Schwab sign-in (OAuth), the token refresh and the API calls. Thank you, Tyler. If Edge Trader is useful
to you, consider starring Schwabdev too.

## Privacy and your data

Edge Trader runs on your own computer and listens on `127.0.0.1` only (requests with any other host
name are refused). It needs no account and sends no telemetry.

### What stays local

- Your Schwab tokens (`~/.schwabdev/tokens.db`, managed by Schwabdev) and your app key and secret (`.env`).
- Everything the app records: positions, orders, fills, the action log and your settings, in `data/companion.db`.
  Your fills (without the account number) can be read at `/api/fills` by apps that reach Edge Trader's
  address, such as Trading Journal AI on the same server (see "Running on a home server").
- A record of every network call in `data/netlog/YYYY-MM-DD.jsonl` (UTC date, one JSON line each,
  `companion/netlog.py`). An `answer` line per HTTP answer (Schwab, Edge Scanner, GitHub): the path with
  account and order ids removed, the status, the time on the wire and the vendor's own clock. A `call`
  line per call as the app sees it: who asked (the poller, a ticket click, the status reads after a send,
  Auto B/E, the armed Opening plan), what it waited on before it went out (the 429 pause, the poller's limiter, Schwabdev's lock
  and token check), the time on the wire, the body, the error class and, for quotes, how old Schwab's
  quote was when it arrived: the poller's quotes and the quote a ticket or plan send reads just before its order. An `inflight` line when a call is still open after 2, 5, 10, 30 and 60 s, a
  `skip` line for a read the 429 pause held back or a poll that gave way to busy order traffic (reason
  `light`, `after_burst`, `reserve`, `held` or `minute_full`, `companion/poll_budget.py`), `pause` lines for the
  pause's start and end, a `token` line when a call sees the access token renewed, and once a minute a `lag` line (how late a thread and the
  web server wake, CPU, memory, the token's time left, and the count, p95 and slowest time of each route
  the screens poll that minute).
  Each click on a ticket, position, spread or Opening plan button gets a `route` line with its duration and
  an id that its `call` lines carry too, so a click and its Schwab calls line up. A read the screens poll
  (the state every second, fills, the Opening plan) gets its own `route` line only when it takes 100 ms or
  more or does not answer 200. An order action that sends nothing, Opening plan Place, Cancel and Flip
  included, writes a `refusal` line with the message you saw, its digits replaced by `#`. Call and answer
  lines use the same fields as Edge Scanner's record. No tokens, keys, account numbers, request or answer
  bodies, order prices or sizes. Nothing in the app reads it back to decide anything. About 40 MB a day
  while the app runs (most of it the poller's account and order reads, all day), plus about 1 MB for each
  hour a position or working order is quoted and about 1.4 MB for each hour the Opening plan page reads
  Edge Scanner. The shadow log's open-tape reads add about 0.65 MB a day (two `call` and `answer` lines
  a second from 09:29 to 09:36 ET, about 790 bytes a read). Nothing deletes it yet.
  `GET /api/netlog/summary` shows, from memory, each vendor and endpoint's count, errors and p50/p95/max
  times for the last 5 minutes and since 09:25 ET, the calls in flight, the pause and the last lag line.
- Warnings and errors in `data/logs/edge-trader-YYYY-MM-DD.log` (UTC date). `data/companion.log` already
  keeps INFO and above in the same data folder, which a rebuild on a home server keeps. This file adds one
  file per day and the web server's own errors, which otherwise reach only the container's log, and a
  rebuild deletes that.

### What leaves your computer

- **Schwab** (`api.schwabapi.com`): the Trader API calls that read your account and send the orders you click.
- **GitHub** (`api.github.com`), once a day: a check for a newer Edge Trader release. It only shows a
  notice; it never downloads or installs anything. Turn it off with `EDGE_TRADER_NO_UPDATE_CHECK=1` in `.env`.
- **Google Fonts**: the page loads the Inter and JetBrains Mono fonts. Offline it falls back to system fonts.
- **Edge Scanner, only if you set `EDGE_SCANNER_URL`** (off by default): the Opening plan screen reads
  Edge Scanner's OV picks (`GET /api/v2/ov-picks`, at most every 2 seconds) and its clock
  (`GET /api/v2/clock`, for SPY RV20, at most once a minute) on your LAN, only while the screen is open,
  and on weekdays from 09:29 to 09:36 ET when the shadow log is on (`EDGE_TRADER_SHADOW=1`, below).
  The shadow log also reads Edge Scanner's open tape (`GET /api/v2/ov-picks/open-tape`, at most every
  0.25 seconds with a 0.5 second time limit, from 09:29 to 09:36 ET only; Edge Scanner answers from
  memory and asks Alpaca for nothing more).
  Each read carries `X-Edge-App: edge-trader` and the call's id in `X-Edge-Req`, so Edge Scanner's own
  record can name it. The armed plan (`EDGE_TRADER_PLAN_AUTO=1`, below) reads the same open tape through
  the same reader, so with the shadow log on as well it is still at most one read every 0.25 seconds:
  once when its Arm dialog opens and once at the Arm click, then, only while armed, from 09:31:00 ET to
  the end of the watch (at the latest 09:35:45 ET). Before each send it also checks the pick's row against the
  last OV picks answer that the Opening plan screen or the shadow log fetched. It never asks Edge Scanner's
  picks route itself.
  The one write to Edge Scanner is the pick swap (below): `POST /api/v2/ov-picks/plan-names`, only on your
  click of a swap or its reset, between 09:25:00 and 09:30:00 ET. It sends the day and the swapped-in
  ticker names (no account data) and asks Edge Scanner to record those names' first minute too.
- **The Opening plan's charts, only while its A1 screen is open** (with `EDGE_SCANNER_URL` set, never in
  `--demo`): Edge Scanner's `GET /api/v2/ov-picks/plan-bars` for the four picks, every 2 s, one ask at a
  time with a 3 s time limit, over the LAN (`companion/opening_plan/bars.py`). Edge Scanner answers with
  today's 1-minute Alpaca bars from 08:30 to 11:00 ET and the forming minute (its `scanner/plan_bars.py`).
  The charts make no Schwab call, so they never queue in front of the poller's order-list read. After a
  failed ask the next waits 5 s, then 10, 20, 40, 60, and the chart keeps its last bars with the error.
  Each ask writes a netlog `call` line (vendor `edge_scanner`). Until 2026-11-23 these bars came from
  Schwab's price history on the poller's client; on that day its HTTP 500s held the order list up to a
  minute old and the plan refused to send. The chart library (TradingView's lightweight-charts 4.2.3,
  Apache-2.0) is in the repo and served by Edge Trader; the page loads nothing from the internet.
- **Schwab's quote streamer, unless you set `EDGE_TRADER_QUOTE_STREAM=off`** (never in `--demo`): one
  websocket to the streamer address Schwab names in `userPreference` (read once per start), with
  `LEVELONE_EQUITIES` quotes for the stocks the app marks (open positions and working orders) and, in
  the opening probe's windows, the day's Opening plan symbols. It asks for quote fields only (bid, ask,
  last, volume, close, change, mark, quote and trade times), and `ACCT_ACTIVITY` (order and fill events,
  used only as a signal to read the order list); it never sends, changes or cancels an order. Its own
  Schwab client allows only what schwabdev's stream reads (the tokens and the streamer info). While it
  is live and has every symbol, its quotes are the marks and the REST quotes call is not made
  (`companion/quote_stream.py`). See "Schwab's quote stream" below.
- **Opening probe, only if you set `EDGE_TRADER_OPEN_PROBE=1`** (off by default, never in `--demo`):
  around the open it reads Schwab quotes and previews Break orders, and **sends no order**. Its own
  Schwab client allows only `quotes` and `preview_order`; every other call raises an error. Windows are ET,
  weekdays, from `companion/open_probe.json` (default 09:05:00 to 09:07:30, 09:15:00 to 09:17:30 and
  09:26:30 to 09:40:00). Every 5 seconds it asks one quote for the day's Opening plan symbols (ranks 1 to 4,
  at most 6; before the 09:25 freeze, the plan's preview picks) plus SPY. At 09:05:30, 09:06:00, 09:06:30
  and 09:07:00, again at 09:15:30, 09:16:00, 09:16:30 and 09:17:00, and at 09:27:00, 09:27:30,
  09:28:00, 09:28:30, 09:29:30, 09:30:02, 09:31:02, 09:32:00, 09:33:00 and 09:35:00 it previews a long and a
  short Break order for one pick, the next in rank order each time, so ranks 1 to 4 are covered both sides
  twice before the freeze, once before the open and again after it (SPY when there are no picks). Long: trigger = ask + the larger of
  5 cents and 0.2%, stop = trigger - 1% of the price. Short (`SELL_SHORT`): trigger = bid - the same step,
  stop = trigger + 1%. Each order is built at 1 share by the ticket's own builders (the Break entry stays
  capped at 1 share), then a copy with 100 shares in every leg (`preview_shares`) is previewed, so Schwab's
  numbers are readable. At most 2 previews per time and 24 per window. It writes `kind: "probe"` lines to
  `data/netlog/`: Schwab's quote and trade times and their age when the answer arrived, bid, ask, last, the
  wire time, and for a preview: the order's own side, type, quantity, trigger, limit and stop; the status
  word; the texts of Schwab's rejects, warns, alerts, accepts and reviews (rule name and message), so a
  hard-to-borrow or not-shortable answer is there word for word; on a refused preview the texts of its
  message and errors; `keys`, the dotted key names of Schwab's answer (names only, never a value; a key
  that looks like an account number or hash shows as `{id}`); the order value and the projected commission
  and fees with the path each was read from; and the requirement rates `bp_rate`, `af_rate` and
  `dt_rate` = (the account's buying power, available funds or day-trading buying power before, minus
  Schwab's projected buying power, available funds or intraday buying power) / the order value, with the
  two fields each came from. The "before" value is the account read the app already makes
  every 5 seconds; older than 30 seconds gives no rate and says why. A pairing is taken only when its rate is
  from -0.05 to 5 (an opening order never adds buying power); otherwise the next balance is tried, and when
  none fits the line says "negative" or "above 5" for each, never the number. In every text it writes from
  Schwab, a number after a `$` and any number of 4 or more digits becomes `{n}`, so a "not enough buying
  power" text never carries a balance; "100%" or "12.5" stay. **No balance, equity or buying power in
  dollars is ever written**, and nothing else from the answer (it holds the account number). No retries:
  any 429, or the app's own 429 pause, stops it for the rest of the window. About 182 Schwab requests in
  the 09:26:30 window (162 quote calls and 20 previews in 13.5 minutes) and about 38 in each window before
  the freeze (30 quote calls and 8 previews in 2.5 minutes), at most, on the same Schwab app limit as
  everything else. **The probe's calls count in the app's limit of 70 Schwab calls a minute, and the probe
  gives way first** (brief 33, `PROBE_ROOM` in `companion/poll_budget.py`): it sends a call only while the
  last 60 seconds hold fewer than 54 calls of the app, never while the armed plan holds the poller for its
  opening burst, and never in the 429 pause. A call that gives way is not tried again or caught up; it
  writes one `skip` line (purpose probe) per 5 seconds and counts in the window's `quotes_skipped` or
  `previews_skipped`, and a preview that gives way writes its line with `skipped: "budget"`. A preview
  pair (the long and the short side of one pick) asks for both its calls at once and goes whole or not at
  all, and a pair that gives way keeps its pick's turn for the next preview time. **Previews come before the
  probe's own quotes**: the margin rates are what the Opening plan needs from the probe, and its quotes are a
  timing measurement, so while preview times are due within 60 seconds a quotes call goes only if the window
  will still have room, at each of those times, for the pair and its own fresh quote. A preview time lost
  because the probe's quote gave way keeps its pick's turn. **While the poller reads your position marks
  anyway, the probe's symbols ride in that same quotes call** (brief 34, `companion/quote_guests.py`): it
  costs no call, the marks keep their own pace and never depend on it, and a shared call that fails or misses
  one of your own symbols leaves the probe out of it for 60 seconds, and two such calls in a row leave it out
  until its window ends, so a probe symbol that breaks every shared call costs your marks at most two reads a
  window. A symbol only the probe asked never reaches your marks, also when Schwab names it as unknown in an
  `errors` entry of its answer. The probe then writes its quote lines
  from that answer with `via: "poller"` (its own calls say `via: "probe"`) and makes no quotes call of its
  own. Those lines have no wire time, and an answer can be up to one marks interval (3 to 6 seconds) old when
  the probe reads it. So with a position open in a quiet minute the probe gets quote lines at every 5 s tick.
  **What it still does not measure with a position open:** a preview is two calls of its own, and the poller
  alone then makes about 54 calls a minute, so it sends almost no previews, and the Opening plan gets
  **almost no preview rates** before the freeze on such a morning (Ash chose to leave it so, 2026-11-16).
  **While the armed plan's hold runs** it measures nothing (the marks give way too). With
  **no position open and a ticket window in focus** it still sends 40 to 60 percent of its quotes calls and
  a whole preview pair at 7 of the 8 preview times before the freeze (each of four picks gets one) and 9 of
  10 in the open window (simulated, `tests/test_probe_budget.py`); with no position and no ticket
  window, all of them. Each call it does send has a netlog `call` line with purpose probe. Each preview's rates also go to the Opening plan's rate store (`companion/preview_rates.py`, in
  memory, for today only): per name and side, the highest rate whose `af_rate` on the same preview is from
  0.24 to 1.10 (a trade of yours between the balance read and the preview bends a rate; a bent one is
  dropped, and the highest of the rest sizes smaller, never larger), with its ET time, Schwab's status word
  and texts. A restart empties it; it is not read back from `data/netlog/`. With `EDGE_SCANNER_URL` set it reads the picks from Edge Scanner a minute before each
  window (09:25:30 ET by default). When that gives no picks it reads again every 15 seconds (one request to
  Edge Scanner on your LAN, never to Schwab) until the picks come or 09:29:00 ET, then starts the rotation at
  rank 1; no picks by then means SPY only, and a note says which (`companion/open_probe.py`). Picks that come
  inside the window are quoted at once; picks that come before it wait for the window start, so Schwab is
  never asked outside the window.
- **New-name previews, with the opening probe on** (2026-11-19, Ash's pick 14:19:00 UTC in the project
  thread; `companion/new_name_previews.py`, off in `--demo`): from 09:00:30 to 09:25:00 ET, outside the
  probe's own windows and the minute before each, it checks every 30 seconds for an Opening plan
  preview pick whose long and short margin rates are not in the rate store yet. The first such name,
  in rank order, gets one quote call and one long and one short Break preview, built exactly as the
  probe builds them (100 shares, sends no order), so its estimated shares use its own rates within
  about 30 seconds of joining the top 4 instead of waiting for the next probe window. Each name gets
  at most one try a day, also when Schwab refuses the preview. That is 3 Schwab calls per new name:
  at most 12 before the freeze when none of the four picks has a rate, and none when the probe already
  previewed them. Its three calls ask the probe's budget at once (`PROBE_ROOM`), go whole or not at
  all, and are counted in the 70 a minute; one that gives way waits for the next check
  (`tests/test_new_name_previews_budget.py`: with no position open all four names are previewed, and
  no poll is later than without it; with a position open it sends almost nothing, as the probe). Its
  lines are the probe's preview lines with `via: "new_name"`. Any 429, or the app's 429 pause, stops
  it for the day. Its times are in `companion/open_probe.json` under `new_names`.

### API keys

Keys live in `.env` on your machine, which is never committed. Do not share or commit `.env`, the
`data` folder, the tokens file, or screenshots of your real account.

## What's inside

- **Dashboard:** open positions (day trades and carried positions apart) with open P&L, live R, stop
  and target, protection (FULL, PARTIAL, NO STOP SEEN) and P&L at the stop; working orders including
  brackets and GTC orders; closed trades and realized P&L from your fills; a health light (LIVE,
  STALE, DISCONNECTED) that disables every order button when data is not current. The account and
  order list are read every 5 s on a Schwab connection and thread of their own (the order lane,
  2026-11-23: no other read can hold them up; `EDGE_TRADER_ORDER_LANE=0` reads them in the main loop
  as before), marks every 3 s and fills every 10 s. While a ticket window has
  focus or after a click, marks come every 6 s instead of 3, so the account and order list keep
  their pace within the app's limit of 70 Schwab calls a minute (`MAX_PER_MIN`,
  `companion/poller.py`). The opening probe's calls count in that limit and give way first, and in its
  windows its symbols ride in the marks call (see Opening probe above). With up to two clicks a minute marks and fills never show as old; with
  three clicks close together marks can be up to 15 s old for a moment and show as old (after 9 s).
  In heavier order traffic (30 or more order calls a minute) marks, fills and realized P&L can show
  as old until it eases (`companion/poll_budget.py`). Right after a
  start, until the first read of Schwab is in, the dashboard says "Edge Trader just started. Reading
  Schwab." and `/api/state` already carries the `trading` block (ARM off) with `first_read_done: false`.
- **New trade:** symbol, side, stop, risk in dollars (four buttons you set yourself), entry at the mid,
  market, ask, bid or your own limit price (Lmt), one or two targets by R or by price, and a fixed stop, a trailing stop, or "Auto
  B/E 1R": a fixed stop that the app moves to break-even once when the mark reaches +1R of your fill
  (it checks every 3 seconds and only while the app is running; it never loosens a stop). One click
  sends one Schwab bracket. Entries must be armed each session.
- **Break entry (test stage, off by default):** with `EDGE_TRADER_BREAK_ENTRY=1` the ticket gets a
  Break button: a stop-limit entry at a break level with its stop attached, so entry and stop rest at
  Schwab as one order. You type the level, the stop and optionally a cap (how far past the level the
  limit sits; blank = 0.15 x risk per share, at least 2 cents, at most 0.15% of the price). One share
  only for now (`BREAK_MAX_SHARES` in `companion/break_entry.py`). The click is refused when the price
  is already through the level or Schwab's quote is not real-time or is over 5 seconds old. It is also
  refused when the stop would rest on the wrong side of the market: a long whose bid is at or below its
  stop, a short whose ask is at or above its stop. So a break entry is sent only while the price is
  between its stop and its level, and the refusal says so, for example "The bid 752.14 is at or below
  this entry's stop 753.44. A long break entry is sent only while the price is between its stop 753.44
  and its level 754.44. Nothing was sent."
- **Size by risk or by quantity:** size from your risk and stop (the default), or type the number of
  shares or contracts yourself. Sizing by quantity also allows **no stop** (a red warning and a
  confirmation on every click) and either way you can send **no target**. The order then carries only
  what you picked; add a missing stop later with Set stop. A position that has a stop and no target
  gets its target in thinkorswim: Set target refuses it, because Schwab rejects a second exit for
  the same shares (see Good to know).
- **Options on the ticket:** switch the ticket to Option, type the underlying, pick the expiry, calls
  or puts and a strike from the chain (bid, ask, mark, delta, spread and open interest), then buy to
  open or sell to open. Stop and targets are option prices; contracts are sized from your risk (one
  contract = 100 shares of premium). The same one-click bracket goes to Schwab, with limit entries
  only (mid, ask or bid) and a warning on wide markets and on every sell to open.
- **Vertical spreads (new in 1.3.0):** switch the ticket to Spread, pick the underlying, debit or
  credit, expiry, calls or puts, click the near strike and pick the width. The ticket says the trade in
  plain words (bull put, bear call, bull call or bear put: where you keep the credit, breakeven, where you
  lose the most, the short leg's delta) and sizes by quantity or by risk (one spread's max loss = 1R).
  It goes to Schwab as ONE paired net-limit order at the mid, natural or your price, after Schwab's order
  preview accepts it. Each spread then gets its own workbench: live P&L and R against the max loss,
  close all or part of it, a GTC profit target (25, 50 or 75% of the max gain, or your price) and an
  app-watched stop (see Good to know).
- **Workbench for the selected trade:** an R ruler (original stop, current stop, entry, 1R, targets,
  price), stop to break-even, move stop, Schwab-held trailing stop (R, dollars or percent), replace
  target, partials at the mid, market, ask or bid (the stop and target are rebuilt on the rest), cancel
  orders and close.
- **Floating windows:** small always-on-top Entry and Manage windows to keep next to your charts.
- **Opening plan (optional):** with `EDGE_SCANNER_URL` set, an "Opening plan" button opens the A1
  screen (2026-11-18, below: "The A1 screen"): four chart cards, one per OV pick, each with its shares
  sized to the account and one big button for the action that matters now, and a **Place all 4**
  button on top. Its **Details** link opens the table below, which keeps every number and reason.
  The table shows one row per OV pick of the day (ranks 1 to 4) from Edge Scanner: the 09:30 ET
  minute's high and low (marked "so far" until the bar is final, or "not confirmed" while it is Edge
  Scanner's early 09:30 bar from Alpaca's snapshot), the long entry one cent above the
  high and the short entry one cent below the low, each with its stop at the other side, the risk per
  share, the shares for the risk per pick you type (rounded down, inside the ticket's 10,000-share and
  $250,000 caps), and which side the minute's close is nearer. On a calm SPY day (RV20 at or below
  10.5) a row has no long shares and its shorts use the full risk (playbook `size.calm_rule`
  `no_longs`: Ash's rule of 2026-11-17, applied since his go of 2026-11-19; it replaced half size on
  both sides). When the calm flag is not known the row shows the full size and nothing sends. A stop under 2% of daily ATR is marked, not changed. Every number shows its age, and
  an old or failed answer from Edge Scanner shows as old, never as current. Without
  `EDGE_TRADER_PLAN_BUTTONS=1` and `EDGE_TRADER_BREAK_ENTRY=1` the screen has no order buttons: it places, changes and cancels nothing
  (with it, see "Place, Cancel and Flip on the plan rows" below). Its list, times and numbers are in
  `companion/opening_plan/playbook.json`.
  From 09:00 ET until the picks freeze at 09:25 ET, the screen shows Edge Scanner's preview of the
  day's ranks 1 to 4 instead: ticker, ATR and the pre-market high, low and last price as Edge Scanner
  gives them, re-ranked each minute as the preview changes, and marked in the header and on every row
  "Preview, not locked. Picks freeze at 09:25 ET." A preview row has no 09:30 minute, no levels, no
  shares and no buttons, and nothing that places an order or the shadow log reads it as a pick. The
  opening probe previews its names (no order) only to learn each name's margin rate before the freeze. At the freeze the frozen picks replace it; a preview never shows beside them, after 09:25 ET
  or for another day. At 09:26 ET the OV picks module re-checks the frozen picks with bars that came in
  late; the frozen picks always stand. The screen notes "The 09:26 re-check differs" only when the
  difference touches the plan: a ranked-list change at rank 4 or above, OV's top picks, OV's earnings
  data, or the earnings label of a name on the plan. A change further down the list is not shown, and
  text the screen does not know is shown (`settled_difference_for_plan` in
  `companion/opening_plan/plan.py`). The header's **Buying power** line shows Schwab's day-trading buying power, buying
  power and equity from the account read Edge Trader already makes every 5 seconds, with the time read.
  Missing, or older than 30 seconds, it says "not known", never a zero; with `--private` it is hidden. It
  is on the screen only, never in a log. `--demo` shows invented numbers; set `EDGE_TRADER_PLAN_DEMO_ET`
  (e.g. `09:10:00`) to start the demo clock at that time of day and see the preview,
  `EDGE_TRADER_PLAN_DEMO_RV20` (e.g. `12.3`) for a day that is not calm,
  `EDGE_TRADER_PLAN_DEMO_DT_ZERO=1` for day-trading buying power at 0 and
  `EDGE_TRADER_PLAN_DEMO_NO_RATES=1` for no margin rates yet, `EDGE_TRADER_PLAN_DEMO_ONE_SIDE=1` for
  long rates only (the demo's invented rates are in
  `companion/opening_plan/demo_feed.py`).
  Before the 09:30 minute there is no range, so each preview row, and each frozen row still waiting for
  the minute, shows **estimated shares**, marked "estimate": the risk per pick you set (on a calm day the
  shorts' full risk) over a typical first minute of 0.27 x ATR, with the usual range at 0.37 and 0.19 x ATR, for
  example "about 154, usually 112 to 219". Under it, "buying power allows N": for each of Schwab's
  buying power and day-trading buying power, a quarter of it over (the row's last price times this
  name's own margin rate), and the smaller of the two. The rate is Schwab's requirement over the
  order's value from this morning's opening probe previews (`companion/preview_rates.py`; before the
  open the higher of the long and short rate, and a side without a rate counts at full margin, so one
  side's rate alone never sizes the row); a name or side without a preview yet counts at full margin
  (rate 1) and is marked "rate not known yet", naming the missing side. A number Schwab reports as 0 (or does not send) beside
  one above 0 is left out and the row says so: on 2026-11-16 day-trading buying power read 0 before
  the open and every estimate showed 0 (brief 31; Ash picked "Buying power with each name's rate").
  The header's Buying power line then says the plan's numbers use buying power. Both at 0, or either
  one below 0 (Schwab saying the account is past a limit), is a true 0. The headline is the smaller of the estimate and that maximum, and says "limited by buying power"
  when buying power decides. The header says once what the estimate assumes. The numbers are in `playbook.json` under `size.estimate` (from a 2026
  study of OV's top 4; Ash picked "About N, usually L to H" on 2026-11-13): `show` is `range`,
  `cautious` (one number at 0.37 x ATR) or `none`. An estimate is never a size: rows with levels size
  from the real minute exactly as before, and only get a note when their shares are above what buying
  power allows at each side's own rate. Buying power not known: no maximum; with `--private` it is hidden. The maximum is on
  the screen only, never in a log.
- **Market clock** with the session countdown (Schwab's calendar, holidays and early closes) and an
  optional spoken alert 10 minutes before the close if day trades are still open.
- **Safety rails:** no order is ever retried automatically (only a quote or an order read whose
  connection Schwab dropped before answering is sent once more, `companion/read_retry.py`); an order
  with an unclear outcome blocks further orders for that symbol (an option counts as its underlying, so it also blocks the stock and
  its other contracts) until Schwab confirms it or you press Resolve; other symbols can still be
  traded; Schwab's streamer is used for quotes only (`EDGE_TRADER_QUOTE_STREAM`), never for orders,
  the order list or the account.

## Screenshots

**The selected trade.** The R ruler shows where price sits between your original stop, the current
stop and the target. Trail options open in place, with where the trail would start and a warning when
it would be looser than your stop.

![The workbench with the trailing stop options open](docs/screenshot-workbench.png)

**New trade.** Pick the risk, the entry price and the targets; the plan shows the exact orders and the
risk before you send.

![The New trade ticket](docs/screenshot-ticket.png)

**Spread ticket.** A bull put spread on the demo chain: the trade in plain words (where you keep the
credit, breakeven, the most you can lose, the short leg's delta), both legs, and the max loss as 1R.

![The spread ticket with a bull put spread planned](docs/screenshot-spread-ticket.png)

**Manage window.** The same controls in a small always-on-top window.

![The floating Manage window](docs/screenshot-manage-window.png)

## Your Schwab app

Edge Trader uses your own Schwab developer app. You set it up once (Schwabdev's
[setup guide](https://tylerebowers.github.io/Schwabdev/?source=pages%2Fsetupguide.html) covers the same
steps with a video):

1. **Create a developer account** at [developer.schwab.com](https://developer.schwab.com). It is a
   separate registration from your brokerage login; use the same email as your Schwab account.
2. **Request access** to the **Trader API - Individual** product.
3. **Create an app** with the Callback URL `https://127.0.0.1` (or any `https` localhost URL you also put
   in `.env`) and add both API products: **Accounts and Trading Production** (account, orders) and
   **Market Data Production** (quotes).
4. **Wait for the status "Ready For Use".** Schwab reviews new apps and it can take a few days;
   "Approved - Pending" does not work yet.
5. **thinkorswim must be enabled** on your Schwab account (sign in to thinkorswim once); Schwab needs it
   for orders through the API.
6. Open the app (**Modify App**) and check its **Order Limit** is above 0. With 0, every order is
   refused with HTTP 429 even though everything else works.
7. Copy the **App Key** and **Secret** into `.env`. On your first sign-in, Schwab asks you to agree
   to the terms and pick the account(s) the app may use.

## Quick start

Requirements: Windows 10 or 11 and [Python 3.11 or newer](https://www.python.org/downloads/)
(tick "Add python.exe to PATH" when installing). Mac and Linux work with the manual steps.

**Windows:** download or clone this repo, then

1. `setup.bat`, once. It creates `.venv`, installs Schwabdev, FastAPI and the rest, and creates `.env`.
2. Put your Schwab App Key and Secret in `.env` (see [Your Schwab app](#your-schwab-app)).
3. `launch.bat`, every time. It opens http://127.0.0.1:8770. `stop.bat` stops it.
4. Click **Sign in to Schwab** at the top of the dashboard (it shows when you are not signed in or the
   sign-in is running out; the "Login" pill does the same any time). Schwab's page opens in a new
   tab; approve and pick your account. Schwab then sends that tab back to `https://127.0.0.1`, where
   Edge Trader catches the sign-in by itself and connects. The first time, the browser warns about
   127.0.0.1's certificate (Edge Trader makes its own, kept in `data/signin-tls/`): choose
   **Advanced**, then **Proceed to 127.0.0.1**. Repeat about once a week: Schwab's sign-in lasts 7 days.

   If the sign-in cannot be caught (port 443 already in use, or a callback URL that is not on this
   computer), the dashboard asks you to paste the address of the page Schwab sent you to instead.
   `login.bat` still works too, from a console window.

**Manual setup (Mac, Linux, or if you prefer):**

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt     # Windows: .venv\Scripts\python.exe
cp .env.example .env                                     # then put your App Key and Secret in it
.venv/bin/python -m companion.login                      # sign in to Schwab
.venv/bin/python -m companion                            # then open http://127.0.0.1:8770
```

Every install starts empty: Edge Trader shows only what your Schwab account reports, and keeps
nothing from anyone else.

## Running on a home server (Docker)

`compose.yaml` runs Edge Trader in a container (built from the `Dockerfile`) and publishes it on
your server's LAN address only. There is no login page and the app can place orders, so never
expose the port to the internet: open it from your home network (or a VPN into it).

1. Clone the repo on the server and create `.env` next to `compose.yaml` with `SCHWAB_APP_KEY`,
   `SCHWAB_APP_SECRET`, `LAN_IP` (e.g. `192.168.1.10`), `EDGE_TRADER_HOSTS` (e.g.
   `192.168.1.10:8770`, the address you type in the browser) and `EDGE_TRADER_DATA` (a folder for
   its data).
2. `docker compose up -d --build`, then open `http://<LAN_IP>:8770`.

The Entry and Manage buttons open browser popups in this mode. For always-on-top windows, run
`python -m companion.floating entry` on your PC with `EDGE_TRADER_URL=http://<LAN_IP>:8770`.

**Sharing another app's Schwab login.** Schwab allows one app per developer and one valid sign-in
per app: when two programs use the same app key, each sign-in revokes the other's. If another app
on the server already signs in (with schwab-py, storing a Fernet-encrypted token file), point Edge
Trader at that file instead and it never signs in itself: set `SHARED_SCHWAB_DIR` (the folder,
mounted read-only), `SCHWAB_SHARED_TOKEN_FILE` (e.g. `/shared-schwab/token.fernet`),
`SCHWAB_SHARED_TOKEN_KEY` (its Fernet key) and optionally `SCHWAB_SHARED_APP_NAME`. Edge Trader
picks up each new sign-in from that file and makes its own access tokens from it; renew the login
in the other app every 7 days.

**Fills for Trading Journal AI.** `GET /api/fills?since=2026-11-05T14:30:00Z` returns the Schwab
fills Edge Trader already stores (Schwab's TRADE transactions, without the account number) and
`complete`, which is true only when the 60-day fill history is loaded and the 10-second fills poll
is fresh. It only reads the local database and never calls Schwab. Trading Journal AI uses it to
import trades automatically. Its requests must use an address listed in `EDGE_TRADER_HOSTS`.

**Opening plan from Edge Scanner.** Set `EDGE_SCANNER_URL` in `.env` to Edge Scanner's LAN address,
e.g. `http://192.168.1.10:8772`, and rebuild. Use the address you open Edge Scanner by: Edge Scanner
refuses a request whose host is not in its `SCANNER_ALLOWED_HOSTS` (`scanner/local_guard.py`), so a
Docker service name does not work. Unset (the default), there is no Opening plan button, no route and
no request to Edge Scanner.

**Shadow log of the automatic plan (Step 5, sends nothing).** With the Opening plan on, set
`EDGE_TRADER_SHADOW=1` in `.env` and rebuild. On weekdays from 09:29 to 09:36 ET a background thread
reads Edge Scanner's open tape every half second (below) and writes what an automatic OR1 plan WOULD do,
one JSON line per decision, to `data/opening_plan/shadow/YYYY-MM-DD.jsonl`: the side nearer the last
trade, a stop-limit entry one cent past the 09:30 minute's level with its limit capped, the stop at the
other side and the shares; a fill (an estimate), a flip to the other side, a cancel, or no action and
why (for example "price is 1.2 s old"). It has no button and no route, places, changes and cancels
nothing, and imports no order code. Its numbers are in `companion/opening_plan/playbook.json` under
`automatic`, each a start number not approved yet. Each line says its `source`. With `tape` it carries
`tape_seq`, `tape_age_s` (Edge Scanner's newest snapshot to the answer), `feed_age` (SPY's newest trade
or quote to the answer), `tape_usable` and `tape_why`; when the tape is not usable (judged when the
reading was handed out, not when the step began) the plan acts on no price, as the armed plan would
not. Until the tape has given picks today, a tape problem (no answer, a failed or late read, no picks
for today) makes the shadow fall back to the picks route: `source` is `picks feed` and `tape_problem`
says why; that route has no price after 09:31, so the fallback mostly shows the first decision and then
old prices. Its range says `minute so far`, `snapshot 09:30 bar, not confirmed` (Edge Scanner's early
bar, not final until its bar request confirms it), `09:30 bar`, or `no first minute yet` (before
09:30 ET, with no range; brief 36). Once the tape has given picks today, a tape problem is a hold instead, as the armed plan
would do: `source` stays `tape`, `tape_problem` says why, every pick keeps the tape's last picks with
no price action, and time-based cancels (the watch end, the pullback wait) still run.

What the shadow log also says (brief 32):

- **Its start.** At each start `data/companion.log` gets `opening plan shadow: on, weekdays 09:29:00 to
  09:36:00 ET, writing to ..., reading ...`, or `off` and why, then `opening plan switches:` with
  `EDGE_TRADER_PLAN_BUTTONS`, `EDGE_TRADER_PLAN_FLAT`, `EDGE_TRADER_PLAN_AUTO`,
  `EDGE_TRADER_PLAN_AUTO_FLIP`, `EDGE_TRADER_PLAN_AUTO_CHASE` and `EDGE_TRADER_PLAN_EARLY_REST` each `on` or `off` as set (a later
  switch still needs the ones before it). No other setting is printed. The lines come from `lifespan`
  in `companion/app.py`, after logging is set up; before brief 32 the shadow's line was written while
  the app was imported and reached no log. The shadow folder itself appears only at its first line,
  09:29 ET.
- **Counts of its readings.** When an ET minute of the window ends, one `kind: "summary"` line per
  pick: `minute` (`HH:MM`), `symbol`, `readings`, `too_old` (older than `automatic.stale_after_seconds`
  by the engine's rule: from the newest trade or quote time, else the trade's), `held` (the tape was not
  usable), `no_price`, `age_max_s` and `age_p50_s` (largest and middle age of the readings that have
  one, held or not). One `kind: "tape_summary"` line per minute for the tape: `readings`, `not_usable`,
  `fell_back` (read from the picks route instead) and `reasons` (each reason with its numbers taken out,
  and how often). After the window, the same lines once more with `minute: "window"` for the whole
  window. They hold no price, dollar amount or share count, and change no decision.
- **The armed steps a decision needs.** Each `would_place`, `would_flip`, `would_relevel`,
  `would_cancel` and `would_fill` line has `needs`, from the pick's history that day: `send` (Step 6)
  always, `flip` (Step 7) once the pick has flipped, `relevel` (Step 7, the same switch) once it has
  re-levelled, `chase` (Step 8) once an entry was placed with the market at or past its trigger, which a
  click refuses (`companion/break_entry.py`) and Schwab rejects. The mark uses the tape's quote as the
  click path uses Schwab's: the ask at or above a long trigger, the bid at or below a short one. Only a
  reading with no quote (the picks route, or a bid or ask of 0) compares the last trade. The `would_place`, `would_flip` and
  `would_relevel` lines say what was compared: `bid`, `ask` and `through_by` (`quote` or `last`). So
  `needs: ["send"]` is what the armed plan with Step 6 alone would have done. `needs` lists what is
  necessary, not what is enough: whether Step 8 would chase an entry past its cap is not checked.
- **The decision lines come first.** Each reading is decided and its lines written before it is
  counted. A failure in the counting, in its lines or in `needs` is logged once and never stops a
  decision line; a failed `needs` leaves the line without it.

To run the plan over a whole morning again, replay Edge Scanner's opening-recorder file
(`data/open_recorder/YYYY-MM-DD.jsonl` in Edge Scanner):

    python -m companion.opening_plan.replay 2026-11-13.jsonl --risk 100 --calm no --out decisions.jsonl

`--risk` is the risk per pick in dollars. On a calm day the replay sends no longs and shorts at that risk. `--calm` is `yes` when SPY RV20 was at
or below 10.5 that day (Edge Scanner's top-bar badge is red), `no` above it, or `unknown`, which
places nothing. Without `--out` the lines go to the screen. A count by kind goes to the error stream,
e.g. `would_place 4`.

**The open tape (brief 15).** Edge Scanner's opening recorder asks Alpaca for the top picks' and
SPY's snapshots twice a second from 09:29 to 09:36 ET, and its open tape serves the newest one from
memory. `companion/opening_plan/tape.py` holds the rules that turn it into the plan's reading, for the
shadow, the replay and later the armed plan:

- The first minute's range comes ONLY from a 09:30 bar stamped 09:30:00 ET of the same day: the
  snapshot's minute bar once it is that bar, or Edge Scanner's 09:30 bars request. Either one makes it
  final. Never from the day bar: on 2026-11-13 it was the PRIOR day's until 09:31:00.65 ET, and the
  replay used to size every would-be order from yesterday's high and low. A trade stamped 09:31 no
  longer makes a range final.
- When the bars request's bar differs from the range in use by more than one cent, its values replace
  it, and the range says `changed` with both.
- When the snapshot's versions of the 09:30 bar differ in high or low by more than one cent and the
  bars request has not answered, the range is disputed: not final, no high or low, and the range says
  `disputed` with the versions. The plan places no new order from it (`range_disputed`, with the same
  deadline as any range that is not final: `automatic.range_final_wait_seconds` in `playbook.json`, 3 s
  after 09:31:00 ET, then no order today), and a working entry neither fills nor
  flips until the bars request's bar settles it; its time-based cancels still run. Versions that
  differ only in volume, count or vwap change nothing.
- A price is fresh by the newer of its trade's and its quote's own times (`fresh_at`): on 2026-11-13 a
  thin name's last trade was often 0.5 to 4 s old while its quote was current.
- The reading is not usable when Edge Scanner's newest snapshot is older than 1.0 s, or SPY's newest
  trade or quote is more than 1.5 s behind the answer. These and the 0.25 s read pace and 0.5 s time
  limit are in `playbook.json` under `tape`, each a start number not approved yet.

Not confirmed: whether the snapshot's minute bar can change after it first shows the 09:30 bar (one
day's file, 2026-11-13, says no).

**Reading the replay output.** Each line is one decision about one pick, in time order:

| Field | Meaning |
| --- | --- |
| `t` | When the data behind it was in hand: the recorder's `t1`, in UTC (14:31:00Z is 09:31:00 ET in winter). |
| `kind` | `would_place`, `would_fill` (an estimate), `would_flip`, `would_relevel` (Step 7: the 09:30 bar moved the range by more than one cent), `would_cancel` or `no_action`. |
| `symbol`, `why` | The pick, and the reason in words. |
| `code` | On `no_action` only: `waiting_for_range`, `range_not_final`, `range_disputed`, `stale_price`, `calm_unknown`, `calm_no_long` (calm day: nearer the high, waits for the low side), `calm_long_break` (calm day: the long trigger traded first, so no trade today; also on the `would_cancel` of a resting short), `calm_no_flip` (calm day: no flip to long), `no_risk`, `no_shares`, `zero_width_range`, `even`, `past_cap`, `flip_refused`, `relevel_refused`, `relevel_traded` (the new range's trigger has already traded, so the entry stays), `range_after_fill`, `after_watch`, `no_range` or `no_picks`. |
| `side`, `trigger`, `limit`, `stop`, `shares` | The stop-limit entry: it triggers at `trigger`, buys (or sells short) no worse than `limit`, and its stop rests at `stop`. |
| `cap`, `risk_per_share`, `flip_at` | `limit` minus `trigger`; `trigger` minus `stop`; the price that would flip it to the other side. |
| `fill` | On `would_fill`: the trade price seen inside the order's band. |
| `price`, `price_age_s` | The last trade the decision used, and how old it was at `t`. |
| `fresh_age_s` | How old the newer of that trade and its quote was at `t`: the age the plan judges freshness by. |
| `range` | The first minute's high and low, whether it was final, and where it came from (`snapshot minute bar` or `09:30 bar`, the bars request); `changed` with the old and new range when the bars request moved it; `disputed` with the snapshot's versions while they disagree and the bars request has not answered. |
| `range_from`, `range_to`, `relevels` | On `would_relevel`, `relevel_refused`, `relevel_traded` and `range_after_fill`: the range the entry was built on, the new one, and the re-levels so far. |

A `no_action` is written once per pick until its reason changes, so a long wait is one line. A pick
with no `would_place` line never got an order, and its last `no_action` says why.

A worked example (made-up ticker and prices, from the test file in `tests/test_opening_plan_shadow.py`):

    {"t": "2026-11-13T14:31:05.100000Z", "kind": "would_place", "symbol": "AAAA", "why": "long: the last trade 50.04 is nearer the high", "side": "long", "trigger": 50.01, "limit": 50.08, "stop": 49.0, "shares": 100, "cap": 0.07, "risk_per_share": 1.01, "flip_at": 49.4, "calm": false, "risk_used": 101.0, "price": 50.04, "price_age_s": 0.05, "fresh_age_s": 0.05, "range": {"high": 50.0, "low": 49.0, "final": true, "from": "09:30 bar"}}

That file has no snapshot minute bar, so there is no range (`no_range`) until the 09:30 bar comes from
the bars request at 09:31:01.1 ET (high 50.00, low 49.00). The last trade then was from 09:31:00.1, 1.0 s
old, so that line says `stale_price` ("newest trade or quote is 1.0 s old"). At 09:31:05.1 a trade at
50.04 is 0.05 s old: fresh enough to act on. It is above the high, so the plan goes long. The trigger
is one cent above the high (50.01) and the stop is the low (49.00), so the risk per share is 1.01. The
cap is 0.15 x 1.01 = 0.15, but at most 0.15% of 50.01 = 0.075, rounded down to 0.07, so the limit is
50.08. $101 at risk on a day that is not calm buys 101 / 1.01 = 100 shares. A trade at or below 49.40
before a fill (60% of the way to the low) would flip it to the short side. 50.04 is already inside
50.01 to 50.08, so the next line is `would_fill` at 50.04.

**The A1 screen (2026-11-18, Ash's go 20:00:20 UTC in the project thread).** `/opening-plan` shows
the day's four picks as cards in rank order (`companion/opening_plan/static/opening_plan_a1.html`):
- **Top line:** the clock, the risk per pick (a slider, saved like before), a meter of how much of the
  account's room the four picks use if all fill, the gear (the room share and the margin for a name with
  no preview), the **1 share / Full** switch (below, "The 1 share / Full switch"), a count of filled, working, flip
  and chase picks, **Place all 4**, **Flat all**, and **Details** (the table).
- **Each card:** the ticker, its live price, ATR, the margin Schwab charges for the side ("2.5x", or
  "1.4x?" when no preview gave the name's rate), the shares (**both sides**, each with its own margin,
  when the long and short margins differ; below), and a chart of 1-minute bars fixed from
  08:30 to 11:00 ET (Alpaca's, through Edge Scanner, updated every 2 s, the forming minute included) with the BUY and SELL levels (the side shown is solid, the other dashed), the STOP
  once filled, the TARGET line (in range once the price nears it; the header's "TGT" chip names it as
  soon as the entry is sent), and the CHASE limit while a chase rests. Before its 09:30 minute the card shows the
  **estimated shares** below, marked EST; with no estimate it says "sizes at 09:31".
- **Estimated shares before the 09:30 minute** (2026-11-19, Ash's pick 14:19:00 UTC in the project
  thread, "Preview new names, reprice each minute"; `companion/opening_plan/estimate_fit.py`). Each
  preview card from 09:00 ET, and each frozen card still waiting for its minute, shows "≈ N": the
  shares **Place all 4** would send if the 09:30 minute came out typical, for the side that gets fewer
  (Ash picked "B: one number with range" on 2026-11-19 16:05:53 UTC). The typical
  minute is a bar of 0.27 x ATR centred on the card's price (`size.estimate.first_minute_atr` in
  `playbook.json`), so each entry sits about 0.13 x ATR past the price and the risk per share is about
  0.27 x ATR. On OV's 2026 top 4 (835 picks, 2026-01-02 to 2026-10-30), from the 09:10 price the
  09:30 minute's high was a median 0.13 x ATR above the price and its low 0.13 x ATR below it, and this
  barely moves from 09:05 to 09:25. The card is then sized by the same rules as a real minute: the
  risk per pick (on a calm day no longs, so the number is the short's), the ticket's caps, and the fit
  to the account (each side's margin rate from this morning's previews, the margin under the gear for
  a side without one, the room share, every pick the same share of its risk shares, and the live
  buying power check), all four cards together; after 09:30 a card still waiting is fitted beside the
  cards that already have their minute. The price is Edge Scanner's last
  price in its preview, which it refreshes once a minute, so the estimate changes once a minute; after
  the 09:25 freeze it is the frozen pick's price. Under the number, "est HH:MM" and "usually L–H": the
  same sizing at a wide 0.37 and a narrow 0.19 x ATR minute. When the two ends are less than 10 shares
  apart it says "room decides" instead if the account's room cuts the shares below what risk alone
  gives. The card's tooltip gives both sides' numbers. Until any pick has real shares, the top meter shows the
  estimate's use of the room, marked "≈ ... est". An estimate is never a size: nothing that sends an
  order reads it, and a card sizes from its own 09:30 minute as soon as that minute is in. With no
  risk set, no ATR or no price from Edge Scanner the card says why there is no estimate; with
  buying power not known it shows no shares.
- **Long and short shares** (Ash, project thread, 2026-12-30 15:32:34 UTC: "i need both long and short
  shares listed there, if the long and short margins are different"). When a pick's two margins differ
  (`fit.margins_differ`), the card lists two lines in place of the one number and the margin chip: the
  long's shares and margin over the short's. Before the 09:30 minute both are estimates ("≈"), with
  their usual range beside them when it is 10 shares or more. After it, each side has its own bar of its
  shares against what the risk alone gives (that number stands beside the bar when the room cuts the
  side), and the side in play is bright and the other dimmed. A filled
  pick shows its own side only, and a calm day the short only. A side with no preview uses the gear's
  margin and shows "?". With the same margin on both sides the card is as before.
- **One big button per card**, for what the pick needs now: **Flip** to the other side when the price
  crossed it while the entry rests; **Chase** when the price is past the entry with nothing filled;
  **Flatten** once filled. **Cancel** and **Take** are small beside it. Before any entry exists today
  only Place all 4 acts; after it, a pick with no entry gets its own **Place**.

All buttons are behind the switches of "Place, Cancel and Flip" below (and Flat all's for Flatten), each
sends only on its click, and every click is checked on the server against its latest row (the page
sends what it showed; a difference refuses). Nothing is automatic.
- **Place all 4** places each pick through Place's own checks, one at a time in rank order. A pick that
  is refused does not stop the others; a 429 from Schwab stops the rest
  (`PlanDesk.place_all`, `POST /api/opening-plan/place-all`). Its sends share one Schwab quotes call,
  as the armed plan's do (see the armed plan's sends below).
- **Chase** (`PlanDesk.chase`, `POST /api/opening-plan/chase`): reads one Schwab quote; when the price is
  still past the entry it cancels the resting entry (if one rests) and waits until Schwab confirms it
  CANCELED with nothing filled, then sends an entry with its trigger at the ask (long) or bid (short)
  and its limit 0.1% past that, at least one cent (`break_entry.chase_levels`). It always goes as a
  LIMIT at the limit with the stop and target attached, so it fills at the price or better and never
  past the limit. (It was a stop-limit at the ask or bid until 2026-11-25: Schwab rejected both HPE
  chases of the 2026-11-24 open, "the stop price must be ... below the bid for sell stop orders"; Ash's
  card pick "All four fixes". Until 2026-12-16 a price back inside the trigger by the send still made
  it a stop-limit, and Schwab rejected ORCL's chase so that morning; Ash's card pick "All three fixes",
  2026-12-16 21:54:50 UTC.) The stop stays at the
  09:30 minute's other side. The plan's shares for the side are made smaller so the dollar risk does not
  grow (the stop is farther), never larger; then the size stage applies (1 share at the test stage). If
  the price is back inside, nothing is sent ("Use Place"). If by the send the price ran past the limit,
  the send is refused. A failed cancel turns the row red and sends nothing, like Flip. Only this click
  lets a break entry go with the price through its level (`break_entry.click_chase`, set by the server
  around the one send); the ticket's own Break entry still refuses it.
- **Swap a pick** (`POST /api/opening-plan/override`; Ash, project thread, 2026-12-17 13:09 UTC, and his
  go for the armed plan taking it, 13:14:57 UTC: "actually B, armed plan should take that pick"). From
  09:25:00 to 09:30:00 ET, click a card's ticker on the A1 screen, type or pick another name from OV's
  ranked list (the list the picks answer already holds, ranks 5 and on), and press Enter. That name takes
  the card's place for the day: its card, its levels, its shares and the Arm dialog all follow it, and the
  card carries a **SWAPPED** tag with a reset. Clicking Reset (or typing the original name) puts OV's pick
  back. The rules (`companion/opening_plan/overrides.py`):
  - A swap is refused outside 09:25:00 to 09:30:00 ET (a name needs its full first minute, and the
    armed plan sends from 09:30:59 ET at the earliest), when either name already has an order or a
    click today, for a name that is not on OV's list for today, and for a name that is already another
    card. It changes nothing when it refuses.
  - A swap first asks Edge Scanner to record the name (`feed.Feed.post_names`). Edge Scanner not
    answering, or saying no, refuses the swap: when unsure, refuse. A reset always works.
  - The armed plan sends the swapped-in name from the open tape like any pick, at the same size and with
    the same checks, and never sends the swapped-out name (`PlanDesk._auto_refusal`, and the tape only
    counts an extra name while it is swapped in: `EsTape.allow_extra`). Its Arm dialog lists each swap.
  - The swap lives in the Edge Trader's settings store, one record a day. It never places an order. A swapped-in
    name has no margin-rate preview before the open, so its shares use the "margin for a name with no
    preview" setting from the gear until a preview reads its rate.
  - Edge Scanner must be updated first: the swap needs its `plan-names` route (Edge Scanner PR "Record
    the Opening plan's swapped-in names"). On an older Edge Scanner a swap is refused with that reason.
- **Cancel order** shows as a full-size button on a card (as Flip and Chase do) while its entry works,
  is flipped, chased or placed: it asks the server's own Cancel (`POST /api/opening-plan/cancel`), the
  same checks as before, so a card the server would refuse shows the button greyed with the reason.
- **Take** (`POST /api/opening-plan/take`) hands a pick to you for the day: the plan's Place, Flip, Chase
  and Cancel refuse it and Flat all leaves it. Nothing is sent and its orders stay as they are. **Give
  back** undoes it.
- **Flatten** (`POST /api/opening-plan/flatten`) is Flat all for one pick: the same list, checks and
  path (close the plan's shares, which replaces its stop; on an entry still working after a part fill,
  cancel the rest first). **Cancel stop** (`POST
  /api/opening-plan/cancel-stop`) shows only when Flat all's list says the plan's stop rests with no
  shares held: a stop is never cancelled under shares you hold (CONTRIBUTING.md rule 2). For held shares
  without the plan, use Take and thinkorswim.

**Fit the account (`companion/opening_plan/fit.py`).** The account's room is `4 x equity x room
share`. It is split by what each pick's risk needs, not in equal quarters (Ash, PR #49, 2026-11-19
22:33:09 UTC): each row's full need is its dearer side's risk shares x entry x the name's rate. When
the rows together need more than the room, every side gets the same share of its risk shares,
`floor(risk shares x room / total need)`; otherwise every side keeps its risk shares. So a pick whose
stop is tighter, as a % of price, gets more buying power. This beat equal quarters in every period
tested (November 2026, 2026, 2023-25 and 2020-22; project research
`ov-research/nov_20k_backtest/allocation/README.md`, rule "same % of risk for all").

When a pick's long and short margins differ, the side with the better margin fills the pick's same part
of the room at its own margin, never above its risk shares (Ash's card pick "Yes, each side at its own
margin", 2026-12-30 15:34:46 UTC; before that both sides got the dearer side's fraction). Whichever
sides the picks take, each costs at most its part, so the total stays inside the room. A Flip sends
the new side's own shares, so a flip from a 4x long to a 3.3x short sends fewer.

The rate is Schwab's for that name and side from this morning's previews (day-trading buying power
first, then buying power); a name with no preview counts at the gear's margin (2.8 by default, the most Schwab
charged 2026-11-16 to 11-18). Then the rows without an entry today are scaled down together, rounded down, so their cost
stays inside each buying power number Schwab reports, here too with each side at its own margin. A
number below 0 gives 0 shares. When the account or its buying power is not known, the row has no shares and says why: nothing is sent on a guess. The
page shows shares and percents only, never a dollar amount, also with `--private`. Example with equity
10,000 and the room at 100% (40,000), rate 1.0: four picks whose risk needs 20,000, 20,000, 10,000 and
10,000 (60,000 in all) each get 40,000 / 60,000 = two thirds of their risk shares, 266 of 400, 666 of
1,000, 66 of 100 and 666 of 1,000; equal quarters gave 200, 500, 100 and 1,000. With a long rate of
1.0 (4x) and a short rate of 1.2 (3.3x), four picks of 400 risk shares at 50 long and 49.50 short need
23,760 each on the short side, so each gets 10,000 of the room: 168 shares short and 200 long
(`tests/test_opening_plan_a1.py`). The 1 share / Full switch still decides what is sent.

**Place, Cancel and Flip on the plan rows (off by default).** With both `EDGE_TRADER_PLAN_BUTTONS=1`
and `EDGE_TRADER_BREAK_ENTRY=1` as well, each Opening plan row gets four buttons
(`companion/plan_entries.py`). Without both, there are no buttons and no button routes. Each button
sends one request to Schwab when you click it; nothing is sent without a click.
- **Place long break / Place short break** sends the break entry (a stop-limit entry with its stop
  and its target attached as one OCO, `companion/break_entry.py`) for that pick: trigger one cent past
  the 09:30 ET minute, stop at the other side, built from the server's own latest row, never from the
  page's prices. The page sends
  what it showed; if the server's row differs, nothing is sent. The shares sent are the size stage's
  (see "Size stage" below): 1 share by default, and the row says so next to the plan size, for example
  "1 share (plan size 175)" or "25%: 43 of 175 shares".
- **Cancel** cancels the row's resting, unfilled entry through the dashboard's own Cancel entry path.
- **Flip** cancels the resting entry, waits until Schwab confirms it CANCELED with nothing filled, and
  only then places the other side. Just before that send it checks again that Schwab's order list is
  fresh and that you are not on the other side of the name (below). If the cancel is not confirmed or anything
  filled, nothing new is placed, the row turns red and says what to check, and the row sends nothing
  more that day. When the price is already through the new side's level but not past its limit, the
  new side goes as a LIMIT at its limit with its stop and target attached, as the armed plan's send
  does. Past the limit nothing new is placed, and the row says "Nothing rests on T now: use Chase" for
  that side. Every Flip that cancels and places nothing is written to the log. (Until 2026-12-16 a
  Flip with the price through refused the new side and left nothing, as ORCL's did that morning;
  Ash's card pick "All three fixes", 2026-12-16 21:54:50 UTC.) At most `max_flips_per_row` flips per row a day (3, in
  `companion/opening_plan/playbook.json`).

**The 5% target (Ash, 2026-11-18 23:46:05 UTC, project thread: "when placing the order it should be
a triggger w/ bracket order with both target and stop and the target should be flat 5% from entry
price").** Every click that sends a plan entry (Place, Place all 4, Flip, Chase) sends it as a trigger
bracket: the stop-limit entry, then one OCO of a LIMIT target and the STOP, each for the entry's shares
(`bracket.bracket_order`, the ticket's own shape). The target is 5% past the entry's trigger
(`break_entry.TARGET_PCT`, `target_for`): long at trigger x 1.05, short at trigger x 0.95, on the
stock's grid, rounded toward the entry. A chase counts from its own trigger (the ask or bid it chases).
Example: long trigger 42.49 gives 44.61 (44.6145 rounded down); short trigger 41.91 gives 39.82. This
replaces Ash's earlier "no target" (2026-11-18 13:40 UTC). The armed plan's break entry carries the
same target since Ash's pick "Full for clicks and Arm" (project thread, 2026-11-19 22:05:02 UTC); its
flip and chase (Steps 7 and 8, off) still carry none. When the target fills, the OCO cancels the stop and the row says "The
plan's target closed its N shares." A target that filled only part, or that still works after the
plan's shares closed, turns the row unclear. Flatten, Flat all and Cancel stop read the plan's target
after the close or the stop's cancel and cancel it if Schwab left it working (the OCO normally takes
it: seen live on a ticket bracket, 2026-11-06); if that cancel is not confirmed, the row turns red and
says to cancel it in thinkorswim, since a target left alone could open a new position.

**The price line (brief 29).** Once the 09:30 minute is final, each row side can get one short line
under the row (`companion/plan_price.py`), for example "Long: Ask 754.50, 3 s ago: through the long
level 754.44. A click would be refused." or "Short: Ask 42.52, 3 s ago: at or above this side's stop
42.48. A click would be refused." It uses the click's own rule (through the level, or the bid or ask
past the side's stop, see Break entry above) on the newest price Edge Trader already holds: the poller's
Schwab quotes (only names with a position or a working order, every 3 s, or 6 s while a ticket has
focus or after a click), the last ticket or click
quote on the name, or the open tape's last reading (09:29 to 09:36 ET, only while the shadow reads it).
No call is added for it. Inside the band there is no line. A price older than 15 s
(`OLD_AFTER_S`, a start number) says "Price is N s old: no check before the click.". A name with no
held price, or one older than 120 s (`GONE_AFTER_S`, a start number; the open tape's last answer stays
in memory after 09:36 ET), says "No recent price: no check before the click." The line is display only: it turns no
button off and lets no click through. The click reads Schwab's quote again, so the line and the click
can differ.

Place and Flip refuse, with the reason on the button, when entries are not armed, the market is closed,
the 09:30 minute is not final, Edge Scanner's data is old, the calm flag is not known, an earlier order
on the name is unclear, or the row already has an entry that is working, unclear or filled.

**Names Schwab will not take online (2026-12-16).** When Schwab says it takes no online opening order
for a name ("Opening transactions for this security must be placed with a broker", CBRS on
2026-12-16), the name is blocked for the rest of the ET day (`companion/schwab_blocks.py`). Schwab can
say it in two places: as a reject of one of the opening probe's or the new-name previews of the name,
either side, or as the reason a sent order of the row was rejected. While blocked, Place, Flip, Chase
and the armed plan (its send, flip and chase) send nothing for the name, and the button says "Schwab
takes no online opening orders for T today. It said: ..." with Schwab's own words. A reject about the
price, the account's own position or a manual review never blocks. Only texts Schwab has been seen to
send are in `BLOCK_TEXTS`. The blocks are in memory: after a restart a preview's block comes back with
the next probe window, and an order's with its next reject. The buying power the fit rule keeps for a
blocked name is not given to the other picks (a sizing change, not part of this fix). Ash's card pick
"All three fixes", Edge Trader project thread, 2026-12-16 21:54:50 UTC.

They also refuse when Schwab's order list is old, meaning the last read failed or is older than three
polling intervals: "Schwab's order list is old. Nothing is sent until it is fresh." A banner says so.
Cancel still works on a sent entry.

**The plan trades beside your own trades on the same name** (brief 25, `companion/plan_side.py`;
Ash's card pick "Plan trades beside you", project thread "Review OV picks desk architecture",
2026-11-13 20:04:42 UTC). You may trade a plan name by hand on the same account, on the ticket or in
thinkorswim. Schwab nets each name, so your shares and the plan's are one position; the plan's own
stop (the stop attached to its entry) is what tells its shares from yours.
- **Same side, or not in the name:** Place and Flip go. Your own working orders and shares on the same
  side no longer refuse ("One entry per name" until brief 25). Buy and sell orders count as the long
  side, sell-short and buy-to-cover orders as the short side.
- **Other side:** Place and Flip refuse before anything is sent, Flip before its cancel: "You are short
  50 T by hand. The plan does not take the other side of a name you trade. Nothing was sent." (or "You
  have a working short order on T.").
- **Not clear:** your orders or shares on both sides, an order that is not a plain buy or sell, the plan
  no longer able to tell its shares from yours, or Schwab's positions or order list old: refused.
- The row says when you are in the name: "You also hold 100 T by hand", "You are also short 50 T by
  hand" or "You also have a working order on T".
- The row's own rules stay: one plan entry per row a day, the flip limit, ARM, the quote checks.

The plan's shares are its entry's filled quantity for as long as its own stop works: the stop attached
to the entry, followed through a replacement (an edit in thinkorswim), or a stop Add stop created for
the row. When that stop filled, the plan's shares are gone. When it is gone without a fill, the plan can
no longer tell its shares from yours and says so.

A red row keeps Place and Flip off for the day. When Schwab's order list shows the row's entry, a line
under the red text gives its status (for example "Resting at Schwab (WORKING), nothing filled."). Cancel works on it only while the order list is fresh and shows
the entry resting with nothing filled. Any fill, an order the list does not show, or an old list keeps
Cancel off. After a cancel the row stays red.

If Edge Trader restarts while a click is running, the next start settles the row:
- **Sending:** the row shows the entry as not confirmed: "Edge Trader restarted while this entry was
  being sent. Check thinkorswim, then press Resolve." It then follows its ticket, like any unclear
  order. If no ticket was written, nothing left Edge Trader and the row is free again.
- **Flipping:** the row turns red ("Edge Trader restarted during a flip"), because the cancel may or
  may not have reached Schwab. Use Cancel on the row, the ticket or thinkorswim for that name today.

If `companion/opening_plan/playbook.json` cannot be read or has no `buttons.max_flips_per_row`, the
buttons stay off, the log says why, and the rest of Edge Trader runs as usual.

**Size stage of the plan entries (Step 9, `companion/plan_size.py`).** `size.stage` in
`companion/opening_plan/playbook.json` decides how many shares a plan entry (Place, Flip) sends:
- `"1_share"`, the default and the test stage: 1 share, whatever the plan size;
- `0.10`, `0.25`, `0.50` or `1.0`: the plan size times the stage, rounded down, at least 1, inside the
  ticket's 10,000-share and $250,000 limits. With a plan size of 175: 17, 43, 87 and 175 shares.

Any other value turns the plan buttons off, like any bad playbook, and the log says why. A stage
above 1 share also needs `EDGE_TRADER_PLAN_FLAT=1` (the cover watch below), or the buttons stay off,
and the points under "Before any stage above 1 share" below.
The size is decided on the server only: the page sends the shares it showed, and a difference
refuses. The ticket's own Break entry stays at `BREAK_MAX_SHARES` (1); only a plan entry may go above
it, by its stage, which the server passes inside itself (`break_entry.plan_cap`), never from a
request. Raising the stage in the playbook is its own one-line PR that quotes Ash's go for that stage.

**The 1 share / Full switch (Ash, 2026-11-18 22:34:51 UTC, project thread: "can you leave this
control of 1 share or full BP control with me in the UI").** The A1 page's top line has a switch:
**1 share** sends 1 share a pick; **Full** sends each card's shares (stage 1.0: the risk shares, cut
to fit the account by `fit.py`). It is saved in the settings table (`opening_plan_size_switch`) and
read back at start, and it replaces the playbook's stage while set. Full asks you to confirm, needs
Flat all and the cover watch on (`EDGE_TRADER_PLAN_FLAT=1`), and changes nothing already sent: it
applies to the next Place, Place all 4, Flip or Chase. A click the page showed at the other size is
refused (the page sends the shares it showed). The armed plan takes the switch at the Arm click (below,
"The armed plan"). The gaps under
"Before any stage above 1 share" below are answered (gaps 1 and 2 built, 3 and 4 from Ash's own
words and picks); read them before you switch to Full.

**Flat all and the cover watch (Step 9, off by default).** With `EDGE_TRADER_PLAN_FLAT=1` as well as
both plan button switches, the Opening plan gets a **Flat all** button and the cover watch
(`companion/plan_flat.py`). Without it there is no button, no route and no cover line. Nothing is sent
by the clock: every order is your click.
- **Flat all** opens a list of what will happen to each plan row: "cancel the unfilled entry", "close
  N shares at the market", "nothing", or refused with the reason. **Confirm** sends that list back.
  The server builds it again from its own state (the rows' records, Schwab's orders and positions
  from the poller); any difference refuses the whole batch and sends nothing: "The list changed since
  the page showed it. Nothing was sent. Look again."
- Then it works one row at a time in rank order: all cancels first, then the closes, through the
  dashboard's own Cancel entry path and the plan's own close of its shares (below), each under
  Trader's one-at-a-time lock, never retried. Each row ends **done**, **refused** (with the reason) or **unclear** (red: check
  thinkorswim). A refused or unclear row does not stop the others. A 429 from Schwab, or the app's
  429 pause, stops the batch: the rows not reached say "Not sent: Schwab is throttling". The last
  batch of the day stays on the screen, with one line per row.
- It closes only the plan's own shares (brief 25, `companion/plan_close.py`), whatever you hold beside
  them. For a row whose entry filled today:
  - the plan's stop works and the account holds the plan's shares or more on that side: one PUT
    replaces the plan's stop with a market order for the plan's quantity, the same one-PUT shape as the
    dashboard's Close. Nothing else on the name is cancelled or changed, and nothing is cleaned up
    after it: "Close the plan's 1 share at the market. Your other 100 stay." Unlike the dashboard's
    Close, a plan close no longer cancels other working orders on the name, so your own orders survive;
  - the plan's stop filled: nothing ("the plan's stop sold its 1 share");
  - the account holds none and the plan's stop still works: cancel that stop, read back until Schwab
    says CANCELED. Only on a positions read taken at least `flat.positions_after_fill_seconds` (10 s, a
    start number Ash has not approved) after the entry's fill, because the order list and the positions
    are read at different moments; otherwise "The plan's entry filled N s ago and the account read is
    older. Open Flat all again in a few seconds.";
  - the plan's stop is gone without a fill and shares are held: refused, "The plan's stop is not
    working any more, so the plan cannot tell its share from yours. Close it on the dashboard or in
    thinkorswim.";
  - an entry that filled part while the rest still works (gap 1, Ash's card pick "Cancel the rest,
    then close", 2026-11-18 23:43:21 UTC): "Cancel the rest of the long entry (order N), then close
    the plan's N shares at the market." Under Trader's lock, as one action: cancel the rest, read the
    entry back until Schwab ends it (CANCELED, or FILLED when the rest filled first), then, only while
    Schwab's answer shows the plan's stop working for exactly the shares the entry filled, the same one
    PUT as above (`plan_close.cancel_rest_then_close`). Otherwise no close is sent and the row turns red:
    "The entry's rest is cancelled. No close was sent: ... Close the plan's N T in thinkorswim now." A
    429 on the cancel closes nothing and stops the batch; a cancel Schwab does not confirm closes nothing
    and blocks the name until Resolve. Refused before anything is sent when the plan's stop is not
    working for the filled shares, or the account holds fewer;
  - fewer shares than the plan filled while its stop works, the other side, or anything not clear:
    refused for that row.
  A row with no plan entry says "No plan entry today" and, when shares are held, that they are not
  from the plan. An unclear answer to the PUT or to the stop's cancel turns the row red and blocks the
  name until you press Resolve, as an unclear close does.
- It refuses when the market is closed, Schwab's order list or positions are old, Schwab is
  throttling, or a batch is already running. A name blocked by an unclear order is refused for that
  row only.
- It works with ARM off, and never turns ARM on. Its cancels and closes only remove risk, like the
  dashboard's own Cancel entry and Close, which need no ARM either. A restart turns ARM off, so after a
  restart Flat all still cancels a resting entry. ARM turning off during a batch does not stop it.
  Place and Flip still need ARM.
- While a batch runs, no new plan entry goes: Place and Flip refuse with "Flat all is running: no new
  entries until it ends. Nothing was sent." Cancel still works. So Flat all never says "done" while a
  new order rests. A batch first disarms the armed plan (Step 6, below), before it builds its list,
  and its hold refuses the armed plan's sends as well.
- From 2 minutes before the playbook's flat time (`exit.flat_et`, 10:00 ET) the button turns red and
  says the flat time.
- **Cover watch:** for each plan row that holds shares, the plan's own shares against the plan's own
  stop (brief 25): your shares beside them never turn a plan row red, and Add stop never sends a stop
  for them (it refuses when you hold more than the plan's shares). Shares without a working stop for longer than
  `cover.grace_seconds` (3 s, a start number Ash has not approved) turn the row red: "N of M shares
  have no stop", with one **Add stop** button. The click sends a stop for those shares at the row's
  stop price (the stop its entry was sent with) through the dashboard's own Set stop path, with that
  path's refusals; it needs entries armed. That path creates a stop only when the position has none,
  so a row whose position is partly covered by your own stops stays red and says to set the rest in
  thinkorswim. The stop Add stop creates becomes the row's own plan stop.
  When the plan's one stop works for fewer shares than its entry filled (gap 2, Ash's card pick "Resize
  the plan's stop to all shares", 2026-11-18 23:43:51 UTC), Add stop instead replaces that stop with the
  same stop for every share the plan filled, then the plan's target the same way
  (`plan_close.resize_plan_exits`): the stop first, so protection never shrinks first, and nothing else
  on the name changes. It needs entries armed and the account to hold the plan's shares.
  Nothing is added automatically. The grace runs on a server clock (gap 2, same pick): a thread looks
  at the cover every second in regular hours (`plan_flat.WATCH_SECONDS`, started in
  `companion/app.py`), so it counts from when the server first saw the shares uncovered, with or
  without the page open. It reads only what the poller already holds and sends nothing.

Not confirmed at Schwab: whether the stop attached to a break entry starts working on the entry's
first partial fill. The cover watch is there for that case.

**Before any stage above 1 share.** At 1 share an entry cannot fill in part, so the gaps below cannot
happen. Above 1 share they can. The architect's reviews 1 and 2 of Step 9 (2026-11-13) listed five;
Ash answered each on 2026-11-18 in the project thread:
1. Flat all and Flatten handle an entry that is partly filled and still working: cancel the rest, read
   it back, then close what filled. **Built** (his pick "Cancel the rest, then close", 23:43:21 UTC;
   Flat all above).
2. Add stop covers a part-covered plan position by resizing the plan's own stop to every filled share,
   and the grace runs on a server clock. **Built** (his pick "Resize the plan's stop to all shares",
   23:43:51 UTC; cover watch above). No `companion/trading.py` change was needed: the resize replaces
   only the plan's own orders (`companion/plan_close.py`).
3. Schwab's behavior for the attached stop on a partial fill: Ash, 23:45:24 UTC, "schwab will set stop
   only for the filled shares". Not yet seen in Edge Trader's own logs; the first part fill above 1
   share shows it. Flat all and Flatten close only when Schwab's answer shows exactly that.
4. The grace on a server clock: built with item 2.
5. A stop under the research's minimum (2% of ATR, `entry.min_stop_atr`): Ash's pick "Leave it, room
   cap limits it" (23:45:12 UTC). No rule; the page notes it, and the account's room (fit the account,
   above) limits the shares.

**The armed plan (OV entries Step 6, off by default).** This is the one place Edge Trader sends and
cancels orders without a click on each order (CONTRIBUTING rule 1, third exception). It needs
`EDGE_TRADER_PLAN_AUTO=1` together with `EDGE_SCANNER_URL`, `EDGE_TRADER_BREAK_ENTRY=1` and
`EDGE_TRADER_PLAN_BUTTONS=1`. Without all four there is no thread, no route and no panel
(`companion/plan_auto/`).

The switch alone sends nothing. You arm it for the day with **Arm…** on the Opening plan page, from
09:25:00 to 09:30:45 ET. The dialog shows the playbook, the picks, the size (1 share each, or Full), the
risk per pick and
the calm flag, what the plan will and will not do, and its bounds. **Arm with these bounds** is refused,
with every reason listed, when: it is not a market day or outside that window; ARM is off on the
dashboard; the risk per pick is not set; the calm flag is not known; Edge Scanner has no plan for today
or its answer is old; Schwab's order list is old; a row already has an entry; the open tape does not
answer; the bounds or the playbook changed since the dialog showed them; the plan was disarmed for
the day; the size cannot be read, or it is above 1 share without the cover watch
(`EDGE_TRADER_PLAN_FLAT=1`); or Flat all is on
(`EDGE_TRADER_PLAN_FLAT=1`) but the armed plan found no Flat all to wire its Disarm to, so a Flat all
click would not disarm it (Edge Trader's log says so at start).

**Size of the armed sends (Ash's pick "Full for clicks and Arm", project thread, 2026-11-19 22:05:02
UTC).** The Arm click takes the 1 share / Full switch as it is then. At 1 share each send is 1 share
(`break_entry.BREAK_MAX_SHARES`). At Full each send is the smaller of the card's shares (what the A1 card
shows, fitted to the account by `fit.py`) and the risk per pick over the final range's risk per share,
inside the ticket's share and notional limits (`plan_entries.PlanDesk._auto_shares`, `plan_size.shares`).
A card with no shares for the side (no account reading) sends 1 share, and the day log's `send_start`
line says why. While armed the plan sends at the smaller of the Arm's size and the switch now: a switch
to 1 share lowers it, a switch to Full does not raise it (`AutoPlan.armed_stage`). The Armed plan panel
shows the size it sends at.

**Calm day on the armed plan (Ash, 2026-11-19 22:33:09 UTC: "It should use the shorts only plan on
calm days").** On a calm SPY day the armed plan sends no long and never flips to long; shorts go at
the full risk. A pick whose last trade is nearer the high waits until it is nearer the low. When the
long trigger trades first, the first break was long: the pick is left for the day, and a resting short
that has not triggered is cancelled (`engine.py`, codes `calm_no_long`, `calm_long_break`,
`calm_no_flip`). This follows the research's calm rule, where a calm day's long break is no trade.
Place, Place all 4 and Flip refuse a long on a calm day too ("Calm SPY day: no longs today, shorts
only. No send.").

Once armed, from 09:31:00 ET, each time a pick's 09:30 ET bar is final on Edge Scanner's open tape, the
plan sends the same break entry the row's Place button sends (`companion/plan_entries.py`, through
`Trader.submit`): the side nearer the last trade, at the size above, the stop and the 5% target attached
in one OCO. When one reading gives several picks to send, it sends them all at once, each on its own
thread (`companion/plan_auto/burst.py`; Ash's go "do all 5", project thread, 2026-11-19 17:02:46 UTC,
change 1). Each send keeps every check it had, and the bounds are taken one pick at a time, so four
picks never pass the day's 4 orders. Edge Trader's order lock has a hold per name for this burst only
(`companion/send_gate.py`): your click, Flat all or a cancel still waits for the burst, and the burst
waits for them. While the lock is held or Schwab's order list or positions are old, the plan stays one
pick at a time as before. On 2026-11-19, one at a time, the fourth order reached Schwab 6.4 s after the
bar closed. A send checks the open tape's bid and ask, which the plan already holds, instead of asking
Schwab for a quote (change 2: "let the limit guard the price"); that quote took 0.57 to 1.69 s at
09:31. The tape's quote may be at most 1 second old when the plan read it
(`break_entry.TAPE_PRICE_MAX_AGE_MS`, a start number). Older, the send checks Schwab's quote
instead, with the 5 second rule below (since 2026-11-25; on the 2026-11-24 open TXN's and HPE's bid and
ask had not changed for 2.55 s and 1.10 s while they traded, and both sends were refused). A pick already
through its trigger but not past its limit (the cap) goes as a LIMIT at the limit with the same stop
attached, instead of being left: the limit caps the fill (ASTS was refused on 2026-11-19 for being
1 cent through). Past the limit it is left to you, as before. Three seconds before 09:31:00
(`armed.warm_up_seconds_before`) the plan makes one Schwab quotes read for all the picks on the
trading client, on its own thread, to open the connection the burst uses (change 3,
`companion/plan_auto/warm.py`; one read per pick until 2026-11-25, which queued on schwabdev's one
client). It counts as 1 call in the calls bound, never holds the order lock, and a failed one changes
nothing but its log line. From 09:30:59 to 09:31:03 the plan reads the tape every
0.1 s (`armed.fast_every_seconds`, change 4), every 0.25 s otherwise, and its first reading comes at
09:31:00 itself. It cancels a plan entry that has not filled in two cases: its trigger traded
but no price came back inside its limit within 120 s (`automatic.pullback_wait_seconds`, the shadow
log's rule), and at the end of the fast watch (09:35 ET). Each cancel is one attempt per order and
waits for Schwab to confirm. After the 09:35 cancels the plan disarms. It never exits, moves a stop or
resends, and flips or chases only with that step's own switch (below). Without the capped chase
(below), a pick whose price is already past its limit is left to you.
When the plan row's final 09:30 bar and the tape disagree by more than one cent on the trigger or the
stop, that row turns red and nothing is sent for it. That row check uses the last OV picks answer the
Opening plan screen or the shadow log fetched (each asks at most every 2 seconds), so the plan never
waits on Edge Scanner's picks route, which is at its slowest just after 09:31:00. With the screen closed
and the shadow log off, or an answer older than 6 seconds (`feed.stale_after_seconds` in the playbook),
the check is skipped and the sends go on the tape alone. While armed, the Armed plan panel then says
"Row check off: …" until the check runs again, and the log says so once (`row_check_skipped`).
Keep the Opening plan screen open, or the shadow log on, while armed.
When a click, a ticket send or Flat all is using Edge Trader's one order lock, the plan sends and
cancels nothing: it waits 0.25 s, reads the tape again and tries then. The pick's line says so once.
An old order list is a wait in the same way: one failed read of Schwab's order list, or no good read
for 15 seconds (3 times the 5 second poll: `INTERVALS["orders_today"]` and `Poller._fresh` in
`companion/poller.py`). The plan sends and cancels nothing on it, the pick's line says "Schwab's order
list is old. Nothing is sent until it is fresh." (or "…cancels nothing…" for a cancel), and it tries
again on each reading until the list is fresh or the watch ends. If the 09:35 cancels are still
waiting when the arm ends (45 seconds after 09:35), the plan disarms with "the end of the fast watch
passed; N entries were not cancelled because Schwab's order list was old", and the red banner lists
them. On 2026-11-13, while order calls ran, the poller read the order list only every 12 to 19 seconds.
On 2026-11-23 failing chart calls on the poller's one Schwab connection kept it about a minute old; since
then the order list and the account have their own connection and thread (the order lane above).
A filled entry is yours to manage, as with a click. Your own Place, Flip or Cancel click on a row makes
that row yours for the rest of the day, whatever the plan did on it before: the row says "Yours since
your click. The armed plan leaves this row for today." and the plan never sends or cancels on it again.
On a name you also trade by hand, the plan follows the side rule above (brief 25): it sends beside
your shares and working orders on the same side. On the other side it sends nothing and leaves that
pick to you for the day, with Place's words ("You are short 50 T by hand. The plan does not take the
other side of a name you trade. Nothing was sent."). When your side is not clear (both sides, an
order that is not a plain buy or sell, the plan unable to tell its shares from yours) that pick waits:
it is looked at again on each reading until the watch ends, and the other picks go on. Schwab's
positions old (no good account read for 15 seconds) is a wait for every pick, like an old order list.
When you take the other side of a name after the plan's entry already rests there (your shares or a
working order by hand, brief 30, `companion/plan_auto/beside.py`), the plan cancels its own unfilled
entry on that name and leaves the pick for the day: no flip, re-level, chase or new entry on it, also
when you close your trade a minute later. It checks every resting plan entry on each step (every
0.25 s, `armed.every_seconds` in `companion/opening_plan/playbook.json`) from the poller's last account and order reads, with no Schwab call; the cancel is Step 6's
cancel (read back until Schwab says CANCELED with nothing filled) and goes before any send, flip or
chase of that step. The row says "Cancelled by the armed plan, nothing filled: You are short 50 AAAA
by hand. The plan does not take the other side of a name you trade, so it leaves AAAA for today."
When your side is not clear (both sides, an order that is not a plain buy or sell, an old read) the
entry rests, the pick's line says why once, and the plan looks again on the next reading. Just after
a send, while Schwab's order list does not show the plan's entry yet, the entry rests too and the
line says "Schwab's order list does not show the plan's long entry yet. The plan checks your side of
AAAA when it does." It never cancels an entry you clicked yourself. The plan sees your trade only through those reads (every 5 s,
up to about 11 s when order traffic is busy), so its entry can still trigger first; then it holds 1
share against your side with its stop, the row turns red and the plan disarms. Nothing closes that
share automatically. What Schwab does when a 1-share plan entry triggers against a position you hold
on the other side is not confirmed.
A **Flat all** click disarms the plan first, before Flat all builds its list ("the Flat all click").
After it the plan sends and cancels nothing: Flat all's own list does the cancels. A send the plan had
already started lands; its row says "A click on this row is still running" in that batch, and a second
Flat all click cancels it. While a batch runs, a plan send is refused like Place ("Flat all is
running: …"): nothing reaches Schwab, nothing is spent from the bounds, and that pick is left for the
day. A hold that cannot be read refuses too.

It does nothing price-based on an old or late tape reading, on a range that is not the 09:30 ET bar of
today, or when the tape is stamped ahead of Edge Trader's clock. It stops and disarms on: your
**Disarm** click (one click, checked before every send and cancel); a **Flat all** click; an unclear
Schwab answer (that pick is left and the row follows its ticket, as after a click); a cancel Schwab does
not confirm (the row turns red); a reached bound; ARM turned off on the dashboard; or an unexpected
error. A 429 from Schwab, or the app's own 429 pause, disarms it for the rest of the day. A 4xx leaves that
pick and is never retried, and so does an entry Schwab rejects after accepting it (on 2026-11-13 a
REJECTED came 4.0 s after the 201: "The stop price must be above the current ask…"); the row shows
Schwab's reason. A pick the tape gives no bid and ask for falls back to Schwab's quote, and then the
plan's sends share one Schwab quotes call (Ash's card pick "One quote call for
all 4", 2026-11-19 16:13:44 UTC): the first send's quote call asks for every pick of the reading, and
the next sends use that answer while the app got it at most 2 seconds ago
(`break_entry.SHARED_QUOTE_MAX_AGE_S`, a start number); older, the next send asks again for all of
them. The call sits where the send's own quote call was, after every check before it, and the checks on
the quote do not change. A failed shared call lets the send read its own quote, as before. On
2026-11-19 each send's own quote took 0.57 to 1.69 s at 09:31 ET, one pick after the other. The
ticket's own Break entry and a row's Place, Flip and Chase clicks still read a new quote each.
On that fallback a Schwab quote older than 5 seconds (`break_entry.MAX_QUOTE_AGE_MS`) leaves the pick the same way:
nothing is sent and the pick is left to you for the day (on 2026-11-13 at 11:00 ET Schwab's quote was
up to 3.6 s old on one name and 7.2 s on another). After any disarm the plan cancels nothing, also not
at 09:35: entries already at Schwab stay, a red banner lists them, and you cancel each with its row's
Cancel. A restart never restores "armed". An order of the plan's own that Schwab lists as
PENDING_ACKNOWLEDGEMENT with nothing filled counts as sent, not unclear, for 10 seconds after its send
(`plan_entries.ACK_WAIT_S`); after that it is unclear. On the 2026-11-24 open the order list read 0.1 s
after the AAOI send showed that status, and the plan disarmed after two of its four sends.

Its bounds are in `companion/opening_plan/playbook.json` under `armed`, each a start number Ash has not
approved: Arm from 09:25:00 to 09:30:45 ET, act from 09:31:00 ET, 1 order per pick, 4 orders a day, and
40 Schwab calls a minute by the plan. The calls bound counts and refuses sends only, each at its worst
case of 5 calls (usually 4: the quote, the POST and two status reads; 5 when an earlier close on the
name still has an open status), so at most 8 sends in any 60 s. A cancel is never refused by it: it can
take up to 12 calls (`Trader.cancel_entry` reads, cancels and reads back up to ten times) and is tried
once per order. With four picks the plan makes at most 4 sends and 4 cancels a day: 16 to 20 calls for
the sends, 12 to 48 for the cancels, at most 68 in one minute (sends held back by an old list until just
before 09:35, then the four 09:35 cancels, each at its worst). The limit that binds is not Schwab's 120
but the poller's own 70 a minute (`MAX_PER_MIN`, `Poller._throttle` in `companion/poller.py`): every
Schwab call of Edge Trader counts there, the ticket's and the plan's never wait, so the poller's reads
wait. That is why the order list could go old while the plan works, and why the plan holds the
poller's later reads during its opening burst (next paragraph).
Since brief 26 (`companion/read_retry.py`) a quote or order read whose connection Schwab dropped before
any answer is sent once more, so each such drop adds one call to a send or a cancel (on 2026-11-13,
1 in 31 ticket quotes dropped). `calls_per_send` stays 5 and does not count them.

For its opening burst only, the plan holds the poller's later reads (brief 24: `Poller.hold_later` in
`companion/poller.py`, the rules in `companion/poll_budget.py`; reviews 6 and 7 of fork PR #27). The
hold starts 30 seconds before the plan may act (09:30:30 ET) and ends 60 seconds after the plan's
last send. With no send yet it ends at once when no pick is left to send. It never runs past 150
seconds after the plan may act (09:33:30 ET), with or without a send, so at most 3 minutes: sends
less than 60 seconds apart do not keep it going. On a normal morning that is 09:30:30 to about
09:32:05 ET. The
account and the order list keep their 5 second pace. Fills still come about every 15 seconds
(`HELD_FILLS_EVERY_S`). Position marks (quotes), corrections and market hours pause, and the
dashboard shows the marks, open P&L and live R as old. A stop the app moves itself keeps its reads:
an Auto B/E that has not fired and a spread stop with Send still get their quotes. The plan asks for
30 second holds and renews them every 10 seconds, each cut so it ends at that second and never past
the plan's own end (`POLL_HOLD_LEAD_SECONDS`, `POLL_HOLD_AFTER_SEND_SECONDS`,
`POLL_HOLD_LATEST_SECONDS`, `POLL_HOLD_SECONDS` and `POLL_HOLD_RENEW_SECONDS` in
`companion/plan_auto/executor.py`; start numbers, not approved by Ash). One hold per arm: entries that
only rest keep no hold. A later send inside the hold, a Step 7 flip's or re-level's too, moves its end to
60 seconds after that send, still never past 09:33:30 ET. Sends after the hold ended and the 09:35
cancels start none (one action is 5 to 10 calls,
and below 30 order calls a minute the poller keeps marks at 6 seconds by itself). On a disarm or at
the plan's end it stops renewing, and the last hold lapses within 30 seconds. The hold is the poller's
own memory, not a Schwab call. Before 09:30:30 ET, or without an Arm click, nothing is held.

Every decision and action is one JSON line in `data/opening_plan/auto/YYYY-MM-DD.jsonl`: the reading's
time, the decision with how long the step's view and tape reads took (`view_ms`, `tape_ms`), the send's
start and its answer with their times. A step that took over 100 ms before its action adds a
`slow_step` line. A busy order lock adds one `busy` line per pick; an old order list or account read,
or a side that is not clear, one `wait` line; and the pick's action after either a `wait_over` line
with how long it waited (`waited_s`). A side rule line keeps the rule's code and the pick's side
(`side_rule`, `side`), never the words on the page, which can name your own shares. The poller hold
adds one `poll_hold` line when it starts and one `poll_hold_end` line with why it stopped. A skipped
row check adds one `row_check_skipped` line (`row_check_back` when it runs again). It holds no account number, token,
request body or share count of your own positions, and no dollar amount: each `$` amount in its text, such as one in Schwab's words when it rejects a flip, is written as `$[masked]` (`companion/plan_auto/executor.py`), whatever the value it came from (the written line is masked too). A number without a dollar sign is not masked, and what Schwab writes in a reject is not confirmed. In `data/netlog/` the Arm and Disarm clicks get `route` lines, a refused one a
`refusal` line, and the plan's Schwab calls their usual `call` lines with purpose `armed_plan`. The
calls of one send carry its ticket id as `req` (the same `ticket_id` as its `send_start` line here), and
a cancel's calls carry `<pick>-cancel`, from the start line to the answer line (`netlog.name_calls`).

**Early rest at 09:30:59 (off by default).** With `EDGE_TRADER_PLAN_EARLY_REST=1` as well as the armed
plan's switches above, the armed plan starts at `armed.early_rest_et` (09:30:59 ET, Ash's pick on
2026-12-02 15:43:23 UTC after his go "yes, build that" at 15:28:41 UTC, Edge Trader project thread
"Rest opening entries before the bell") instead of 09:31:00. Until 09:31:00 it may send a pick's break
entry on the first minute so far: the high and low of every trade print of the minute, which Edge
Scanner's opening recorder reads from Alpaca and its open tape serves as `so_far` (Edge Scanner PR #54;
`companion/opening_plan/tape.py`). So the entry is already resting at Schwab when the minute ends,
instead of arriving about a second after 09:31:00, when Schwab rejects a stop the price has already
crossed. The rules are the 09:31:00 send's: side nearer the last trade, the same stop-limit, calm day
and size stage, the same handler and refusals; at Full the card's shares come from Edge Scanner's
"so far" rows, fitted on the range so far. A pick is not rested early, and waits for the 09:30 bar as
before, when its range so far is older than `armed.early_rest_max_age_seconds` (1.5 s, a start number),
when the last trade is at or past the near trigger of that range, when the range has no width, or when
the tape is not usable (`companion/opening_plan/engine.py`). From 09:31:00 nothing is early. The 09:30
bar does not move a rested entry: the stop and shares stay on the range so far, unless Step 7's re-level
is on. On 557 OV top-4 picks of 2026 this cut entries rejected as already through from 58 to 1, against
a send reaching Schwab 1 s after 09:31:00 (`ov-research/early_rest/README.md` in the project files). With
the switch on, the Arm dialog names the time and the Arm click confirms it.

**Automatic flip and re-level (Step 7, off by default).** With `EDGE_TRADER_PLAN_AUTO_FLIP=1` as well
as the armed plan's switches above, the armed plan may also move its own resting entry without a
click (`companion/plan_auto/flip.py`). Without it, the armed plan says once "flip is not on: the entry
stays" (or "re-level is not on") and the entry stays.
- **Flip.** A trade reaches the flip line (60% of the way from the entry's level to the other side,
  `automatic.flip_line`) while the entry rests unfilled and its trigger has not traded. The plan takes a
  new reading of Edge Scanner's open tape; if it still shows that, it cancels the entry through the
  dashboard's Cancel entry path, which reads the order back until Schwab confirms CANCELED with nothing
  filled. Only then it checks again: the plan is still armed, another new tape reading is usable and
  the other side's trigger has not traded, the bounds leave an order, Schwab's order list is fresh,
  your own trades on the name are not on the other side (below), and the plan row agrees with the
  tape (Step 2's row from the feed's last answer; the plan never asks Edge Scanner for it, and
  without one the row check is skipped as for the armed send). Then it places the other side's break
  entry from the tape's range:
  the same risk, shares from that side's own risk per share, 1 share at this stage. The row says
  "Flipped by the armed plan (1 of 3)." while that entry rests.
- **After the cancel, one entry to place.** When the new tape reading is unusable or its price stale,
  the plan reads again a tick (`armed.every_seconds`, 0.25 s) later, for at most
  `armed.swap_recheck_seconds` (1.5 s, a start number Ash has not approved), then gives up with nothing
  resting and says how long it looked. Any other answer (disarmed, the fast watch over, the range
  changed or disputed, the new trigger traded, a bound, a click) ends at once.
- **The fast watch ends during the cancel.** The plan decides only before 09:35:00 ET, but a flip or
  re-level that starts just before it confirms its cancel later (about 1.45 s, up to 7.3 s). Every look
  after the cancel first checks the desk's clock: at or past the watch end
  (`armed.watch_until_et`), nothing is placed, nothing goes to the chase, and the plan leaves the pick.
  The row says "Cancelled the long entry by the armed plan; the fast watch ended during the cancel, so
  nothing rests."
- While a flip or re-level runs, the plan does nothing for the other picks: another pick's entry, or
  its 09:35 cancel, waits until the flip ends (about 2.25 s at 0.4 s a Schwab call, up to 7.3 s for an
  unconfirmed cancel, and longer while it waits for the order lock, a fresh order list or your side of
  the name, at most until the fast watch ends).
- **Re-level.** The 09:30 bar from Edge Scanner's bars request moves the range by more than one cent
  from the range the entry was built on, while the entry rests unfilled and its trigger has not
  traded. The plan cancels the entry the same way and places the same side from the new range, at most
  once per pick a day (`armed.relevels_per_pick`). The row says "Re-levelled by the armed plan: the
  range is now 42.60 / 41.92." After a fill nothing moves (the plan never moves a stop): the armed plan
  panel's line for that pick says "the range changed after the fill" with both ranges.
- Flips count per row per day together with the Flip button's, at most `automatic.max_flips` (3). A
  chased entry (Step 8) and an entry placed by a click are never flipped. The plan tries to cancel any
  one order at most once.
- Bounds with this switch on (brief 17 item 5): orders per pick become 1 + `automatic.max_flips` +
  `armed.relevels_per_pick` (5), and orders per day `armed.orders_per_day_with_flips` (8, a start number
  Ash has not approved). The Arm dialog shows them and what flips and re-levels may do. A flip's cancel
  is never refused by the calls bound; its send counts like any send. When no order, or not enough
  Schwab calls this minute (`armed.calls_per_send`), is left for the new entry, nothing is cancelled and
  the entry stays as it is. When the 09:30 range moved since the entry was built, only a re-level moves
  it; with no re-level left the panel says the entry stays.
- **Schwab's order list old** (its last read failed or is older than three polling intervals; live on
  2026-11-13 the poller read it only every 12 to 19 s while order calls ran, and brief 24 changes the
  poller). Nothing is sent on an old list, and an old list is a wait, never an end. Before the cancel
  the flip or re-level does nothing on that reading, the entry stays, the panel gives the reason once
  and the next reading decides again. After the confirmed cancel it waits a tick at a time; the row
  says "The armed plan cancelled the long entry. It places the short when Schwab's order list is fresh
  again." When the list is fresh it checks everything again and places. At a disarm or the end of the
  fast watch it stops with nothing resting: "Cancelled the long entry by the armed plan; the fast watch
  ended while Schwab's order list was old, so nothing rests."
- **Your own trades on the name** (brief 25, the same rule as Place and Flip above; the architect's
  rule for this step, 2026-11-13 21:31 UTC). The plan asks which side you are on for the NEW entry's
  side twice: before the cancel and again just before the send. Same side, or not in the name: it goes,
  beside your shares and orders, and never touches them. Other side, before the cancel: nothing is
  cancelled or written, the entry stays, the plan keeps its one try to cancel that order, and the panel
  says once "the side rule said other_side: you are on the long side of T, and the plan does not take
  the other side of a name you trade, so the long entry stays". Other side after the cancel (you traded
  during it): nothing is placed and the row and the panel say "Cancelled the long entry by the armed
  plan. Did not place the short: You are long 100 T by hand. ..." The plan's log
  (`data/opening_plan/auto/`) keeps the side rule's code (`side_rule`), the name and the side, never
  your share count or "by hand", as Step 6's armed send does; the page keeps the words. Not clear (both sides, an order that is not a plain buy or sell, the plan's stop gone,
  Schwab's positions old), before the cancel: the entry stays and the next reading decides again. For
  old positions no pick acts on that reading, as for an old order list; for a name that is not clear
  only that pick waits, so the other picks go on. Not clear after the cancel: the same wait as for an old
  order list, a tick at a time, until it is clear (then everything is checked again), the plan is
  disarmed or the fast watch ends ("... the fast watch ended while your side of T was not clear, so
  nothing rests.").
- **Schwab calls.** A flip or a re-level is one cancel (3 calls usually: a read, the cancel, a
  read-back; 12 at worst) and one send (4 usually: the quote, the order, two status reads; 5 at worst),
  so 7 usually and 17 at worst. Waiting costs no call. With four picks the bounds allow at most 8 sends
  and 8 cancels a day: if all fell in one minute, 56 calls usually and 136 at worst. Four entries then four
  flips or re-levels in one minute are 44 usually and 88 at worst. A send that Schwab's 5-second quote
  rule refuses made one call (the quote), but the plan's calls bound gives all of its reservation back.
  The poller holds its own reads to 70 a minute (`companion/poller.py` `MAX_PER_MIN`) and counts the
  order calls in that minute, but order calls never wait: only the poller's reads do. So Edge Trader
  can pass 70 (the live test of 2026-11-13 counted 76 and 78 in a minute), and the 136 worst case
  would pass Schwab's 120 a minute; a 429 disarms the plan for the day.
- **Another order action running** (a click, a ticket send, Flat all) holds the dashboard's one order
  lock. Before the cancel the flip tries nothing: no record, one `busy` line, and the next reading
  decides again. After the confirmed cancel nothing rests, so the flip waits for the lock a tick at a
  time; the row says "The armed plan cancelled the long entry. It places the short when the order
  action in progress ends." and the panel says so once. When the lock is free it checks the tape and the
  row again before the send. It stops waiting, with nothing resting, at a disarm or the end of the fast
  watch. The other way round: while the plan's own cancel and send run (about 2.25 s at 0.4 s a Schwab
  call, up to about 7.3 s when Schwab never shows CANCELED), a click on the ticket or a plan row answers
  "Another submission is in progress." or "Another order action is in progress." and sends nothing.
- **Flat all** (Step 9, `EDGE_TRADER_PLAN_FLAT=1`). Its click disarms the plan first, and while its
  batch runs it holds new entries. A flip looks at the hold before its cancel: held, it sends and
  writes nothing. After the cancel it looks again on each pass, before any wait for the order lock,
  and once more just before the send: held, nothing is placed, the plan leaves the pick and the row
  says "Cancelled by the armed plan, nothing rests. Flat all is running: no new entries until it
  ends. Nothing was sent." A Flat all click while the flip's cancel holds the order lock refuses the
  flipping row ("A click on this row is still running. Look again in a moment.") and every row whose
  cancel meets the lock ("Another order action is in progress."); the flip places nothing after its
  cancel, and a second Flat all click cancels the rest. The new entry is 1 share whatever
  `size.stage` says (the Arm click refuses any other stage).
- When the cancel is not confirmed, or Schwab answers 429, nothing new is placed, the row turns red and
  the plan disarms (for the day on a 429). A fill during the cancel turns the row red, and the plan
  leaves that pick. When the plan was disarmed between the cancel and the place, or the other side's
  trigger has already traded, nothing is placed and the row says nothing rests. In the second case,
  with Step 8's chase switch on (`EDGE_TRADER_PLAN_AUTO_CHASE=1`), the chase may take the pick: it gets
  a new tape reading taken after the cancel and the id of the cancelled order, the one order it may
  ignore on the name. When that reading is unusable, or the chase does not go, the plan leaves the
  pick and its panel line says nothing rests. No answer to the new
  entry blocks the name, as for any unclear order, and disarms the plan. A 4xx is never retried.
- The armed plan's log has one line per flip or re-level with its times: the reading, the decision,
  the cancel's start, answer and confirmation, and the new entry's send and Schwab's answer. The send
  writes the same `send_start` and `send_answer` lines as Step 6's sends, so a flip or re-level sent
  inside the poller hold moves the hold's end to 60 seconds after it, never past 09:33:30 ET (Step 6's
  hold above). A flip after the hold ended starts no hold of its own. Its `wait`, `wait_over`, `leave`
  and `flip_auto` lines keep the side rule's code (`side_rule`) and the side, never your share count.
- Not confirmed at Schwab: how fast a cancel of a resting stop-limit entry shows CANCELED. The cancel
  reads the order back up to ten times, 0.25 s apart. At 0.4 s a Schwab call, a flip takes about
  2.25 s from the start of the cancel to Schwab's answer to the new entry; a cancel that never confirms
  gives up after about 7.3 s (`tests/test_plan_auto_flip.py`).

**Capped chase by the armed plan (Step 8, off by default; not merged until Ash's go).** With
`EDGE_TRADER_PLAN_AUTO_CHASE=1` on top of the armed plan's switches (`EDGE_TRADER_PLAN_AUTO=1`,
`EDGE_SCANNER_URL`, `EDGE_TRADER_BREAK_ENTRY=1`, `EDGE_TRADER_PLAN_BUTTONS=1`) and only after Ash's Arm
click, a pick that has already traded at or past its level when the plan would place gets a chase
instead of being left to you (`companion/plan_auto/chase.py`, `companion/chase_entry.py`):
- The order is the ticket's own limit entry with its stop attached, not a new order shape: BUY (SELL
  SHORT) LIMIT at the level plus (minus) the cap, the stop at the other side of the 09:30 range,
  1 share (`BREAK_MAX_SHARES`) at any size stage: Step 9's `size.stage` sizes the clicks' entries
  only, the armed plan arms only at `"1_share"`, and `companion/chase_entry.py` refuses more than
  `BREAK_MAX_SHARES` even inside a plan entry's size cap. The cap is 0.15 x the risk per share, at
  least 2 cents, at most 0.15% of the price, rounded down to the cent
  (`companion/opening_plan/playbook.json` "automatic";
  `companion/chase_entry.py` refuses any cap above that rule). Shares come from the trigger to the
  stop, so a fill at the cap loses up to the risk per share plus the cap: 1.15 x the Risk per pick,
  more when the 2 cent floor decides (1.2 x at 10 cents a share of risk). A break entry has the same worst
  case, but a chase is expected to pay most of its cap.
- Inside the cap it should fill at once. Past the cap it rests at the cap; the plan cancels it
  `pullback_wait_seconds` (120) after the send if it has not filled, and waits for Schwab's confirmed
  cancel. The limit never moves. The end of the fast watch (09:35 ET) cancels it like any plan entry.
- One chase per pick a day. A chased entry is never flipped and never chased again. After a flip,
  the other side may be chased once when its level has already traded: Step 7 reads the tape again
  after its confirmed cancel and hands the pick to the chase from that reading. The entry that cancel
  ended (and its stop) is the plan's own, never yours, even while Schwab's order list (up to 5 s
  old) still shows it working. When that reading
  is not usable, nothing is sent and the row and the panel say nothing rests. When the chase can't go
  on that reading for a passing reason (an old order list, old account positions, your own trades on
  the name not showing one side, another order action running, an old quote, the price back inside
  the level), the pick waits and the plan offers it to the chase again on each later reading, under
  the same tries and retry wait as below, until the watch ends. Any other reason (Flat all's hold,
  your own trade on the other side, the tries used up) and the watch end leave the pick with the
  reason and "nothing rests".
- Beside your own trades (brief 25, `companion/plan_side.py`, the rule above): before each chase
  order the plan checks your own shares and working orders on the name for the chase's side. The same
  side, or none: the chase goes. The other side: the pick is left, nothing is sent ("You are short 50
  T by hand. The plan does not take the other side of a name you trade. Nothing was sent."). Not
  clear (both sides, an order that is not a plain buy or sell, shares the plan cannot tell from its
  own): the pick waits, said once on its line, with no Schwab call and no quote try, while the other
  picks go on; it chases on a later reading once it is clear, until the watch ends. A side rule
  that cannot be read is not clear: when unsure, the plan sends nothing and waits. Old account
  positions wait like an old order list. The plan's log keeps the side rule's code (`side_rule`) and
  the side in the chase's `wait`, `wait_over` and `leave` lines, never your share count or the words
  on the page, as Step 6's armed send does.
- An armed entry that Schwab accepts (201) and then rejects with "The stop price must be above the
  current ask for buy stop orders and below the bid for sell stop orders." had its level passed
  between the plan's quote and Schwab's check (seen live on 2026-11-13, 4 s after the 201). Ash's
  answer of 2026-11-13 20:01 UTC lets the chase take that pick as already through: the same chase,
  same cap, once a pick a day, only inside the fast watch, and only while the price is still at or
  past the level. It is the pick's second order, so the chase switch adds one order to each pick's
  bound (`armed.orders_per_pick` 1 + 1 = 2; with Step 7's flip switch on, 5 + 1 = 6) and, with the
  flip switch off, takes the day's bound from `armed.orders_per_day_with_chase` (8, a start number in
  `companion/opening_plan/playbook.json`; with the flip on the day stays
  `armed.orders_per_day_with_flips`). The Arm dialog shows these bounds and the click confirms them.
  When the day has no room left the pick is left, "Schwab rejected the plan's entry and nothing
  rests", and the plan stays armed; a send that would pass a bound still disarms. Any other rejection ends
  the pick as before, and a rejected chase is never sent again. Every rejected plan entry is one
  `entry_rejected` line in the plan's log with the day's counts, also with the chase switch off.
- Just before the send the plan reads the tape again: the reading must be usable, still at or past
  the level, with the same range. Schwab's order list must be fresh and the row empty (or its plan
  entry ended unfilled). At the send, Schwab's quote must be real-time, under 5 s old, at or past the
  level and not through the stop. A quote that is old or back inside the level lets the plan try
  again on a later reading, at most `armed.chase_quote_tries` (3) times a row a day, each try at
  least `armed.chase_retry_seconds` (1.0 s) after the last refused one (both start numbers in
  `companion/opening_plan/playbook.json`). Until then the plan reads no quote for that pick and
  spends nothing; the panel says so once.
- While a click holds Edge Trader's order lock ("Another submission is in progress."), or Schwab's
  order list is too old, the chase writes nothing, reads no quote and uses neither its one chase nor
  a quote try; the plan waits a tick and tries on its next reading, which must still be past the
  level.
  While Flat all runs, its hold refuses every new entry, the chase too, before any quote or record:
  the pick is left with Flat all's reason, also after a flip's hand-over. Flat all turns its hold on
  first and then disarms the plan (`companion/plan_flat.py`). A hold that cannot be read refuses the
  same way. The row check uses the plan's cached Step 2 view, never a new request to Edge Scanner,
  and is skipped for a chase exactly as for a break entry while the panel says "Row check off".
- Schwab says no: a 4xx ends the pick for the day with Schwab's text on the row and is never retried;
  a 429 disarms the plan for the day; no answer freezes the pick, disarms the plan and keeps the name
  blocked until you press Resolve.
- The row says "Chased by the armed plan: limit X, cap Y." and, while it rests, until when it waits.
  The plan's log (`data/opening_plan/auto/`) has the level, the cap, the last trade and its age, the
  limit sent and the times (reading, decision, send, answer). The send writes Step 6's `send_start`
  and `send_answer` lines with `kind` "chase", so a chase sent inside the poller hold moves the hold's
  end to 60 seconds after it, never past 09:33:30 ET (Step 6's hold above). A chase after the hold
  ended starts no hold of its own.
- The Arm dialog lists the chase under "It will" only while its switch is on, and then no longer says
  that a pick past its trigger is left to you.
- A click takes the row for the day. A click Flip on a resting chase cancels the chase, waits for
  Schwab's confirmed cancel, then places the other side's break entry, which is then the click's: the
  chase line goes, and the plan cancels it neither at the chase's pullback wait nor at 09:35. After a
  click Cancel the plan does not chase that row.
- A chase can fill on the wrong side of the level when the price comes back between Schwab's quote
  check and the fill (about 0.4 s). Its stop is attached either way.
- Not confirmed at Schwab: how a marketable limit entry with an attached stop behaves in the first
  seconds after 09:31 (the first 1-share live morning answers it).

## Updating to a new release

Your data (`data/`), your keys (`.env`) and your Schwab tokens are not part of a release, so an update
never touches them. Stop the app first (`stop.bat`).

**If you cloned with git:** `git pull`, then `setup.bat` if requirements changed, then `launch.bat`.

**If you downloaded the ZIP:** unzip the new version into a new folder, copy `.env` and the `data`
folder across, run `setup.bat` once, then `launch.bat`.

## Schwab's quote stream

Ash's pick "Stream quotes + fill doorbell" (project thread, 2026-11-23 20:44:39 UTC) ends REST only
for quotes (CONTRIBUTING rule 5). The poller asked Schwab for its marks every 3 seconds; the stream
pushes a quote when it changes. `companion/quote_stream.py` holds the stream, `companion/poller.py`
(the `quotes` poll) uses it.

- **What it subscribes:** `LEVELONE_EQUITIES` for the symbols the poller marks (open positions and
  working orders, at most 200) and, inside the opening probe's windows, the probe's symbols (the day's
  Opening plan picks). Stocks and ETFs only: options, futures and indexes stay on REST. Fields: bid,
  ask, last, total volume, close, net change, mark, quote time, trade time, net percent change. A
  symbol counts only once the stream sent its first full quote (bid, ask and quote time) after it was
  asked for, and again after every new login (schwabdev logs in again after a dropped connection).
- **REST still vouches for each symbol:** a stream quote is laid over the symbol's last REST answer,
  which keeps `realtime`, `reference` and the fields the stream does not send. The stream does not say
  whether a quote is real time, so a symbol REST has not answered real time is never served from it.
- **Live** means logged in, with a message (a quote or Schwab's heartbeat) in the last 30 seconds
  (`STALE_AFTER_S`). Quiet for 60 seconds (`RESTART_AFTER_S`) while wanted: the stream is stopped and
  started again after 30, 60, 120, then 300 seconds (`RETRY_S`). A refused login or a failed start waits
  the same way.
- **Quiet in regular hours:** from 9:30 to 16:00 ET the stream's quotes are the marks only while some
  quote (for any symbol) arrived in the last 5 seconds (`QUIET_QUOTES_S`; Ash's pick "Fall back after
  5 s of no quotes", project thread, 2026-11-24 03:33:54 UTC). Otherwise the REST quotes call takes the
  marks back, every 3 seconds as before the stream, until quotes flow again. The replay of 2026-11-23
  showed that a silent stream kept its last prices as the marks for up to 30 seconds. The minute line
  counts these looks as `quiet`.
- **`on` (default; Ash, project thread, 2026-11-23 21:14:58 UTC: "no need for shadow mode"):** while
  the stream is live, has a quote for every symbol the poller marks, and no opening
  probe symbol is waiting to ride in the REST call (brief 34), the stream's quotes are the marks
  (`via: "stream"`), looked at every second, and no REST quotes call is made, so it costs nothing of
  the 70 calls a minute. Otherwise the REST call runs as before, every 3 seconds and inside the budget.
  The marks are still "fresh" by the same rule as before (`Poller._fresh`).
- **The netlog:** once a minute a `stream` line (`event: "minute"`) gives: live or not, the counts
  (messages, heartbeats, quotes, restarts, errors), `lag` (per symbol: how late the stream's quotes
  arrived after their quote time, median and 90th percentile in ms; the REST side is the `data_age_ms`
  of the poller's and the probe's quotes calls), `lead` (whenever a REST quotes call ran too: per
  symbol, how much newer the stream's quote time was, median and min in ms) and `missing` (symbols
  REST had and the stream did not). Start, stop and error lines say what happened. Schwab's own
  answers about the session are written too: every ADMIN answer (LOGIN, LOGOUT) and any answer with a
  code other than 0 as a `response` line, and every notice other than a heartbeat as a `notify` line,
  each with its service, command, code and message, and in `data/companion.log` (WARNING when the code
  is not 0). Since 2026-12-11 Schwab has closed the stream about 30 s after each start; these lines
  are there to show why (the 2026-12-16 open review).
- **The fill doorbell:** the same stream asks `ACCT_ACTIVITY`. Each order or fill event makes the
  REST order list and account reads due at once (`Poller.ring`) and wakes their lane, instead of waiting
  up to 5 seconds. The event is only a signal: the order's state still comes from the REST order list.
  One fill sends several events, so events within 1 second of the last ring share one read at the end
  of that second (`RING_GAP_S`), and at most 6 rings a minute move a read (`RING_MAX_PER_MIN`, so at
  most 12 extra calls a minute); each read still gives way in the budget like any poller read. The
  netlog gets an `activity` line per event (Schwab's message type only; the account number and the
  order's details are never written) and a `ring` line per moved read.
- **What does not change:** orders, the order list, the account, the quote read before a send and the
  opening probe stay on REST. The stream never sends, changes or cancels an order.
- **Off:** `EDGE_TRADER_QUOTE_STREAM=off` opens no stream; the app then polls quotes as before.
- **Replay a recorded day:** `python -m companion.stream_replay --db <copy of companion.db> --day
  YYYY-MM-DD --start 09:50 --end 11:00 [--drop 10:05:00/20] [--stall 10:30:00/45]` runs the real
  poller, quote stream and fill doorbell on a fake clock over the day's saved quotes, order changes
  and account changes, with the stream off and on (and once per drop or stall), and checks what they
  did: every mark is a quote Schwab sent, at most 70 calls in any 60 s, the order list never stale,
  order changes seen sooner with the doorbell, a silent stream's quotes stop being the marks within
  6 s in regular hours (31 s outside them). It opens the database read only, reaches no network and prints counts and milliseconds only.
  The stream's messages are made from the 3 s REST samples at an assumed lag (`--lag-ms`, default 300),
  so it checks what the code does, not how fast Schwab's stream is (`companion/stream_replay.py`).
  With `--ticks <file>` it streams Alpaca SIP quotes and trades instead, each at its exchange time
  plus the lag (`--every-ms` limits how often one symbol is sent; Schwab's real rate is not measured
  yet), and it lines Schwab's saved quote times up with Alpaca's (same bid and ask at Schwab's
  quoteTime, and the offset to the nearest match). Schwab keeps no tick history, so the ticks come
  from `scripts/alpaca_ticks.py` (GET only, standard library, keys from the environment, never
  printed); `--list-symbols <file>` writes the window's symbols for it. The tick file is market data
  only and stays in `.logs/`.

## Configuration

| Variable | What it does |
|---|---|
| `SCHWAB_APP_KEY`, `SCHWAB_APP_SECRET` | Your Schwab app (required). |
| `SCHWAB_CALLBACK_URL` | Must match your app's callback URL. Default `https://127.0.0.1`. |
| `SCHWAB_TOKENS_DB` | Where Schwabdev keeps the tokens. Default `~/.schwabdev/tokens.db`. |
| `SCHWAB_ENV_FILE` | Read the keys from another app's `.env`, to share one Schwab sign-in between apps. |
| `COMPANION_PORT` | The local port. Default `8770`. |
| `EDGE_TRADER_NO_UPDATE_CHECK` | `1` turns off the daily check for a newer release. |
| `EDGE_TRADER_BREAK_ENTRY` | `1` shows the Break entry on the ticket (a stop-limit entry with its stop, 1 share). Off by default. |
| `EDGE_SCANNER_URL` | Edge Scanner's LAN address (e.g. `http://192.168.1.10:8772`). Turns on the Opening plan (its buttons need their own switches). Unset: off. |
| `EDGE_TRADER_PLAN_DEMO_ET` | `--demo` only: the time of day (ET, e.g. `09:10:00`) the demo clock starts at, so the Opening plan shows the 09:00 to 09:25 preview. Default: 09:31:05. |
| `EDGE_TRADER_PLAN_DEMO_NO_ENTRIES` | `--demo` only: `1` shows the plan with no invented entries, as before Place all 4. |
| `EDGE_TRADER_PLAN_DEMO_RV20` | `--demo` only: the SPY RV20 the demo's Opening plan reads (e.g. `12.3` for a day that is not calm). Default: 9.80, a calm day. |
| `EDGE_TRADER_NO_EARLY_STATUS` | `1` turns off the two order status reads right after a new entry is sent. |
| `EDGE_TRADER_NETLOG` | `0` turns off the network record in `data/netlog/` (answers, calls, waits, routes, refusals, lag) and its threads. On by default. |
| `EDGE_TRADER_QUOTE_STREAM` | Schwab's quote stream: `on` (default) takes the marks from it while it is live and has a quote for every symbol, so the REST quotes call is not made; `off` opens no stream and polls quotes over REST as before. |
| `EDGE_TRADER_OPEN_PROBE` | `1` turns on the opening probe: Schwab quotes and Break order previews around the open, timed in `data/netlog/`. It sends no order. Off by default. |
| `EDGE_TRADER_OPEN_PROBE_WINDOWS`, `EDGE_TRADER_OPEN_PROBE_PREVIEWS` | For a test run at another time: the probe's windows (`10:20:00-10:25:00`, comma separated) and preview times (`10:21:00,10:22:00`), ET. Default: `companion/open_probe.json`. |
| `EDGE_TRADER_PLAN_BUTTONS` | `1`, together with `EDGE_TRADER_BREAK_ENTRY=1` and `EDGE_SCANNER_URL`, puts Place / Cancel / Flip buttons on the Opening plan rows. Off by default. |
| `EDGE_TRADER_PLAN_AUTO` | `1`, together with the three switches above, adds the armed plan: after your Arm click it sends the day's break entries at 1 share and cancels the unfilled ones (after the pullback wait, at 09:35 ET, or when you take the other side of that name by hand). Off by default. |
| `EDGE_TRADER_PLAN_AUTO_FLIP` | `1`, together with the armed plan's switches (`EDGE_TRADER_PLAN_AUTO=1`), lets the armed plan flip and re-level its own resting entry. Off by default. |
| `EDGE_TRADER_PLAN_FLAT` | `1`, together with the plan buttons' switches, adds Flat all and the cover watch (Add stop) to the Opening plan. Needed for any size stage above 1 share. Off by default. |
| `EDGE_TRADER_PLAN_EARLY_REST` | `1`, together with `EDGE_TRADER_PLAN_AUTO=1` and the switches it needs, lets the armed plan rest each pick's entry at 09:30:59 ET on the first minute so far from Edge Scanner's trade prints (needs Edge Scanner PR #54). Off by default. |
| `EDGE_TRADER_PLAN_AUTO_CHASE` | `1`, together with `EDGE_TRADER_PLAN_AUTO=1` and the switches it needs, lets the armed plan chase a pick that already traded through its level: one limit entry at the capped price with its stop, once per pick a day. Off by default. |

## Good to know

- **Futures:** Schwab's API reports futures fills but not futures positions or orders, so Edge Trader
  shows futures realized P&L only and cannot trade futures.
- **ETFs** (SPY, SOXL, ...) trade and are managed exactly like stocks. Schwab labels them
  `COLLECTIVE_INVESTMENT`; Edge Trader sends their orders as `EQUITY`, the only stock type Schwab's
  order API accepts.
- **Options:** single calls and puts, bought or sold to open from the ticket and managed like stocks
  (close, cancel, stops, Auto B/E, partials, targets, trailing stops). Prices follow each contract's own
  steps (pennies, nickels or dimes). Schwab does not document trailing stops on options, so each one is
  first checked with Schwab's order preview; if Schwab would refuse it, nothing is sent. Multi-leg orders
  sent elsewhere are shown but not traded here (only spreads sent from Edge Trader are managed as one),
  and adjusted contracts (after a split or merger) are refused. Selling to open needs the matching option
  approval level on your Schwab account.
- **Leg guard:** Close and partials ask before they send when the contract looks like one leg of a
  bigger position: an opposite-side option of the same type on the same underlying, short calls
  against long shares (short puts against short shares), or a working multi-leg order on it. Closing
  one leg alone can leave the other uncovered; the warning says which, and nothing is sent unless you
  confirm.
- **Spreads have no stop at Schwab.** Schwab's API refuses stop orders on spreads, so a spread's stop
  is watched by the app: it reads both legs' real-time quotes and fires only after two separate checks
  at the stop price, during regular hours. By default it only alerts you (a red banner and an optional
  voice line) and sends nothing. Tick **Send when hit** and, when it fires, the app cancels the spread's
  target and any working close, then sends ONE close of everything the spread holds at natural plus 2
  price steps, never past the max loss. Once, never retried, and **only while the app is running and
  connected**: if the app or your PC is off, nothing protects the spread, and the most it can lose is its
  max loss. A red banner on the spread always says which mode its stop is in. Use it at your own risk.
- **Spread legs belong to the spread.** While a spread from Edge Trader is open, single-leg actions on
  its contracts are refused; close it from its own workbench. If something changes it outside the app
  (in thinkorswim), it is flagged and waits for you to check it and press Resolve.
- **No stop at entry:** a trade sent without a stop gets its R from the first stop you set from the
  app once Schwab shows it working (a stop set in thinkorswim does not count).
- **One stream per Schwab user:** Schwab allows one streamer connection per user. Edge Trader opens one
  for quotes (`EDGE_TRADER_QUOTE_STREAM`, default `on`), so another app on the same Schwab login
  that opens the streamer can disconnect it, or be disconnected. Set `EDGE_TRADER_QUOTE_STREAM=off` if another app needs the stream.
  Orders, the order list and the account are always REST, and the app keeps its own requests well
  under Schwab's limits.
- **A new entry can be rejected after HTTP 201.** Schwab can answer 201 and then reject the order (for
  example for buying power). The app reads the new order's status about 0.3 s and 1 s after the 201 and
  shows REJECTED with Schwab's reason within about a second; the 5 s orders poll still catches it if
  those reads fail, take over 1.5 s or are skipped during a rate-limit pause. The reads use a read-only
  Schwab client of their own, so a slow read never holds up your next order. Only Schwab's own status
  marks it rejected.
  `EDGE_TRADER_NO_EARLY_STATUS=1` turns the two reads off.
- **Schwab can reject a new exit while old exits work.** On 2026-11-06 Schwab answered HTTP 201 and then
  rejected new exits on short positions as "oversold/overbought", and the old exits stayed. Long
  positions are not confirmed either way. So Move stop and Replace target change the working order in
  place, and Close replaces the working stop (or else the target) with a market order. Partials, Set
  stop next to a target, and trails still send a new order: if Schwab rejects it, the app shows Schwab's
  reason and what is still working, and nothing else is sent. Use thinkorswim for those.
- **Planned risk is not maximum loss:** a stop becomes a market order when it triggers and can fill
  past its price on a gap or a halt.
- **Recording mode:** `.venv\Scripts\python.exe -m companion --private` hides positions carried from
  earlier sessions, their orders, the carried P&L and the account value, so you can record or share your
  screen while showing only today's trades. It only changes what is displayed; orders work as usual.
  `--demo` runs on invented data with no Schwab connection, and refuses every order (the ticket plans on
  invented quotes and an invented AAPL option chain, so you can try it).

## Contributing

Bug reports and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, tests and
the safety rules every change must keep. Please report security problems privately, as described in
[SECURITY.md](SECURITY.md), not in a public issue.

## Who made this

A day trader who wanted one-click, defined-risk brackets and fast trade management on Schwab, next to
his charts. Built by describing the problems to Claude Code.

- YouTube: [@tapetoedge](https://www.youtube.com/@tapetoedge)
- X: [@tapetoedge](https://x.com/tapetoedge)

Educational software, not financial advice. Not affiliated with Charles Schwab. No affiliate
relationship with anything shown here. You are responsible for your own trading decisions and every
order you send, and the software comes with no warranty.

## License

MIT. See [LICENSE](LICENSE). Schwabdev is MIT licensed by Tyler Bowers.
