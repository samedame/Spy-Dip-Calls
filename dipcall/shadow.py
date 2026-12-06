"""Shadow books: the near-miss variants from the 2026-12-05 all-variables test, run on live data but NEVER traded or alerted.

Each variant is a full copy of the frozen state machine (own equity, one position at a time, re-entry from the next session)
with exactly one change, defined as in the backtest (allvars/engine_all.py):
  TR_above100  signal-day dividend-adjusted close above its 100-session average (pass if < 100 sessions of history)
  TR_ddlt5     signal-day adjusted close within 5% of its 252-session high (needs >= 60 sessions, else pass)
  VR_ivlt20    signal-day 21-day ATM implied vol < 20%: mean IV of the 4 calls nearest delta 0.50 in the expiry nearest
               21 DTE, from that day's 10:00 ET quotes (pass if not recorded)
  SD_otm0.05   a ladder rung is skipped if its strike is more than 5% above spot (then try the next rung)
  SP_pct0.10   quoted spread cap 10% instead of 35% (applied before the expiry is chosen)
  ST_0.8       stop at -80% instead of -50%
  EX_monthly   only standard monthly expiries (third Friday; Thursday if that Friday is a holiday)
  HD_12        time exit on the 12th session instead of the 10th; contracts need >= 12 sessions to expiry (added 2026-12-05)
BASE is the unchanged rule: a control that must match the live ledger exactly.
Review rule: see SHADOW.md (pre-registered before any shadow result existed).
"""
import math, datetime as dt
from .strategy import (TARGETS, RISK_FRACTION, SPREAD_CAP, EXP_LO, EXP_HI, EXP_TARGET, MAX_DELTA_GAP, MIN_SESSIONS_TO_EXPIRY,
                       MIN_ASK, HOLD_SESSIONS, STOP_FRACTION, RATE, DIV_YIELD, FROZEN, eligible, spread, _ncdf)

VARIANTS = {
    'BASE': {},
    'TR_above100': dict(ctx='above100'),
    'TR_ddlt5': dict(ctx='ddlt5'),
    'VR_ivlt20': dict(ctx='ivlt20'),
    'SD_otm0.05': dict(max_otm=0.05),
    'SP_pct0.10': dict(cap=0.10),
    'ST_0.8': dict(stop=0.80),
    'EX_monthly': dict(monthly=True),
    'HD_12': dict(hold=12),          # added 2026-12-05 (SHADOW.md addendum 2), own start date and review
}


def new_books(start_equity):
    return {k: dict(equity=float(start_equity), position=None, last_exit=None, trades=[]) for k in VARIANTS}


# ---------------------------------------------------------------- context
def context(bars, iv21_by_date):
    """bars: daily bars through the signal day (last bar = signal day). Returns dict used by ctx_ok."""
    adj = [b['adj'] for b in bars]
    s = bars[-1]['date']; s = s.isoformat() if hasattr(s, 'isoformat') else s
    sma100 = sum(adj[-100:]) / 100 if len(adj) >= 100 else None
    w = adj[-252:]
    hi252 = max(w) if len(w) >= 60 else None
    return dict(date=s, adj=adj[-1], sma100=sma100, hi252=hi252, iv21=iv21_by_date.get(s))


def ctx_ok(name, c):
    if name is None: return True
    if name == 'above100': return True if c['sma100'] is None else c['adj'] > c['sma100']
    if name == 'ddlt5': return True if c['hi252'] is None else c['adj'] / c['hi252'] - 1 >= -0.05
    if name == 'ivlt20': return True if c['iv21'] is None else c['iv21'] < 0.20
    raise ValueError(name)


# ---------------------------------------------------------------- 21-day ATM implied vol
def bs_iv_delta(S, K, T, mid, r=RATE, q=DIV_YIELD):
    """(implied vol, call delta) from the mid, same bisection as strategy.bs_delta. None if outside bounds."""
    if not (S > 0 and K > 0 and T > 0 and mid > 0):
        return None
    s = S * math.exp(-q * T); k = K * math.exp(-r * T)
    if not (max(0.0, s - k) < mid < s):
        return None
    lo, hi = 1e-4, 5.0
    for _ in range(60):
        v = (lo + hi) / 2; sd = v * math.sqrt(T)
        d1 = math.log(s / k) / sd + sd / 2
        if s * _ncdf(d1) - k * _ncdf(d1 - sd) < mid: lo = v
        else: hi = v
    sd = hi * math.sqrt(T); d1 = math.log(s / k) / sd + sd / 2
    return hi, math.exp(-q * T) * _ncdf(d1)


def iv21(quotes, today, spot, minutes_to_close):
    """quotes: calls of the single expiry nearest 21 DTE. Mean IV of the 4 nearest delta 0.50."""
    rows = []
    for q in quotes:
        dte = (q.expiry - today).days
        if q.bid > 0 and q.ask >= q.bid and dte >= 1:
            r = bs_iv_delta(spot, q.strike, (dte + minutes_to_close / 1440) / 365, (q.bid + q.ask) / 2)
            if r: rows.append(r)
    if not rows: return None
    rows.sort(key=lambda x: abs(x[1] - 0.5))
    top = rows[:4]
    return sum(x[0] for x in top) / len(top)


