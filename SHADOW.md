# Shadow books: pre-registered review rule (written 2026-12-05, before any live shadow result)

The bot trades and alerts only the frozen rule (1074506). Alongside it, `dipcall/shadow.py` runs eight paper books on the same live
quotes, never posted to Discord or traded:

| Book | One change from the frozen rule | Backtest (2018-21 / 2022-25 / 2026 H1 / 2026 H2) |
|---|---|---|
| BASE | none (control: must equal the live ledger) | +25.0 / +10.3 / +55.9 / +30.1 |
| TR_above100 | signal-day SPY above its 100-session average | +93.9 / +33.7 / -7.8 / +47.0 |
| TR_ddlt5 | SPY within 5% of its 252-session high | +43.2 / +32.1 / -10.0 / +42.2 |
| VR_ivlt20 | 21-day ATM implied vol under 20% | +49.4 / +162.4 / -7.8 / +32.9 |
| SD_otm0.05 | skip rungs more than 5% out of the money | +47.4 / +25.1 / -8.5 / +44.5 |
| SP_pct0.10 | spread cap 10% instead of 35% | +34.2 / +12.3 / -10.5 / +31.4 |
| ST_0.8 | stop at -80% instead of -50% | +114.3 / +79.1 / -6.4 / +34.1 |
| EX_monthly | standard monthly expiries only | +165.3 / +10.8 / +77.4 / +50.1 |

Each beat the frozen rule in 3 of 4 backtest windows and failed the pre-registered pass rule, mostly because the 2026 H1 result
rests on one winning trade. With 195 variants tested, several 3-of-4 results are expected by chance. These books are a screen,
not evidence.

Replay check (2026 OPRA archive, windows run separately): every book reproduced its backtest result for 2026 H2 exactly, and for
2026 H1 apart from positions still open at the window's end. BASE matched the live engine trade for trade.

## Review rule (fixed now; do not change after seeing results)
1. **When:** at the first weekly summary after the live BASE book has closed **30 trades**, or on **2028-12-31**, whichever is first.
   At about 15-18 trades a year that is roughly mid-2028.
2. **A book qualifies only if all hold over the forward period:**
   - higher ending equity than BASE;
   - still higher with its single best trade removed (and BASE's single best trade removed);
   - maximum drawdown no worse than 1.25× BASE's;
   - BASE still matches the live ledger (no `control_mismatch`).
3. **At most one change is adopted:** the qualifying book with the highest equity after removing its best trade. Adopting it means a
   new frozen version (1074506-v2) with its own spec and hash; the old rule's track record stays separate.
4. If none qualifies, nothing changes and the shadow books keep running.
5. No book is added, removed or redefined before the review. A new idea gets its own book with its own start date and its own
   review, and is never compared over a period it was chosen from.

## Addendum 1 (2026-12-05, before any live shadow result): e-values reported, review rule unchanged
The Friday summary now also shows a betting e-process per book (`dipcall/evalue.py`): excess per closed trade = return on cost
minus SPY's return over the same entry-to-exit closes; under "no edge" the chance it ever reaches 20 is at most 5% however often it
is looked at. It is reported for information. It does not change the review rule above; a book reaching 20 before the review is
noted, not adopted. Expect values near 1 for years: at about 15 trades a year an edge of the backtested size needs hundreds of trades.

## Addendum 2 (2026-12-05, before any live shadow result): verified bars, and one new book (HD_12)
**Bar source.** The windows above were computed on Nasdaq-only daily bars. A data audit (2026-12-05) built consensus bars (median
of Yahoo, Tradier and a 1-minute archive) and found the signal history also needs warm-up rows from before the window. On those
verified bars the 203-variable test was rerun. The original eight books are kept unchanged, as rule 5 requires, but three of them
no longer reach 3 of 4 windows: TR_ddlt5, SD_otm0.05 and ST_0.8 are now "Drop". They keep running for the record; treat them as
controls, not candidates. Verified-bar returns, % (2018-05..2021 / 2022-25 / 2026 H1 / 2026 H2; frozen rule +103.1 / +9.5 / +54.2 / +30.1):

| Book | Verified bars | Verdict |
|---|---|---|
| TR_above100 | +106.5 / +25.6 / -5.7 / +47.0 | near miss |
| TR_ddlt5 | +42.9 / +24.1 / -7.9 / +42.2 | drop |
| VR_ivlt20 | +107.6 / +157.0 / -5.7 / +32.9 | near miss |
| SD_otm0.05 | +89.8 / +21.9 / -8.5 / +44.5 | drop |
| SP_pct0.10 | +131.1 / +10.8 / -8.4 / +31.4 | near miss |
| ST_0.8 | +90.6 / +71.6 / -6.6 / +34.1 | drop |
| EX_monthly | +168.4 / +10.8 / +75.8 / +50.1 | near miss |

**New book HD_12** (time exit on the 12th session instead of the 10th; a contract also needs at least 12 sessions to expiry). It was
the strongest near miss on verified bars: +162.3 / +137.2 / +118.1 / +14.6, beating the frozen rule in the first three windows and
losing in 2026 H2. It was chosen from those windows, so under rule 5 it gets:
- **its own start date**: the first morning run after this commit, stored as `started` in its book (`state/shadow.json`);
- **its own review**: after HD_12 itself has closed 30 trades, or on 2029-06-30, whichever is first, using the same tests as rule 2
  but against BASE over HD_12's own forward period only (BASE trades closed before HD_12's start date do not count);
- it can only be adopted through that review, and rule 3 (at most one change) still applies across both reviews.

Replay check (2026 OPRA archive, verified bars, windows run separately): BASE gave +54.2% / +30.1% and every book, HD_12 included,
reproduced its verified-bar backtest for both halves of 2026 to the 0.1%.
