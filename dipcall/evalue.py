"""Anytime-valid monitoring (SPEC_NEXT T9): a betting e-process for H0 'mean excess <= 0'.
Excess per closed trade = return on cost minus SPY's return over the same entry-to-exit closes.
M_t = prod(1 + lambda_t * x_t), lambda_t = clip(mean / variance of earlier excesses, 0, 0.5) (predictable; 0 for the first two).
Under H0, P(M ever >= 20) <= 5%, however often it is checked. M is evidence, not a forecast; it is expected to stay low for years."""
import math


def excesses(trades, close_by_date):
    out = []
    for t in trades:
        a, z = close_by_date.get(t['entry']), close_by_date.get(t['exit'])
        if a and z and t.get('ret') is not None:
            out.append(float(t['ret']) - (z / a - 1))
    return out


def e_process(xs, lam_max=0.5):
    M, path, seen = 1.0, [], []
    for x in xs:
        lam = 0.0
        if len(seen) >= 2:
            m = sum(seen) / len(seen); v = sum((s - m) ** 2 for s in seen) / (len(seen) - 1)
            lam = min(lam_max, max(0.0, m / v)) if v > 0 else 0.0
        M *= 1 + lam * x
        path.append(M); seen.append(x)
    return path


def line(name, trades, close_by_date):
    xs = excesses(trades, close_by_date)
    if not xs:
        return f'{name}: no closed trades'
    p = e_process(xs)
    tag = ' (edge confirmed at 5%)' if max(p) >= 20 else ''
    return f'{name}: e = {p[-1]:.2f} (max {max(p):.2f}) after {len(xs)} trades, mean excess {100 * sum(xs) / len(xs):+.0f}%{tag}'
