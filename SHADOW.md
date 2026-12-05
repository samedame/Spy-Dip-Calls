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
