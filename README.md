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
- **🟢 BUY** (10:00 ET): the contract, quantity, a suggested limit at the mid (raise to the ask after ~5 minutes if unfilled), cost vs budget, delta, days to expiry, spread, stop trigger, time-exit date, and why it fired.
- **⏳ HOLD** (10:00 ET daily while holding): current bid, value, and sessions left.
- **🔴 / 🟢 SELL** (10:00 ET): stop or time exit, a suggested limit at bid + ¼ spread (drop to the bid after ~5 minutes if unfilled), P&L under both cost models and the new equity.
- **⚪ No trade or ignored signal**: why nothing was bought (ladder log, position already open, exited today).
- **📊 Weekly summary** (Friday evening), plus **❌ error** alerts.

## Your side: fills, cash and the journal (added 2026-12-05)
The all-variables test (195 single changes) found no rule change worth adding. The only things that helped in every window were
execution and cash, so the alerts now carry them. The rule, the ledger and the sizing are unchanged (still the frozen ask/bid model).
- **Entries:** place a limit at the mid shown in the alert. If it hasn't filled in about 5 minutes, raise it to the ask shown (the price
  the model assumes). Don't chase above it. Tested as EP_mid: beat the frozen fill in every window.
- **Exits (stop or time):** limit at bid + ¼ of the spread; if unfilled after about 5 minutes, sell at the bid. Tested as XP_25.
- **Idle cash:** keep the uninvested balance earning interest (Robinhood's brokerage cash sweep or a money-market fund). Tested as
  IY_tbill: +12 points in 2022-25. Nothing in the bot changes for this.
- **A minute or two of delay is fine:** filling at 10:01 instead of 10:00 made no measurable difference.
- **Log every real fill** in `journal/my_fills.csv` (`date,side,symbol,qty,fill_price,notes`; side is `buy` or `sell`, symbol as in
  the alert, e.g. `SPY260227C00715000`). Edit it on github.com; the bot never writes to this file. The bot logs its suggested
  prices in `state/fills_intended.csv`. `python3 tools/fill_report.py` shows where your fills land inside the spread and how many
  dollars they saved versus the model. If your fills don't come in near the mid, the tested improvement isn't real for you.

## Shadow books (never traded or alerted)
The morning run also advances eight paper books, the frozen rule (BASE, a control that must match the live ledger) plus the seven
3-of-4 near misses: trend above SMA100, within 5% of the high, 21-day IV < 20%, strikes ≤ 5% OTM, 10% spread cap, −80% stop, monthly
expiries only. They share the live quotes and never touch the real alert; a failure there is logged and ignored. The weekly summary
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
- **Unit tests:** 28 tests (`python -m unittest discover -s tests`). `tests/test_shadow.py` covers the shadow selection (identical to the frozen pick on 300 random chains with no change applied), the trend, drawdown and IV filters, the IV calculation, the −80% stop and the limit-price rounding. `tests/test_bot.py` covers the signal formula, delta, ladder and tie rules, spread and session rules, stop threshold, invalid quotes, one-position-at-a-time and no re-entry on an exit day, the NYSE 2026 holidays and early closes, Tradier parsing, and contract names.
- **Parity with the backtest:** replaying the bot's own engine on the 2026 Databento OPRA 10:00 ET quotes (210 sessions) gave **15 of 15 identical trades** (same entry, exit, contract, quantity and P&L to the cent) and ending equity **$2,723.88**, the same as the independent rebuild. Command: `tools/parity.py`.
- **Whole-bot replay:** the real `morning()` code path, with simulated clocks and fake feeds over the same 210 sessions, produced the same 15 trades and 15 ledger rows. It also generated 82 Discord payloads (15 BUY, 52 HOLD, 15 SELL, 8 ignored or no-trade). Command: `tools/replay_bot.py`. After the 2026-12-05 update the same replay still gives 15 of 15 trades and $2,723.88; the BASE shadow book matches the ledger, and each shadow book reproduces its backtest result for 2026 H2 exactly (H1 too, apart from positions still open at the window's end).
- **Signal parity:** checked every day from 2018-06 to 2026-11 (2,127 days). The bot fired 185 signals and the research code fired 185, with 0 mismatches.
- **Not tested here:** live Tradier, Yahoo and Discord calls (no keys in the build environment), and GitHub Actions timing. Run `ping` first.

The research quote files are licensed (Databento) and are **not** included. The parity tools take local paths.

## Known limits
- Real fills will differ from the model. The ledger still assumes the ask on entry and the bid on exit; the mid-price limits are an improvement to verify with `journal/my_fills.csv`, not something the ledger counts.
- The edge is unproven. It was picked from 2,107,392 configurations, and the 2026 data was used in its design. Keep positions small.
