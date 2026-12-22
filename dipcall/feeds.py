"""Market data. Standard library only.

  market()  -> Market: Alpaca free market data first (ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY), Tradier second
               (TRADIER_API_KEY), per call. Alpaca's free option quotes are *indicative* (derived from OPRA, not exchange
               quotes); Market.sources records which source answered each kind of request so alerts can say so.
  Tradier   -> quotes, chains, calendar, history (needs a funded Tradier account for market data).
  yahoo_bars -> consolidated adjusted daily bars (the signal source).
"""
import json, time, datetime as dt, urllib.request, urllib.parse, os
from zoneinfo import ZoneInfo
from .strategy import Quote
from . import alpaca_options as alp

TRADIER = 'https://api.tradier.com/v1'
UA = 'Mozilla/5.0 (dipcall-1074506 alert bot)'


def _get(url, headers, tries=3, timeout=20):
    err = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            err = e; time.sleep(1.5 * (i + 1))
    raise RuntimeError(f'GET failed {url.split("?")[0]}: {err}')


class Tradier:
    name = 'tradier'

    def __init__(self, key=None):
        self.key = key or os.environ.get('TRADIER_API_KEY', '')
        if not self.key:
            raise RuntimeError('TRADIER_API_KEY is not set')

    def get(self, path, **params):
        url = f'{TRADIER}{path}?{urllib.parse.urlencode(params)}'
        return _get(url, {'Authorization': f'Bearer {self.key}', 'Accept': 'application/json'})

    @staticmethod
    def _list(x):
        if x is None: return []
        return x if isinstance(x, list) else [x]

    def quotes(self, symbols):
        j = self.get('/markets/quotes', symbols=','.join(symbols), greeks='false')
        return {q['symbol']: q for q in self._list((j.get('quotes') or {}).get('quote'))}

    def spot(self):
        q = self.quotes(['SPY'])['SPY']
        return float(q['last']), q

    def expirations(self):
        j = self.get('/markets/options/expirations', symbol='SPY', includeAllRoots='true')
        return [dt.date.fromisoformat(d) for d in self._list((j.get('expirations') or {}).get('date'))]

    def chain(self, expiry):
        j = self.get('/markets/options/chains', symbol='SPY', expiration=expiry.isoformat(), greeks='false')
        out = []
        for o in self._list((j.get('options') or {}).get('option')):
            if o.get('option_type') != 'call' or o.get('root_symbol', 'SPY') != 'SPY':
                continue
            out.append(to_quote(o))
        return out

    def option_quote(self, occ15):
        sym = 'SPY' + occ15[-15:]
        q = self.quotes([sym]).get(sym)
        return to_quote(q) if q else None

    def calendar(self, year, month):
        j = self.get('/markets/calendar', month=f'{month:02d}', year=str(year))
        days = self._list(((j.get('calendar') or {}).get('days') or {}).get('day'))
        out = {}
        for d in days:
            if d.get('status') == 'open':
                end = (d.get('open') or {}).get('end', '16:00')
                out[dt.date.fromisoformat(d['date'])] = end
        return out

    def history(self, start, end):
        j = self.get('/markets/history', symbol='SPY', interval='daily', start=start.isoformat(), end=end.isoformat())
        rows = self._list((j.get('history') or {}).get('day'))
        return [dict(date=dt.date.fromisoformat(r['date']), open=float(r['open']), high=float(r['high']), low=float(r['low']),
                     close=float(r['close']), adj=float(r['close'])) for r in rows]


