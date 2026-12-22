"""Runner. Modes: morning (10:00 ET decision), evening (post-close signal preview), status, ping."""
import os, sys, time, json, datetime as dt, traceback
from zoneinfo import ZoneInfo
from . import store, notify
from .feeds import market, yahoo_bars
from .market_calendar import Calendar
from .strategy import compute_signal, add_deltas, EXP_LO, EXP_HI, occ_to_text
from .engine import morning_step
from . import shadow

ET = ZoneInfo('America/New_York')
FORCE = os.environ.get('FORCE') == '1'


def now_et():
    if os.environ.get('FAKE_NOW'):
        return dt.datetime.fromisoformat(os.environ['FAKE_NOW']).replace(tzinfo=ET)
    return dt.datetime.now(ET)


def bars_through(day, tr=None):
    """Daily bars with adjusted close through `day` (inclusive), from Yahoo; Alpaca SIP (or Tradier) history as fallback."""
    note = None
    try:
        b = [x for x in yahoo_bars() if x['date'] <= day]
        src = 'yahoo'
    except Exception as e:  # noqa: BLE001
        b, src = [], None; note = f'Yahoo failed: {e}'
    if (not b or b[-1]['date'] != day) and tr is not None:
        h = [x for x in tr.history(day - dt.timedelta(days=90), day) if x['date'] <= day]
        if h and h[-1]['date'] == day:
            b, src = h, f"{tr.sources.get('history', 'fallback')} (unadjusted closes; dividend within 20 sessions can shift the trigger slightly)"
    return b, src, note


def cross_check(sig, day, tr):
    """Recompute close-location with the second source's OHLC (Alpaca SIP or Tradier) for the same day; flag a flip."""
    try:
        h = [x for x in tr.history(day - dt.timedelta(days=7), day) if x['date'] == day]
        if not h: return None
        x = h[0]; rng = x['high'] - x['low']
        ibs2 = (x['close'] - x['low']) / rng if rng > 0 else 0.5
        if (ibs2 < 0.25) != (sig['ibs'] < 0.25):
            return f'⚠️ Borderline: {tr.sources.get("history", "second-source")} OHLC gives close location {ibs2:.3f} vs Yahoo {sig["ibs"]:.3f}; the bot follows Yahoo (consolidated).'
    except Exception:  # noqa: BLE001
        return None
    return None


def morning():
    st = store.load(); now = now_et(); today = now.date()
    tr = market(); cal = Calendar.load(tr, today)
    if not cal.is_session(today):
        print(f'{today} is not a trading session'); return
    if st['runs'].get('morning') == today.isoformat() and not FORCE:
        print('morning already done today'); return
    open_ = now.replace(hour=10, minute=0, second=0, microsecond=0)
    if now < open_ - dt.timedelta(minutes=10) and not FORCE:
        print('too early for the 10:00 ET run (backup cron); exiting'); return
    if now < open_:
        time.sleep((open_ - now).total_seconds() + 1)
        now = now_et()
    late = f'late: {now:%H:%M} ET' if now > open_ + dt.timedelta(minutes=5) else None
    prev = cal.prev(today)
    bars, src, note = bars_through(prev, tr)
    sig = None; warn = []
    if note: warn.append(note)
    if len(bars) >= 24 and bars[-1]['date'] == prev:
        sig = compute_signal(bars[-30:]); sig['source'] = src
        if src != 'yahoo': warn.append(f'Signal from fallback source: {src}')
        if sig['signal']:
            cc = cross_check(sig, prev, tr)
            if cc: warn.append(cc)
    else:
        warn.append(f'⚠️ No final daily bar for {prev}; entry check skipped today (no signal computed).')
    spot_cache = {}
    def spot():
        if 'S' not in spot_cache: spot_cache['S'] = tr.spot()[0]
        return spot_cache['S']
    chain_cache, quote_cache = {}, {}
    def chain_fn():   # fetched once per run and shared with the shadow books
        if 'q' not in chain_cache:
            exps = [e for e in tr.expirations() if EXP_LO <= (e - today).days <= EXP_HI]
            qs = []
            for e in exps: qs += tr.chain(e)
            chain_cache['q'] = add_deltas(qs, today, spot(), cal.minutes_to_close(today))
        return chain_cache['q']
    def held(sym):
        if sym not in quote_cache: quote_cache[sym] = tr.option_quote(sym)
        return quote_cache[sym]
    ev = morning_step(st, today, sig, chain_fn, held,
                      lambda e: cal.count_after_through(today, e),
                      lambda e: cal.count_after_through(dt.date.fromisoformat(e), today))
    embeds = []
    for e in ev:
        if e['kind'] == 'exit':
            store.append_trade(e['trade']); embeds.append(notify.exit_(e['trade'], late))
            t_ = e['trade']; q_ = e['quote']
            if q_ is not None and t_['valid_exit']:
                store.append_fill(dict(date=today.isoformat(), time_et=f'{now:%H:%M}', side='sell', reason=t_['reason'], symbol=t_['symbol'],
                                       qty=t_['qty'], bid=q_.bid, ask=q_.ask, mid=round((q_.bid + q_.ask) / 2, 4),
                                       suggested_limit=notify.sell_limit(q_.bid, q_.ask), step_limit=q_.bid, fallback_price=q_.bid, model_price=q_.bid))
        elif e['kind'] == 'hold': embeds.append(notify.hold(e))
        elif e['kind'] == 'entry':
            p_ = e['pick']; p_['spot'] = spot(); embeds.append(notify.entry(p_, cal, late))
            store.append_fill(dict(date=today.isoformat(), time_et=f'{now:%H:%M}', side='buy', reason='entry', symbol=p_['symbol'],
                                   qty=p_['qty'], bid=p_['bid'], ask=p_['ask'], mid=round((p_['bid'] + p_['ask']) / 2, 4),
                                   suggested_limit=notify.buy_limit(p_['bid'], p_['ask']), step_limit=notify.buy_step(p_['bid'], p_['ask']),
                                   fallback_price=p_['ask'], model_price=p_['ask']))
        elif e['kind'] == 'no_trade': embeds.append(notify.no_trade(e))
        elif e['kind'] == 'skip': embeds.append(notify.skip(e))
    if warn and (embeds or sig is None):
        embeds.append(notify.E('Data notes', notify.AMBER, desc='\n'.join(warn)[:1500]))
    if embeds:
        notify.post(embeds)
    st['runs']['morning'] = today.isoformat(); st['runs']['morning_at'] = now.isoformat(timespec='seconds')
    st['last_signal'] = sig and {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in sig.items()}
    store.save(st)
    print(f'morning done: {[e["kind"] for e in ev]} equity {st["equity"]:.2f}')
    try:   # never affects the real alert or ledger above
        run_shadow(st, today, bars if sig is not None else None, sig, tr, cal, spot, chain_fn, held)
    except Exception:  # noqa: BLE001
        traceback.print_exc(); print('shadow books failed (real alert unaffected)')