def nearest_21(expirations, today):
    dd = sorted({(e - today).days for e in expirations if (e - today).days >= 0})
    if not dd: return None
    n = min(dd, key=lambda d: abs(d - 21))   # first (shorter) on ties, as numpy argmin on a sorted array
    return today + dt.timedelta(days=n)


# ---------------------------------------------------------------- selection (frozen select_contract + one change)
def third_friday(y, m):
    d = dt.date(y, m, 15)
    return d + dt.timedelta(days=(4 - d.weekday()) % 7)


def is_monthly(e, is_session):
    tf = third_friday(e.year, e.month)
    return e == tf or (e == tf - dt.timedelta(1) and not is_session(tf))


def select_variant(quotes, today, equity, sessions_to_expiry, spot, cfg, is_session=lambda d: True):
    cap = cfg.get('cap', SPREAD_CAP)
    chain0 = [q for q in quotes if eligible(q, today) and spread(q) <= cap + 1e-12
              and (not cfg.get('monthly') or is_monthly(q.expiry, is_session))]
    window = sorted({(q.expiry - today).days for q in chain0 if EXP_LO <= (q.expiry - today).days <= EXP_HI})
    if not window:
        return None, ['no eligible expiry 17-28 DTE']
    dte = min(window, key=lambda n: (abs(n - EXP_TARGET), n))
    chain = [q for q in chain0 if (q.expiry - today).days == dte]
    budget = RISK_FRACTION * equity; log = []
    for tgt in TARGETS:
        c = min(chain, key=lambda q: (abs(q.delta - tgt), q.strike))
        if abs(c.delta - tgt) > MAX_DELTA_GAP: log.append(f'{tgt}: too far'); continue
        ste = sessions_to_expiry(c.expiry)
        if ste < max(MIN_SESSIONS_TO_EXPIRY, cfg.get('hold', HOLD_SESSIONS)): log.append(f'{tgt}: {ste} sessions'); continue
        if c.ask <= MIN_ASK: log.append(f'{tgt}: ask <= 0.05'); continue
        if cfg.get('max_otm') is not None and c.strike / spot - 1 > cfg['max_otm']: log.append(f'{tgt}: > {cfg["max_otm"]:.0%} OTM'); continue
        cpc = FROZEN.buy(c.bid, c.ask)
        qty = int(min(c.ask_size, math.floor(budget / cpc)))
        if qty < 1: log.append(f'{tgt}: unaffordable'); continue
        return dict(symbol=c.symbol, expiry=c.expiry.isoformat(), strike=c.strike, bid=c.bid, ask=c.ask, delta=c.delta,
                    target=tgt, dte=dte, qty=qty, cost_per_contract=cpc, total_cost=qty * cpc), log
    return None, log


# ---------------------------------------------------------------- one session for one book
def step(book, cfg, today, signal, ctx, chain_fn, held_quote_fn, sessions_to_expiry, sessions_since, spot_fn, is_session):
    t = today.isoformat(); out = []
    pos = book['position']
    if pos is not None:
        k = sessions_since(pos['entry']); q = held_quote_fn(pos['symbol'])
        valid = q is not None and 0 < q.bid <= q.ask and q.bid_size >= pos['qty']
        cpc = pos['cost_per_contract']; value = FROZEN.sell(q.bid, q.ask) if valid else None
        reason = None
        if k >= cfg.get('hold', HOLD_SESSIONS): reason = 'time'
        elif valid and value - cpc <= -cfg.get('stop', STOP_FRACTION) * cpc: reason = 'stop'
        if reason:
            pnl = pos['qty'] * (value - cpc) if valid else -pos['qty'] * cpc
            book['equity'] += pnl
            book['trades'].append(dict(entry=pos['entry'], exit=t, symbol=pos['symbol'], qty=pos['qty'], ask=pos['ask'],
                                       exit_bid=q.bid if q is not None else None, reason=reason, valid_exit=valid,
                                       pnl=round(pnl, 2), ret=pnl / (pos['qty'] * cpc), sessions=k, equity_after=round(book['equity'], 2)))
            book['position'] = None; book['last_exit'] = t; out.append(('exit', reason))
    if signal is not None and signal['signal']:
        if not ctx_ok(cfg.get('ctx'), ctx): out.append(('filtered', cfg.get('ctx')))
        elif book['position'] is not None: out.append(('skip', 'open'))
        elif book['last_exit'] == t: out.append(('skip', 'exited today'))
        else:
            pick, log = select_variant(chain_fn(), today, book['equity'], sessions_to_expiry, spot_fn(), cfg, is_session)
            if pick is None: out.append(('no_trade', '; '.join(log)[:200]))
            else:
                pick.update(entry=t, signal_date=signal['date'].isoformat() if hasattr(signal['date'], 'isoformat') else signal['date'])
                book['position'] = pick; out.append(('entry', pick['symbol']))
    return out


def summary_lines(books, started=None):
    lines = []
    for k, b in books.items():
        n = len(b['trades']); w = sum(1 for x in b['trades'] if x['pnl'] > 0)
        o = ' · open' if b['position'] else ''
        since = f" · since {b['started']}" if b.get('started') and b.get('started') != started else ''
        lines.append(f"{k}: ${b['equity']:,.0f} · {n} trades ({w} won){o}{since}")
    return lines