class AlpacaMarket:
    """Same interface as Tradier, backed by Alpaca's free data plan. calendar() is not offered (Calendar falls back to
    Tradier, then to its built-in NYSE rules)."""
    name = 'alpaca'
    CHAIN_DAYS = 50          # covers DTE_MAX 45 and the shadow books' nearest-21 search

    def __init__(self):
        if not alp.have_keys():
            raise RuntimeError('ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY are not set')
        self._calls = None

    def spot(self):
        js = alp.stock_snapshot('SPY')
        p = (js.get('latestTrade') or {}).get('p') or (js.get('minuteBar') or {}).get('c') or (js.get('dailyBar') or {}).get('c')
        if not p:
            raise RuntimeError('Alpaca stock snapshot has no SPY price')
        return float(p), {'symbol': 'SPY', 'last': float(p), 'source': 'alpaca-iex'}

    def _chain_rows(self):
        if self._calls is None:
            today = dt.datetime.now(ZoneInfo('America/New_York')).date()
            S = self.spot()[0]
            self._calls = [r for r in alp.chain('SPY', type='call', exp_gte=today, exp_lte=today + dt.timedelta(days=self.CHAIN_DAYS),
                                                strike_gte=round(S * 0.80), strike_lte=round(S * 1.30)) if r['root'] == 'SPY']
        return self._calls

    def expirations(self):
        return sorted({r['exp'] for r in self._chain_rows()})

    def chain(self, expiry):
        return [_alp_quote(r) for r in self._chain_rows() if r['exp'] == expiry]

    def option_quote(self, occ15):
        sym = 'SPY' + occ15[-15:]
        r = alp.snapshots([sym]).get(sym)
        return _alp_quote(r) if r else None

    def calendar(self, year, month):
        raise RuntimeError('Alpaca calendar not used')

    def history(self, start, end):
        rows = alp.stock_daily_bars('SPY', start, end)
        return [dict(date=r['date'], open=r['open'], high=r['high'], low=r['low'], close=r['close'], adj=r['close']) for r in rows]


def _alp_quote(r):
    sym = r['occ'][-15:]
    return Quote(symbol=sym, expiry=r['exp'], strike=r['K'], bid=r['bid'], ask=r['ask'], bid_size=int(r['bid_size']), ask_size=int(r['ask_size']))


class Market:
    """Tries each source in order for every call; remembers which one answered (sources[method] = name)."""
    def __init__(self, sources):
        self.chain_sources = [s for s in sources if s is not None]
        if not self.chain_sources:
            raise RuntimeError('No market-data source: set ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY (or TRADIER_API_KEY)')
        self.sources, self.errors = {}, {}

    @property
    def name(self):
        return '+'.join(getattr(s, 'name', type(s).__name__.lower()) for s in self.chain_sources)

    def _call(self, method, *a):
        errs = []
        for src in self.chain_sources:
            try:
                out = getattr(src, method)(*a)
                self.sources[method] = getattr(src, 'name', type(src).__name__.lower())
                return out
            except Exception as e:  # noqa: BLE001
                errs.append(f"{getattr(src, 'name', type(src).__name__.lower())}: {e}")
        self.errors[method] = errs
        raise RuntimeError(f'{method} failed: ' + '; '.join(errs))

    def spot(self): return self._call('spot')
    def expirations(self): return self._call('expirations')
    def chain(self, expiry): return self._call('chain', expiry)
    def option_quote(self, occ15): return self._call('option_quote', occ15)
    def calendar(self, year, month): return self._call('calendar', year, month)
    def history(self, start, end): return self._call('history', start, end)


def market():
    srcs = []
    if alp.have_keys():
        srcs.append(AlpacaMarket())
    if os.environ.get('TRADIER_API_KEY'):
        srcs.append(Tradier())
    return Market(srcs)


def _f(x, d=0.0):
    try:
        return float(x) if x is not None else d
    except (TypeError, ValueError):
        return d


def to_quote(o):
    sym = o['symbol'][-15:]
    return Quote(symbol=sym, expiry=dt.date(2000 + int(sym[:2]), int(sym[2:4]), int(sym[4:6])), strike=int(sym[7:]) / 1000,
                 bid=_f(o.get('bid')), ask=_f(o.get('ask')), bid_size=int(_f(o.get('bidsize'))), ask_size=int(_f(o.get('asksize'))))


def yahoo_bars(days=400):
    """Consolidated daily SPY bars with dividend-adjusted close (the research signal uses adjusted closes)."""
    now = int(time.time())
    url = (f'https://query2.finance.yahoo.com/v8/finance/chart/SPY?period1={now - days * 86400}&period2={now + 86400}'
           f'&interval=1d&events=div%2Csplit&includeAdjustedClose=true')
    j = _get(url, {'User-Agent': UA})
    r = j['chart']['result'][0]
    ts = r['timestamp']; q = r['indicators']['quote'][0]; adj = r['indicators']['adjclose'][0]['adjclose']
    out = []
    for i, t in enumerate(ts):
        if None in (q['open'][i], q['high'][i], q['low'][i], q['close'][i], adj[i]):
            continue
        d = dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=-5))).date()  # bar timestamps are 09:30 ET
        out.append(dict(date=d, open=q['open'][i], high=q['high'][i], low=q['low'][i], close=q['close'][i], adj=adj[i]))
    return out