def run_shadow(st, today, bars, sig, tr, cal, spot, chain_fn, held):
    """Advance the shadow books (see dipcall/shadow.py and SHADOW.md). Nothing here is posted or traded."""
    sh = store.load_shadow(st.get('start_equity', 1500))
    t = today.isoformat()
    if sh.get('last_run') == t and not FORCE:
        return
    sh['started'] = sh.get('started') or t
    try:   # today's 21-day ATM IV, used if today turns out to be a signal day (VR_ivlt20)
        e21 = shadow.nearest_21(tr.expirations(), today)
        v = shadow.iv21(tr.chain(e21), today, spot(), cal.minutes_to_close(today)) if e21 else None
        if v is not None: sh['iv21'][t] = round(v, 5)
    except Exception as ex:  # noqa: BLE001
        print(f'iv21 not recorded: {ex}')
    sh['iv21'] = dict(sorted(sh['iv21'].items())[-30:])
    ctx = shadow.context(bars, sh['iv21']) if sig is not None and bars else None
    rows = []
    for name, cfg in shadow.VARIANTS.items():
        book = sh['books'][name]
        if book.get('started') is None: book['started'] = t
        for kind, det in shadow.step(book, cfg, today, sig, ctx, chain_fn, held,
                                     lambda e: cal.count_after_through(today, e),
                                     lambda e: cal.count_after_through(dt.date.fromisoformat(e), today), spot, cal.is_session):
            rows.append(dict(date=t, variant=name, event=kind, detail=det, equity=round(book['equity'], 2)))
    b = sh['books']['BASE']
    same = (len(b['trades']) == len(st['trades']) and all(x['entry'] == y['entry'] and x['symbol'] == y['symbol'] and abs(x['pnl'] - y['pnl']) < 0.01
                                                         for x, y in zip(b['trades'], st['trades']))
            and (b['position'] or {}).get('symbol') == (st['position'] or {}).get('symbol'))
    if not same: sh.setdefault('control_mismatch', t)
    sh['last_run'] = t
    store.save_shadow(sh); store.append_shadow_log(rows)
    print(f"shadow: {len(rows)} events; control {'ok' if same else 'MISMATCH'}")


