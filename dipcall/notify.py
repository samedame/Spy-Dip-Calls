"""Discord webhook messages."""
import json, os, urllib.request, time, math
from .strategy import occ_to_text, HOLD_SESSIONS

GREEN, RED, AMBER, BLUE, GREY = 0x2ECC71, 0xE74C3C, 0xF1C40F, 0x3498DB, 0x95A5A6
FOOT = 'SPY dip-call 1074506 · alert only, research not advice · rules frozen'


def post(embeds, content=None):
    url = os.environ.get('DISCORD_WEBHOOK_URL', '')
    body = dict(username='SPY Dip-Call 1074506', embeds=embeds[:10])
    if content: body['content'] = content
    if os.environ.get('DRY_RUN') == '1' or not url:
        print(json.dumps(body, indent=1, default=str)); return
    for i in range(4):
        try:
            req = urllib.request.Request(url, data=json.dumps(body, default=str).encode(),
                                         headers={'Content-Type': 'application/json', 'User-Agent': 'dipcall-bot'})
            urllib.request.urlopen(req, timeout=20); return
        except urllib.error.HTTPError as e:
            if e.code == 429: time.sleep(2 + i * 2); continue
            raise
        except Exception:  # noqa: BLE001
            time.sleep(2 + i * 2)
    raise RuntimeError('Discord post failed')


def E(title, color, fields=(), desc=None):
    e = dict(title=title, color=color, footer=dict(text=FOOT))
    if desc: e['description'] = desc
    if fields: e['fields'] = [dict(name=n, value=str(v), inline=inl) for n, v, inl in fields]
    return e


def pct(x): return f'{100 * x:+.2f}%'


def buy_limit(bid, ask):
    """First opening limit: the mid, rounded up to the cent, never above the ask (a near miss on verified bars, not proven)."""
    return min(ask, math.ceil(round((bid + ask) / 2 * 100, 6)) / 100)


def buy_step(bid, ask):
    """Second opening limit: bid + 3/4 of the spread, rounded up to the cent, between the mid and the ask.
    Buying at 75% of the spread passed the 203-variable test on verified bars (EP_75); real 2026 fills landed near 0.71-0.73."""
    return max(buy_limit(bid, ask), min(ask, math.ceil(round((bid + 0.75 * (ask - bid)) * 100, 6)) / 100))


def buy_text(qty, bid, ask):
    m, st = buy_limit(bid, ask), buy_step(bid, ask)
    if m >= ask - 1e-9:
        return f"{qty} contract(s) · limit at the ask **${ask:.2f}** (the spread is one tick, so there is nothing to save)."
    steps = f"limit **${m:.2f}** (mid). If not filled in ~2 min, raise to **${st:.2f}** (75% of the spread, the fill the backtests support). "
    if st >= ask - 1e-9:
        steps = f"limit **${m:.2f}** (mid). If not filled in ~2 min, raise to the ask **${ask:.2f}**. "
        return f"{qty} contract(s) · {steps}Don't chase above the ask."
    return f"{qty} contract(s) · {steps}If still not filled by ~5 min, the ask **${ask:.2f}** (what the model assumes). Don't chase above the ask."


def sell_limit(bid, ask):
    """Suggested closing limit: bid + 1/4 of the spread, to the cent, never below the bid. A cheap try, not a proven gain
    (XP_25 failed the robustness checks on verified bars), so the alert falls back to the bid quickly."""
    return max(bid, round((bid + 0.25 * (ask - bid)) * 100) / 100)


def signal_text(s):
    return (f"3-day adj return {pct(s['r3'])} vs trigger {pct(s['threshold'])} ({'yes' if s['dip'] else 'no'}) · "
            f"close location {s['ibs']:.2f} vs < 0.25 ({'yes' if s['low_close'] else 'no'})")

FILL_NOTE = 'Log what you actually paid/received in journal/my_fills.csv (see README) so the fill model can be checked.'


