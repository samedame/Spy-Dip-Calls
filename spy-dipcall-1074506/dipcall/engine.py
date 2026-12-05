"""Daily state machine shared by the live bot and the parity replay. No I/O."""
from .strategy import select_contract, mark_position, FROZEN, V0, HOLD_SESSIONS


def new_state(start_equity=1500.0):
    return dict(equity=float(start_equity), position=None, last_exit=None, trades=[], version='1074506')


def morning_step(state, today, signal, chain_fn, held_quote_fn, sessions_to_expiry, sessions_since):
    """Run the 10:00 ET decision for `today`.
    signal: compute_signal() result for the previous session (or None if unavailable).
    chain_fn(): list of Quote with deltas (called only when an entry is possible).
    held_quote_fn(symbol): Quote or None for the held contract.
    sessions_to_expiry(expiry_date) / sessions_since(entry_date): trading-session counts.
    Returns list of events (dicts). Mutates state."""
    ev = []
    t = today.isoformat()
    pos = state['position']
    if pos is not None:
        k = sessions_since(pos['entry'])
        q = held_quote_fn(pos['symbol'])
        m = mark_position(pos, q, k, FROZEN)
        mv = mark_position(pos | dict(cost_per_contract=pos['v0_cost_per_contract']), q, k, V0) if q is not None else None
        if m['action'] in ('stop', 'time'):
            state['equity'] += m['pnl']
            tr = dict(pos, exit=t, exit_bid=q.bid if q is not None else None, exit_ask=q.ask if q is not None else None,
                      reason=m['action'], valid_exit=m['valid'], pnl=round(m['pnl'], 2),
                      ret=m['pnl'] / (pos['qty'] * pos['cost_per_contract']), sessions=k,
                      v0_pnl=round(mv['pnl'], 2) if mv and mv['pnl'] is not None else None, equity_after=round(state['equity'], 2))
            state['trades'].append(tr); state['position'] = None; state['last_exit'] = t
            ev.append(dict(kind='exit', trade=tr, quote=q))
        else:
            pos['last_bid'] = q.bid if q is not None else None
            pos['last_value'] = m['value']; pos['k'] = k
            ev.append(dict(kind='hold', position=pos, mark=m, quote=q, k=k, sessions_left=HOLD_SESSIONS - k))
    if signal is not None and signal['signal']:
        if state['position'] is not None:
            ev.append(dict(kind='skip', reason='position already open (one at a time)', signal=signal))
        elif state['last_exit'] == t:
            ev.append(dict(kind='skip', reason='exited this session; next entry allowed tomorrow', signal=signal))
        else:
            quotes = chain_fn()
            pick, log = select_contract(quotes, today, state['equity'], sessions_to_expiry, FROZEN)
            if pick is None:
                ev.append(dict(kind='no_trade', signal=signal, log=log, equity=state['equity']))
            else:
                pick['v0_cost_per_contract'] = V0.buy(pick['bid'], pick['ask'])
                pick.update(entry=t, equity_before=round(state['equity'], 2), signal_date=signal['date'],
                            r3=signal['r3'], threshold=signal['threshold'], ibs=signal['ibs'])
                state['position'] = pick
                ev.append(dict(kind='entry', pick=pick, log=log, signal=signal))
    return ev
