"""Whole-bot replay: runs the real morning() code path (calendar, bars, chains, engine, Discord payloads, state, ledger)
day by day over the research archive with simulated clocks and fake feeds, then compares the ledger with the backtest.

Usage: python3 tools/replay_bot.py QUOTES_DIR BARS_CSV EXPECTED_TRADES_CSV [OUT_DIR]
Reference (verified bars): BARS_CSV=tests/fixtures/bars_verified_2017_2026.csv, EXPECTED=tests/fixtures/expected_trades_2026_verified.csv
(14 trades), with SPOT_CSV=<local research bars with date,spot1000> because the 10:00 spot is licensed data and not committed.
"""
import csv, sys, os, glob, json, datetime as dt, io, contextlib, tempfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
qdir, bars_csv, exp_csv = sys.argv[1:4]
# The 10:00 ET spot comes from licensed quote data, so the committed fixture leaves it out; SPOT_CSV (any CSV with date, spot1000,
# e.g. the local research bars) fills it in.
SPOT = {r['date']: float(r['spot1000']) for r in csv.DictReader(open(os.environ['SPOT_CSV'])) if r.get('spot1000')} if os.environ.get('SPOT_CSV') else {}
out = sys.argv[4] if len(sys.argv) > 4 else tempfile.mkdtemp()
shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
os.environ.update(DIPCALL_STATE_DIR=out, DRY_RUN='1', TRADIER_API_KEY='fake', START_EQUITY='1500')

from dipcall import bot, store, feeds
from dipcall.strategy import Quote
from dipcall.market_calendar import builtin_sessions
store.DIR = out; store.STATE = os.path.join(out, 'state.json'); store.LEDGER = os.path.join(out, 'ledger.csv')

D = dt.date.fromisoformat
BARS = [dict(date=D(r['date']), open=float(r['open']), high=float(r['high']), low=float(r['low']), close=float(r['close']),
             adj=float(r['adj']), spot=float(r['spot1000']) if r.get('spot1000') else SPOT.get(r['date'])) for r in csv.DictReader(open(bars_csv))]
BI = {b['date']: b for b in BARS}
SESS = sorted(dt.date(int(f[-12:-8]), int(f[-8:-6]), int(f[-6:-4])) for f in glob.glob(f'{qdir}/*.csv'))
CLOCK = {}

def load(day):
    if day not in CLOCK:
        q = {}
        for r in csv.DictReader(open(f'{qdir}/{day:%Y%m%d}.csv')):
            if r['lag'] != '0': continue
            s = r['occ']
            q[s] = Quote(symbol=s, expiry=dt.date(2000 + int(s[:2]), int(s[2:4]), int(s[4:6])), strike=int(s[7:]) / 1000,
                         bid=float(r['bid']), ask=float(r['ask']), bid_size=int(r['bid_sz']), ask_size=int(r['ask_sz']))
        CLOCK.clear(); CLOCK[day] = q
    return CLOCK[day]

class FakeTradier:
    def __init__(self, key=None): self.today = bot.now_et().date()
    def spot(self): return BI[self.today]['spot'], {}
    def expirations(self): return sorted({q.expiry for q in load(self.today).values()})
    def chain(self, e): return [Quote(**vars(q)) for q in load(self.today).values() if q.expiry == e]
    def option_quote(self, sym): q = load(self.today).get(sym[-15:]); return Quote(**vars(q)) if q else None
    def calendar(self, y, m):
        start = dt.date(y, m, 1); end = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(1))
        bi = builtin_sessions(start, end)
        out = {d: c for d, c in bi.items() if d < SESS[0] or d > SESS[-1]}       # outside the archive: NYSE rules
        out.update({d: bi.get(d, '16:00') for d in SESS if start <= d <= end})   # inside: the archive's own sessions
        return out
    def history(self, a, b): return [dict(x) for x in BARS if a <= x['date'] <= b]

bot.Tradier = FakeTradier
bot.yahoo_bars = lambda days=200: [dict(x) for x in BARS if x['date'] < bot.now_et().date()]
bot.time.sleep = lambda s: None
posts = []
bot.notify.post = lambda embeds, content=None: posts.append(dict(day=str(bot.now_et().date()), embeds=embeds))

for day in SESS:
    os.environ['FAKE_NOW'] = f'{day.isoformat()}T09:59:30'
    with contextlib.redirect_stdout(io.StringIO()):
        bot.morning()

st = json.load(open(store.STATE)); got = st['trades']; exp = list(csv.DictReader(open(exp_csv)))
bad = abs(len(got) - len(exp))
for a, b in zip(got, exp):
    ok = (a['entry'] == b['entry'][:10] and a['exit'] == b['exit'][:10] and a['symbol'] == b['key'] and a['qty'] == int(b['qty'])
          and abs(a['pnl'] - float(b['pnl'])) < 0.006 and a['reason'] == b['reason'])
    bad += not ok
kinds = {}
for p in posts:
    for e in p['embeds']: kinds[e['title'].split(' ')[0] + ' ' + e['title'].split(' ')[1]] = kinds.get(e['title'].split(' ')[0] + ' ' + e['title'].split(' ')[1], 0) + 1
print(f"sessions {len(SESS)}  trades bot {len(got)} vs backtest {len(exp)}  mismatches {bad}  end equity {st['equity']:.2f}")
print('ledger rows', sum(1 for _ in open(store.LEDGER)) - 1, ' discord posts', len(posts), kinds)
json.dump(posts, open(os.path.join(out, 'discord_payloads.json'), 'w'), indent=1, default=str)
buys = [e for p in posts for e in p['embeds'] if e['title'].startswith('🟢 BUY')]
if buys and not os.environ.get('QUIET'): print('sample BUY embed:'); print(json.dumps(buys[0], indent=1)[:2500])
sh = json.load(open(store.SHADOW))
print('shadow books:'); [print('  ' + l) for l in __import__('dipcall.shadow', fromlist=['x']).summary_lines(sh['books'], sh.get('started'))]
ctrl = 'MISMATCH ' + sh['control_mismatch'] if sh.get('control_mismatch') else 'ok'
print('shadow control (BASE == live ledger):', ctrl, ' iv21 days recorded:', len(sh['iv21']))
fills = sum(1 for _ in open(store.FILLS)) - 1 if os.path.exists(store.FILLS) else 0
print('suggested fills logged:', fills)
bad += ctrl != 'ok'
sys.exit(1 if bad and not os.environ.get('NO_COMPARE') else 0)
