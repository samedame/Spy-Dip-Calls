"""Frozen SPY dip-call strategy, config 1074506. Pure functions only (no I/O).

Rule (matches the research spec and the 2026 OPRA replay):
  Signal on session i close: adj 3-session return <= -0.75 * stdev(20 daily adj returns, ddof=1) * sqrt(3)
                             AND IBS = (close-low)/(high-low) < 0.25 (raw prices; 0.5 if high == low).
  Entry session i+1 at 10:00 ET, if flat and the session is after the last exit session.
  Contract: calls, 2..45 calendar DTE, 0 < bid <= ask, bid size > 0, ask size > 0, spread 2(a-b)/(a+b) <= 35%, delta in (0,1).
            Expiry: DTE in [17, 28] nearest 21 (tie: shorter). Delta = Black-Scholes on mid, r 4%, q 1.2%,
            T = (DTE + minutes to today's close / 1440) / 365.
            Targets 0.30, 0.20, 0.15, 0.10, 0.075, 0.05: nearest delta (tie: lower strike), reject if |diff| > 0.12.
            Skip a target if < 10 sessions to expiry, spread > 35%, ask <= 0.05, or qty < 1.
  Size: qty = min(ask size, floor(5% of equity / cost per contract)).
  Cost per contract (frozen model): 101 * ask + 3.30. Proceeds: 99 * bid.
  Hold: sessions k = 1..10 after entry, checked at 10:00 ET. Mark valid if 0 < bid <= ask and bid size >= qty.
        Stop if valid and 99*bid - cost <= -50% of cost. Time exit at k = 10 (invalid mark there = full loss per spec).
"""
import math
from dataclasses import dataclass, field

TARGETS = (0.30, 0.20, 0.15, 0.10, 0.075, 0.05)
RISK_FRACTION = 0.05
SPREAD_CAP = 0.35
DTE_MIN, DTE_MAX, EXP_LO, EXP_HI, EXP_TARGET = 2, 45, 17, 28, 21
MAX_DELTA_GAP = 0.12
MIN_SESSIONS_TO_EXPIRY = 10
MIN_ASK = 0.05
HOLD_SESSIONS = 10
STOP_FRACTION = 0.50
RATE, DIV_YIELD = 0.04, 0.012


class CostModel:
    """'frozen' = exactly the tested model. 'v0' = realistic Robinhood fill/fee model (reporting only)."""
    def __init__(self, kind='frozen'):
        self.kind = kind

    def buy(self, bid, ask):
        if self.kind == 'frozen':
            return 101.0 * ask + 3.30
        return 100.0 * (bid + 0.75 * (ask - bid)) + 0.08329

    def sell(self, bid, ask):
        if self.kind == 'frozen':
            return 99.0 * bid
        return 100.0 * (bid + 0.25 * (ask - bid))


FROZEN = CostModel('frozen')
V0 = CostModel('v0')


# ---------------------------------------------------------------- signal
def compute_signal(bars):
    """bars: list of dicts sorted by date with keys date, high, low, close, adj (dividend-adjusted close).
    Returns dict for the LAST bar: signal, r3, threshold, vol, ibs. Needs >= 24 bars."""
    if len(bars) < 24:
        raise ValueError('need at least 24 daily bars')
    adj = [b['adj'] for b in bars]
    rets = [adj[i] / adj[i - 1] - 1 for i in range(len(adj) - 20, len(adj))]
    m = sum(rets) / 20
    vol = math.sqrt(sum((r - m) ** 2 for r in rets) / 19)
    r3 = adj[-1] / adj[-4] - 1
    last = bars[-1]
    rng = last['high'] - last['low']
    ibs = (last['close'] - last['low']) / rng if rng > 0 else 0.5
    thr = -0.75 * vol * math.sqrt(3)
    return dict(date=last['date'], signal=bool(r3 <= thr and ibs < 0.25), r3=r3, threshold=thr, vol=vol, ibs=ibs,
                close=last['close'], high=last['high'], low=last['low'], dip=bool(r3 <= thr), low_close=bool(ibs < 0.25))