def evening():
    st = store.load(); now = now_et(); today = now.date()
    tr = market(); cal = Calendar.load(tr, today)
    if not cal.is_session(today):
        print('not a session'); return
    if st['runs'].get('evening') == today.isoformat() and not FORCE:
        print('evening already done'); return
    h, m = map(int, cal.close_time(today).split(':'))
    if now < now.replace(hour=h, minute=m) + dt.timedelta(minutes=10) and not FORCE:
        print('too early (before close + 10 min)'); return
    bars = []
    for _ in range(6):
        bars, src, note = bars_through(today, tr)
        if bars and bars[-1]['date'] == today: break
        time.sleep(60)
    embeds = []
    if not bars or bars[-1]['date'] != today:
        embeds.append(notify.E('⚠️ Evening check: no final bar for today yet', notify.AMBER,
                               desc='The 10:00 ET run recomputes the signal from final data, so no action is needed.'))
    else:
        sig = compute_signal(bars[-30:])
        e = notify.preview(sig, cal.next(today), st)
        if e:
            cc = cross_check(sig, today, tr) if sig['signal'] else None
            if cc: e.setdefault('fields', []).append(dict(name='Check', value=cc, inline=False))
            embeds.append(e)
    if today.weekday() == 4 or cal.next(today).weekday() < today.weekday():
        embeds.append(summary_embed(st, bars))
    if embeds: notify.post(embeds)
    st['runs']['evening'] = today.isoformat(); store.save(st)
    print('evening done')


def summary_embed(st, bars=None):
    t = st['trades']; wins = sum(1 for x in t if x['pnl'] > 0)
    pos = st['position']
    f = [('Strategy equity (model)', f"${st['equity']:,.2f} (start ${st.get('start_equity', 1500):,.2f})", True),
         ('Closed trades', f'{len(t)} ({wins} winners)', True),
         ('Realistic-fee P&L', f"${sum(x.get('v0_pnl') or 0 for x in t):+,.2f}", True),
         ('Open position', f"{pos['qty']}× {occ_to_text(pos['symbol'])} since {pos['entry']}" if pos else 'none', False)]
    if os.path.exists(store.SHADOW):
        sh = json.load(open(store.SHADOW))
        flag = ' ⚠️ control mismatch' if sh.get('control_mismatch') else ''
        f.append((f"Shadow books (not traded, since {sh.get('started')}){flag}", '\n'.join(shadow.summary_lines(sh['books'], sh.get('started')))[:1000], False))
    if bars:
        try:
            from . import evalue
            cb = {(x['date'].isoformat() if hasattr(x['date'], 'isoformat') else x['date']): x['adj'] for x in bars}
            ls = [evalue.line('Live ledger', st['trades'], cb)]
            if os.path.exists(store.SHADOW):
                for k, bk in json.load(open(store.SHADOW))['books'].items():
                    ls.append(evalue.line(k, bk['trades'], cb))
            f.append(('Evidence (e-values; 20 = edge shown at 5%)', '\n'.join(ls)[:1000], False))
        except Exception as ex:  # noqa: BLE001
            print(f'e-values skipped: {ex}')
    if os.path.exists(store.FILLS):
        n = sum(1 for _ in open(store.FILLS)) - 1
        f.append(('Fill journal', f'{n} suggested fills logged; compare with journal/my_fills.csv via tools/fill_report.py', False))
    if t:
        f.append(('Last trades', '\n'.join(f"{x['entry']}→{x['exit']} {x['reason']} ${x['pnl']:+.2f}" for x in t[-5:]), False))
    return notify.E('📊 Weekly summary', notify.BLUE, f)


def status():
    notify.post([summary_embed(store.load())])


def ping():
    tr = market(); today = now_et().date()
    S, q = tr.spot(); exps = tr.expirations(); cal = Calendar.load(tr, today)
    day = today if (cal.is_session(today) and now_et().hour >= 17) else cal.prev(today)
    bars, src, note = bars_through(day, tr)
    sig = compute_signal(bars[-30:]) if len(bars) >= 24 else None
    notify.post([notify.E('✅ Ping: SPY dip-call 1074506 is wired up', notify.GREEN, [
        ('Market data', f"{tr.name}: SPY last ${S:.2f} ({tr.sources.get('spot')}); {len(exps)} expirations ({tr.sources.get('expirations')}); "
                        f"calendar source {cal.source}", False),
        ('Daily bars', f"{src}, last {bars[-1]['date'] if bars else 'none'}", False),
        ('Latest signal reading', notify.signal_text(sig) + f" → {'SIGNAL' if sig and sig['signal'] else 'no signal'}" if sig else 'n/a', False)])])


def main(argv):
    mode = argv[1] if len(argv) > 1 else 'status'
    try:
        dict(morning=morning, evening=evening, status=status, ping=ping)[mode]()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        try:
            notify.post([notify.E(f'❌ dip-call bot error ({mode})', notify.RED, desc=f'{type(e).__name__}: {e}'[:1500])])
        finally:
            sys.exit(1)