def entry(pick, cal, late=None):
    exit_day = cal.nth_after(__import__('datetime').date.fromisoformat(pick['entry']), HOLD_SESSIONS)
    f = [('Contract', f"{occ_to_text(pick['symbol'])}\n`SPY{pick['symbol']}`", False),
         ('Buy', buy_text(pick['qty'], pick['bid'], pick['ask']), False),
         ('Cost (model)', f"${pick['total_cost']:.2f} of ${pick['budget']:.2f} budget (5% of ${pick['equity_before']:,.2f})", True),
         ('Delta / DTE', f"{pick['delta']:.3f} (rung {pick['target']}) · {pick['dte']} days", True),
         ('Spread', f"{100 * pick['spread']:.1f}%", True),
         ('Stop rule', f"Checked only at 10:00 ET each session: sell if bid ≤ **${pick['stop_bid']:.2f}**. Do not place a resting stop order.", False),
         ('Time exit', f"Sell at 10:00 ET on **{exit_day:%a %b %d}** (10th session) if not stopped", False),
         ('Why', signal_text(dict(r3=pick['r3'], threshold=pick['threshold'], ibs=pick['ibs'],
                                  dip=pick['r3'] <= pick['threshold'], low_close=pick['ibs'] < 0.25)), False),
         ('Fill journal', FILL_NOTE, False)]
    return E(f"🟢 BUY {pick['qty']}× {occ_to_text(pick['symbol'])}" + (f' ({late})' if late else ''), GREEN, f)


def exit_(tr, late=None):
    reason = 'STOP (-50%)' if tr['reason'] == 'stop' else 'TIME EXIT (10th session)'
    win = tr['pnl'] > 0
    bid = f"${tr['exit_bid']:.2f}" if tr.get('exit_bid') is not None else 'n/a'
    if tr.get('exit_bid') is not None and tr.get('exit_ask') is not None and tr['valid_exit'] and sell_limit(tr['exit_bid'], tr['exit_ask']) > tr['exit_bid']:
        sell = (f"{tr['qty']}× `SPY{tr['symbol']}` now · limit **${sell_limit(tr['exit_bid'], tr['exit_ask']):.2f}** (bid + ¼ spread). "
                f"If not filled in ~2 min, sell at the bid **{bid}**.")
    elif tr['valid_exit']:
        sell = f"{tr['qty']}× `SPY{tr['symbol']}` at the bid **{bid}** now (the spread is too narrow to improve on it)"
    else:
        sell = f"{tr['qty']}× `SPY{tr['symbol']}` now at the best price available"
    f = [('Sell', sell, False),
         ('Result (model)', f"${tr['pnl']:+,.2f} ({pct(tr['ret'])}) after {tr['sessions']} sessions", True),
         ('Realistic-fee view', f"${tr['v0_pnl']:+,.2f}" if tr.get('v0_pnl') is not None else 'n/a', True),
         ('Strategy equity', f"${tr['equity_after']:,.2f}", True),
         ('Fill journal', FILL_NOTE, False)]
    if not tr['valid_exit']:
        f.append(('⚠️ Quote', 'No valid bid/size at 10:00 ET. Sell at best available; the ledger books this as a full loss, as the backtest did.', False))
    return E(f"{'🟢' if win else '🔴'} SELL — {reason}: {occ_to_text(tr['symbol'])}" + (f' ({late})' if late else ''), GREEN if win else RED, f)


def hold(ev):
    p, m = ev['position'], ev['mark']
    if m['valid']:
        val = f"bid ${ev['quote'].bid:.2f} · value ${p['qty'] * m['value']:,.2f} vs cost ${p['total_cost']:,.2f} ({pct(m['pnl'] / p['total_cost'])})"
    else:
        val = 'no valid quote at 10:00 ET (no stop check today, per rules)'
    return E(f"⏳ HOLD {occ_to_text(p['symbol'])} — session {ev['k']} of {HOLD_SESSIONS}", BLUE,
             [('Mark', val, False), ('Stop trigger', f"bid ≤ ${p['stop_bid']:.2f}", True), ('Sessions left', ev['sessions_left'], True)])


def no_trade(ev):
    return E('⚪ Signal fired but no contract qualified — no trade', GREY,
             [('Signal', signal_text(ev['signal']), False), ('Ladder', '\n'.join(ev['log'])[:1000] or 'n/a', False),
              ('Budget', f"${0.05 * ev['equity']:.2f}", True)])


def skip(ev):
    return E('⚪ Signal ignored', GREY, [('Reason', ev['reason'], False), ('Signal', signal_text(ev['signal']), False)])


def preview(sig, nxt, state):
    if sig['signal']:
        if state['position']:
            return E('🟡 Dip signal at today\'s close — ignored (position open)', AMBER, [('Signal', signal_text(sig), False)])
        return E(f"🟡 SIGNAL at today's close — entry check {nxt:%a %b %d} 10:00 ET", AMBER,
                 [('Signal', signal_text(sig), False),
                  ('Plan', f"At 10:00 ET the bot picks a ~21-DTE SPY call on the delta ladder 0.30→0.05 that fits ${0.05 * state['equity']:.2f}. Wait for the BUY alert.", False)])
    return None