# ---------------------------------------------------------------- Black-Scholes delta from mid
def _ncdf(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def bs_delta(S, K, T, mid, r=RATE, q=DIV_YIELD):
    """Call delta from the mid price via implied-vol bisection. None if mid is outside no-arbitrage bounds."""
    if not (S > 0 and K > 0 and T > 0 and mid > 0):
        return None
    s = S * math.exp(-q * T); k = K * math.exp(-r * T)
    if not (max(0.0, s - k) < mid < s):
        return None
    lo, hi = 1e-4, 5.0
    for _ in range(60):
        v = (lo + hi) / 2; sd = v * math.sqrt(T)
        d1 = math.log(s / k) / sd + sd / 2
        if s * _ncdf(d1) - k * _ncdf(d1 - sd) < mid:
            lo = v
        else:
            hi = v
    sd = hi * math.sqrt(T); d1 = math.log(s / k) / sd + sd / 2
    return math.exp(-q * T) * _ncdf(d1)


# ---------------------------------------------------------------- contract selection
@dataclass
class Quote:
    symbol: str          # OCC root-less, e.g. 261211C00777000 (or full SPY261211C00777000)
    expiry: object       # datetime.date
    strike: float
    bid: float
    ask: float
    bid_size: int
    ask_size: int
    delta: float = None


def spread(q):
    return 2 * (q.ask - q.bid) / (q.ask + q.bid)


def add_deltas(quotes, today, spot, minutes_to_close):
    for q in quotes:
        dte = (q.expiry - today).days
        if q.bid > 0 and q.ask >= q.bid and dte >= 1:
            q.delta = bs_delta(spot, q.strike, (dte + minutes_to_close / 1440) / 365, (q.bid + q.ask) / 2)
        else:
            q.delta = None
    return quotes


def eligible(q, today):
    dte = (q.expiry - today).days
    return (DTE_MIN <= dte <= DTE_MAX and q.bid > 0 and q.bid <= q.ask and q.bid_size > 0 and q.ask_size > 0
            and spread(q) <= SPREAD_CAP + 1e-12 and q.delta is not None and 0 < q.delta < 1)


def choose_expiry(quotes, today):
    dtes = sorted({(q.expiry - today).days for q in quotes if eligible(q, today)})
    window = [d for d in dtes if EXP_LO <= d <= EXP_HI]
    if not window:
        return None
    return min(window, key=lambda n: (abs(n - EXP_TARGET), n))


def select_contract(quotes, today, equity, sessions_to_expiry, cost=FROZEN):
    """quotes: Quote list with deltas. sessions_to_expiry(expiry_date) -> int trading sessions after today through expiry.
    Returns (pick dict or None, log list)."""
    log = []
    dte = choose_expiry(quotes, today)
    if dte is None:
        return None, ['no eligible expiry 17-28 DTE']
    chain = [q for q in quotes if eligible(q, today) and (q.expiry - today).days == dte]
    budget = RISK_FRACTION * equity
    for tgt in TARGETS:
        c = min(chain, key=lambda q: (abs(q.delta - tgt), q.strike))
        gap = abs(c.delta - tgt)
        if gap > MAX_DELTA_GAP:
            log.append(f'{tgt:.3f}: nearest delta {c.delta:.3f} too far'); continue
        ste = sessions_to_expiry(c.expiry)
        if ste < MIN_SESSIONS_TO_EXPIRY:
            log.append(f'{tgt:.3f}: {c.symbol} only {ste} sessions to expiry'); continue
        if spread(c) > SPREAD_CAP + 1e-12:
            log.append(f'{tgt:.3f}: spread too wide'); continue
        if c.ask <= MIN_ASK:
            log.append(f'{tgt:.3f}: ask <= 0.05'); continue
        cpc = cost.buy(c.bid, c.ask)
        qty = int(min(c.ask_size, math.floor(budget / cpc)))
        if qty < 1:
            log.append(f'{tgt:.3f}: {c.symbol} ask {c.ask:.2f} costs ${cpc:.2f} > budget ${budget:.2f}'); continue
        return dict(symbol=c.symbol, expiry=c.expiry.isoformat(), strike=c.strike, bid=c.bid, ask=c.ask,
                    bid_size=c.bid_size, ask_size=c.ask_size, delta=c.delta, target=tgt, dte=dte, qty=qty,
                    cost_per_contract=cpc, total_cost=qty * cpc, budget=budget, spread=spread(c),
                    stop_bid=math.floor(STOP_FRACTION * cpc / 99.0 * 100 + 1e-9) / 100 if cost.kind == 'frozen' else None,  # highest bid (cents) that triggers the stop
                    sessions_to_expiry=ste), log
    return None, log


# ---------------------------------------------------------------- holding
def mark_position(pos, quote, k, cost=FROZEN):
    """pos: dict with qty, cost_per_contract. quote: Quote or None. k: sessions since entry (1..10).
    Returns dict(action in {'hold','stop','time'}, valid, value, pnl)."""
    valid = quote is not None and 0 < quote.bid <= quote.ask and quote.bid_size >= pos['qty']
    value = cost.sell(quote.bid, quote.ask) if valid else None
    cpc = pos['cost_per_contract']
    if k >= HOLD_SESSIONS:
        pnl = pos['qty'] * (value - cpc) if valid else -pos['qty'] * cpc
        return dict(action='time', valid=valid, value=value, pnl=pnl)
    if valid and value - cpc <= -STOP_FRACTION * cpc:
        return dict(action='stop', valid=True, value=value, pnl=pos['qty'] * (value - cpc))
    return dict(action='hold', valid=valid, value=value, pnl=pos['qty'] * (value - cpc) if valid else None)


def occ_to_text(sym):
    """'SPY261211C00777000' or '261211C00777000' -> 'SPY Dec 11 2026 $777 Call'"""
    import datetime as dt
    s = sym[-15:]
    d = dt.date(2000 + int(s[:2]), int(s[2:4]), int(s[4:6]))
    k = int(s[7:]) / 1000
    kt = f'{k:g}'
    return f"SPY {d:%b} {d.day} {d.year} ${kt} {'Call' if s[6] == 'C' else 'Put'}"
