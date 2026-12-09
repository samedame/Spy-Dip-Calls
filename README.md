# spy-dipcall-1074506 — Discord alert bot for the frozen SPY dip-call strategy

Alert-only. It never places orders. This is research, not financial advice.

## The rule (frozen config 1074506, exactly as backtested)
1. **Signal at the close of session i.** The 3-session dividend-adjusted return is ≤ −0.75 × the 20-day standard deviation of daily returns × √3, **and** the close sits in the bottom quarter of the day's range: (close − low)/(high − low) < 0.25.
2. **Entry check at 10:00 ET on session i+1**, only if no position is open and the last exit was on an earlier session.
3. **Contract:** SPY calls with 2–45 calendar days to expiry. Each quote must have 0 < bid ≤ ask, bid size > 0, ask size > 0, and a spread 2(ask − bid)/(ask + bid) ≤ 35%.
   - **Expiry:** the one with days to expiry in [17, 28] nearest 21 (ties go to the shorter).
   - **Delta:** Black-Scholes on the mid, using SPY's last price at 10:00, r = 4%, q = 1.2%, and T = (days to expiry + minutes to today's close/1440)/365.
4. **Delta ladder 0.30 → 0.20 → 0.15 → 0.10 → 0.075 → 0.05.** For each rung, take the contract with the nearest delta (ties go to the lower strike); reject it if it's more than 0.12 away. A rung is skipped if there are fewer than 10 sessions to expiry, the spread is over 35%, the ask is ≤ $0.05, or not even one contract is affordable.
5. **Size:** quantity = min(ask size, floor(5% of strategy equity ÷ (101 × ask + $3.30))).
6. **Exits, checked only at 10:00 ET each session:**
   - **Stop:** sell if 99 × bid − cost ≤ −50% of cost. The BUY alert shows this as a bid trigger price.
   - **Time exit:** otherwise sell on the 10th session after entry.
   - **No valid bid at the time exit:** the ledger books a full loss, as the backtest did.
7. **Equity:** a strategy ledger that starts at $1,500 (`START_EQUITY`). It also records a "realistic-fee" P&L (fills ¾ of the way into the spread, about $0.08 of fees per contract) next to the frozen-model P&L. Decisions always follow the frozen model.

**Do not** place a resting stop order at Robinhood. The tested stop is checked only once a day at 10:00 ET.

## What you'll see in Discord
- **🟡 SIGNAL** (about 16:35 ET): today's close triggered; the bot will look for a contract at 10:00 ET tomorrow.
- **🟢 BUY** (10:00 ET): the contract, quantity, a three-step limit (mid, then 75% of the spread after ~2 minutes, then the ask after ~5), cost vs budget, delta, days to expiry, spread, stop trigger, time-exit date, and why it fired.
- **⏳ HOLD** (10:00 ET daily while holding): current bid, value, and sessions left.
- **🔴 / 🟢 SELL** (10:00 ET): stop or time exit, a suggested limit at bid + ¼ spread (drop to the bid after ~2 minutes if unfilled), P&L under both cost models and the new equity.
- **⚪ No trade or ignored signal**: why nothing was bought (ladder log, position already open, exited today).
- **📊 Weekly summary** (Friday evening), plus **❌ error** alerts.

## Your side: fills, cash and the journal (added 2026-12-05)
The all-variables test found no rule change worth adding. It was rerun on verified (consensus) bars on 2026-12-05; the three
changes that passed there are a fill, a cash and a timing change, so the alerts carry those. The rule, the ledger and the sizing are
unchanged (still the frozen ask/bid model).
- **Entries, three steps:** start at the mid shown in the alert. If it hasn't filled in about 2 minutes, raise to the second price
  (bid + ¾ of the spread). If still unfilled by about 5 minutes, the ask (what the model assumes). Don't chase above it.
  Buying at ¾ of the spread passed on verified bars (EP_75) and is close to where real 2026 fills landed (about 0.71-0.73 of the
  spread). The mid is a free first try, not a proven gain: EP_mid was a near miss on verified bars (it lost in 2022-25).
