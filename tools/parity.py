"""Replay the bot's own engine on the research data and compare with the backtest ledger.

Usage: python3 tools/parity.py QUOTES_DIR BARS_CSV EXPECTED_TRADES_CSV
  QUOTES_DIR: one CSV per session (YYYYMMDD.csv) with lag,occ,bid,ask,bid_sz,ask_sz (10:00 ET is lag 0)
  BARS_CSV:   date,open,high,low,close,adj,spot1000 (consolidated daily bars + SPY spot at 10:00 ET)
  EXPECTED:   backtest trades with entry,exit,key,qty,ask,bid,pnl,reason
"""
import csv, sys, os, glob, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from dipcall.strategy import compute_signal, add_deltas, Quote
from dipcall.engine import new_state, morning_step

qdir, bars_csv, exp_csv = sys.argv[1:4]
D = lambda s: dt.date.fromisoformat(s)
bars = [dict(date=D(r['date']), open=float(r['open']), high=float(r['high']), low=float(r['low']), close=float(r['close']),
             adj=float(r['adj']), spot=float(r['spot1000']) if r['spot1000'] else None) for r in csv.DictReader(open(bars_csv))]
bars.sort(key=lambda b: b['date'])
bi = {b['date']: i for i, b in enumerate(bars)}
sessions = sorted(dt.date(int(f[-12:-8]), int(f[-8:-6]), int(f[-6:-4])) for f in glob.glob(f'{qdir}/*.csv'))
hol = {dt.date(2026, 12, 25), dt.date(2027, 1, 1), dt.date(2027, 1, 18)}
cal = sessions + [sessions[-1] + dt.timedelta(days=i) for i in range(1, 90)
                  if (sessions[-1] + dt.timedelta(days=i)).weekday() < 5 and sessions[-1] + dt.timedelta(days=i) not in hol]

def load(day):
    out = {}
    for r in csv.DictReader(open(f'{qdir}/{day:%Y%m%d}.csv')):
        if r['lag'] != '0': continue
        s = r['occ']
        out[s] = Quote(symbol=s, expiry=dt.date(2000 + int(s[:2]), int(s[2:4]), int(s[4:6])), strike=int(s[7:]) / 1000,
                       bid=float(r['bid']), ask=float(r['ask']), bid_size=int(r['bid_sz']), ask_size=int(r['ask_sz']))
    return out

st = new_state(1500.0)
for day in sessions:
    i = bi[day]
    sig = compute_signal(bars[i - 30:i]) if i >= 30 else None   # previous session's close
    q = None
    def quotes():
        global q
        if q is None: q = load(day)
        return q
    chain_fn = lambda: add_deltas([x for x in quotes().values() if x.ask >= 0], day, bars[i]['spot'], 360)
    held = lambda sym: quotes().get(sym)
    ste = lambda e: sum(1 for d in cal if day < d <= e)
    since = lambda e: sum(1 for d in cal if D(e) < d <= day)
    morning_step(st, day, sig, chain_fn, held, ste, since)

exp = list(csv.DictReader(open(exp_csv)))
got = st['trades']
print(f'bot trades {len(got)}  backtest trades {len(exp)}  bot end equity {st["equity"]:.2f}')
bad = 0
for a, b in zip(got, exp):
    same = (a['entry'] == b['entry'][:10] and a['exit'] == b['exit'][:10] and a['symbol'] == b['key'] and a['qty'] == int(b['qty'])
            and abs(a['ask'] - float(b['ask'])) < 1e-9 and abs(a['pnl'] - float(b['pnl'])) < 0.006 and a['reason'] == b['reason'])
    bad += not same
    print(('OK  ' if same else 'DIFF'), a['entry'], a['exit'], a['symbol'], a['qty'], a['ask'], a['pnl'], a['reason'], '|', b['entry'][:10], b['exit'][:10], b['key'], b['pnl'], b['reason'])
print('MISMATCHES', bad + abs(len(got) - len(exp)))
