"""Compare your real fills (journal/my_fills.csv, typed by you) with the bot's suggested fills (state/fills_intended.csv).

Usage: python3 tools/fill_report.py [STATE_DIR] [JOURNAL_CSV]
Matches rows by date, side and symbol (the 15-character OCC code, with or without the SPY prefix).
Reports, per side, where your price landed inside the 10:00 ET spread (0 = bid, 1 = ask) and the dollars saved or lost
versus the frozen model (buy at the ask, sell at the bid) and versus the supported fill model (buy at bid + 3/4 of the spread,
sell at the bid), which passed the 203-variable test on verified bars.
"""
import csv, os, sys

state = sys.argv[1] if len(sys.argv) > 1 else 'state'
jour = sys.argv[2] if len(sys.argv) > 2 else 'journal/my_fills.csv'
want = {(r['date'], r['side'], r['symbol'][-15:]): r for r in csv.DictReader(open(os.path.join(state, 'fills_intended.csv')))} \
    if os.path.exists(os.path.join(state, 'fills_intended.csv')) else {}
got = [r for r in csv.DictReader(open(jour))] if os.path.exists(jour) else []
rows, unmatched = [], []
for r in got:
    k = (r['date'].strip(), r['side'].strip().lower(), r['symbol'].strip()[-15:])
    w = want.get(k)
    if not w or not r['fill_price'].strip():
        unmatched.append(r); continue
    bid, ask, px, qty = float(w['bid']), float(w['ask']), float(r['fill_price']), int(r.get('qty') or w['qty'])
    pos = (px - bid) / (ask - bid) if ask > bid else 0.5
    sign = 1 if k[1] == 'buy' else -1
    vs_model = -sign * (px - float(w['model_price'])) * 100 * qty
    tested = bid + 0.75 * (ask - bid) if k[1] == 'buy' else bid
    vs_tested = -sign * (px - tested) * 100 * qty
    rows.append((k, qty, bid, ask, px, pos, vs_model, vs_tested))
print(f'{len(rows)} matched fills, {len(unmatched)} unmatched journal rows, {len(want)} suggested fills logged by the bot')
for side in ('buy', 'sell'):
    s = [x for x in rows if x[0][1] == side]
    if not s: continue
    print(f"\n{side.upper()}: {len(s)} fills · average position in spread {sum(x[5] for x in s) / len(s):.2f} (0 = bid, 1 = ask)")
    print(f"  vs frozen model (ask/bid): ${sum(x[6] for x in s):+,.2f}   vs supported model (3/4 spread / bid): ${sum(x[7] for x in s):+,.2f}")
    for x in s:
        print(f"  {x[0][0]} {x[0][2]} x{x[1]}  bid {x[2]:.2f} ask {x[3]:.2f} filled {x[4]:.2f}  spread pos {x[5]:.2f}  vs model ${x[6]:+.2f}")
for r in unmatched:
    print('unmatched:', dict(r))