- **Exits (stop or time):** limit at bid + ¼ of the spread; if unfilled after about 2 minutes, sell at the bid. This is a cheap try,
  not a proven gain: XP_25 beat the frozen fill on verified bars but failed the robustness checks.
- **Idle cash:** keep the uninvested balance earning interest (Robinhood's brokerage cash sweep or a money-market fund). Tested as
  IY_tbill: +12 points in 2022-25. Nothing in the bot changes for this.
- **A minute or two of delay is fine:** filling at 10:01 instead of 10:00 made no measurable difference.
- **Log every real fill** in `journal/my_fills.csv` (`date,side,symbol,qty,fill_price,notes`; side is `buy` or `sell`, symbol as in
  the alert, e.g. `SPY260227C00715000`). Edit it on github.com; the bot never writes to this file. The bot logs its suggested
  prices in `state/fills_intended.csv`. `python3 tools/fill_report.py` shows where your fills land inside the spread and how many
  dollars they saved versus the frozen model and versus the supported model (buy at ¾ of the spread, sell at the bid). The bot also
  logs the second-step price (`step_limit`). If your buys land above ¾ of the spread, the backtested edge is smaller for you.

## Shadow books (never traded or alerted)
The morning run also advances nine paper books: the frozen rule (BASE, a control that must match the live ledger), the seven
3-of-4 near misses from the first test (trend above SMA100, within 5% of the high, 21-day IV < 20%, strikes ≤ 5% OTM, 10% spread
cap, −80% stop, monthly expiries only), and HD_12 (time exit on the 12th session), added 2026-12-05 with its own start date and
review. On verified bars three of the original seven (within 5% of the high, ≤ 5% OTM, −80% stop) dropped out; they keep running as
pre-registered (`SHADOW.md`, addendum 2). They share the live quotes and never touch the real alert; a failure there is logged and ignored. The weekly summary
lists each book's equity. The rule for ever adopting one is pre-registered in `SHADOW.md` (earliest review: 30 BASE trades).
Files: `state/shadow.json`, `state/shadow_log.csv`. The Friday summary also shows an e-value per book and for the live ledger
(`dipcall/evalue.py`; 20 = an edge over SPY shown at the 5% level, valid however often you look). Expect it to sit near 1 for years.

## Setup
1. Create the public repo `samedame/Spy-Dip-Calls` (public, so Actions minutes are free). Push with git or the `gh` CLI; uploading through the web drops the `.github` folder.
   ```
   (already created; code lives at the repo root)
   https://github.com/samedame/Spy-Dip-Calls
   ```
2. Add repo secrets:
   - `DISCORD_WEBHOOK_URL`
   - `TRADIER_API_KEY` (the production key your other bots use)
   - optional: `START_EQUITY` (default 1500)
3. Actions → **dipcall** → Run workflow → mode `ping`. Expect a ✅ message showing SPY's price, the number of expirations, and the latest signal reading. Then try `status`.
4. Scheduler jobs (already added to the open-scheduler Worker on 2026-12-05; the workflow declares the Worker's `scheduled_for_et` and `trigger` inputs):

   | Job | Repo | Workflow | Ref | Inputs | Time (ET, weekdays) |
   |---|---|---|---|---|---|
   | spy-dipcall-morning | samedame/Spy-Dip-Calls | dipcall.yml | main | `{"mode":"morning"}` | 09:55 |
   | spy-dipcall-evening | samedame/Spy-Dip-Calls | dipcall.yml | main | `{"mode":"evening"}` | 16:35 |

   - The morning run waits until 10:00:00 ET before reading quotes.
   - GitHub cron backups exist. Each run is ignored if it falls outside its time window or the same run already finished that day.
   - Any run more than 5 minutes late is labelled "late".

## Data
- **Tradier:** SPY last price, option chains with bid/ask/sizes, the held contract's quote, and the market calendar. If the calendar call fails, built-in NYSE rules are used.
- **Yahoo chart API:** consolidated daily bars with adjusted close for the signal. Tradier daily history is the fallback (flagged).
- If Yahoo and Tradier disagree on the close location right at the 0.25 line, the alert says so.
- `state/state.json` and `state/ledger.csv` are committed back after each run.

## Verification (done before delivery)
- **Unit tests:** 31 tests (`python -m unittest discover -s tests`). `tests/test_shadow.py` covers the shadow selection (identical to the frozen pick on 300 random chains with no change applied), the trend, drawdown and IV filters, the IV calculation, the −80% stop, the 12-session hold and the limit-price rounding (including the ¾-spread step). `tests/test_bot.py` covers the signal formula, delta, ladder and tie rules, spread and session rules, stop threshold, invalid quotes, one-position-at-a-time and no re-entry on an exit day, the NYSE 2026 holidays and early closes, Tradier parsing, and contract names.
- **Parity with the backtest:** replaying the bot's own engine on the 2026 Databento OPRA 10:00 ET quotes (210 sessions) gave **15 of 15 identical trades** (same entry, exit, contract, quantity and P&L to the cent) and ending equity **$2,723.88**, the same as the independent rebuild. Command: `tools/parity.py`.
- **Whole-bot replay:** the real `morning()` code path, with simulated clocks and fake feeds over the same 210 sessions, produced the same 15 trades and 15 ledger rows. It also generated 82 Discord payloads (15 BUY, 52 HOLD, 15 SELL, 8 ignored or no-trade). Command: `tools/replay_bot.py`. After the 2026-12-05 update the same replay still gives 15 of 15 trades and $2,723.88; the BASE shadow book matches the ledger, and each shadow book reproduces its backtest result for 2026 H2 exactly (H1 too, apart from positions still open at the window's end).
- **Verified-bar replay (2026-12-05, now the reference):** a data audit found the original research bars (Nasdaq-only) differ from
  consensus daily bars, and the backtest needs warm-up history before its window. On consensus bars with warm-up the matching 2026
  backtest is **14 trades, +84.2%**. The whole-bot replay on those bars gives **14 of 14 identical trades** and ending equity
  **$2,762.29**, BASE matches the ledger, and every shadow book (HD_12 included) reproduces its verified-bar backtest in both halves of
  2026. The bars and expected trades are committed as fixtures:
  `SPOT_CSV=<local research bars> python3 tools/replay_bot.py QUOTES_DIR tests/fixtures/bars_verified_2017_2026.csv tests/fixtures/expected_trades_2026_verified.csv`
  (the 10:00 ET spot comes from the licensed quote data, so it is read from a local file and not committed).
  The live bot reads Yahoo bars, which agree with the consensus bars; the older Nasdaq-bar replay above is kept for history.
- **Signal parity:** checked every day from 2018-06 to 2026-11 (2,127 days). The bot fired 185 signals and the research code fired 185, with 0 mismatches.
- **Not tested here:** live Tradier, Yahoo and Discord calls (no keys in the build environment), and GitHub Actions timing. Run `ping` first.

The research quote files are licensed (Databento) and are **not** included. The parity tools take local paths.

## Known limits
- Real fills will differ from the model. The ledger still assumes the ask on entry and the bid on exit; the limit ladder is an improvement to verify with `journal/my_fills.csv`, not something the ledger counts.
- The edge is unproven. It was picked from 2,107,392 configurations, and the 2026 data was used in its design. Keep positions small.

## Market data source (2026-12-09)

Option chains, single-contract quotes, the SPY spot and the second-source daily bars now come from **Alpaca's free
market-data plan first** (repo secrets `ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`; optional variable
`ALPACA_OPTIONS_FEED`, default `indicative`) and from Tradier second, call by call (`dipcall/feeds.py: market()`).
The trading calendar comes from Tradier when it answers, else from the built-in NYSE rules. Run mode `ping` to see
which source answered. Free-plan Alpaca option quotes are indicative (derived from OPRA, not exchange quotes), so treat
suggested limit prices as estimates.
