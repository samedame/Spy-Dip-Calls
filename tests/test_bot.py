import unittest, math, datetime as dt, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from dipcall.strategy import (compute_signal, bs_delta, Quote, select_contract, mark_position, add_deltas, occ_to_text,
                              FROZEN, V0)
from dipcall.market_calendar import holidays, early_closes, builtin_sessions, Calendar
from dipcall.feeds import to_quote, Tradier
from dipcall.engine import new_state, morning_step

D = dt.date


def bars_from(closes, last_hlc=None):
    out = []
    for i, c in enumerate(closes):
        out.append(dict(date=D(2026, 1, 1) + dt.timedelta(i), high=c * 1.005, low=c * 0.995, close=c, adj=c))
    if last_hlc:
        out[-1].update(high=last_hlc[0], low=last_hlc[1], close=last_hlc[2], adj=last_hlc[2])
    return out


class Signal(unittest.TestCase):
    def test_hand_computed(self):
        closes = [100 + (0.3 if i % 2 else -0.3) for i in range(27)] + [99.0, 98.0, 97.0]
        b = bars_from(closes, last_hlc=(98.5, 96.8, 97.0))
        s = compute_signal(b)
        rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 20, len(closes))]
        m = sum(rets) / 20; vol = math.sqrt(sum((r - m) ** 2 for r in rets) / 19)
        self.assertAlmostEqual(s['vol'], vol, places=12)
        self.assertAlmostEqual(s['r3'], 97.0 / closes[-4] - 1, places=12)
        self.assertAlmostEqual(s['ibs'], (97.0 - 96.8) / (98.5 - 96.8), places=12)
        self.assertTrue(s['signal'])

    def test_high_close_blocks(self):
        closes = [100] * 27 + [99.0, 98.0, 97.0]
        b = bars_from(closes, last_hlc=(97.1, 95.0, 97.0))
        self.assertFalse(compute_signal(b)['signal'])

    def test_flat_bar_ibs_half(self):
        closes = [100] * 30
        b = bars_from(closes, last_hlc=(100, 100, 100))
        self.assertEqual(compute_signal(b)['ibs'], 0.5)

    def test_needs_24(self):
        with self.assertRaises(ValueError):
            compute_signal(bars_from([100] * 10))


class Delta(unittest.TestCase):
    def test_atm_delta_and_bounds(self):
        d = bs_delta(700, 700, 21 / 365, 12.0)
        self.assertTrue(0.45 < d < 0.6)
        self.assertIsNone(bs_delta(700, 600, 21 / 365, 50.0))   # below intrinsic
        self.assertIsNone(bs_delta(700, 750, 21 / 365, 0.0))

    def test_monotone_in_strike(self):
        ds = [bs_delta(700, k, 21 / 365, m) for k, m in ((710, 7.0), (730, 2.0), (750, 0.5))]
        self.assertTrue(ds[0] > ds[1] > ds[2])


def q(strike, bid, ask, exp=D(2026, 3, 13), bs=10, as_=10, delta=None):
    s = f"{exp:%y%m%d}C{int(strike * 1000):08d}"
    return Quote(symbol=s, expiry=exp, strike=strike, bid=bid, ask=ask, bid_size=bs, ask_size=as_, delta=delta)


class Select(unittest.TestCase):
    today = D(2026, 2, 20)  # 21 DTE to 2026-03-13

    def test_ladder_walks_to_affordable(self):
        chain = [q(700, 9.0, 9.2, delta=0.30), q(715, 3.0, 3.1, delta=0.20), q(725, 1.4, 1.5, delta=0.15),
                 q(735, 0.66, 0.68, delta=0.10), q(745, 0.30, 0.32, delta=0.075), q(755, 0.12, 0.13, delta=0.05)]
        pick, log = select_contract(chain, self.today, 1500, lambda e: 15)
        self.assertEqual(pick['strike'], 735); self.assertEqual(pick['qty'], 1)
        self.assertAlmostEqual(pick['cost_per_contract'], 101 * 0.68 + 3.30)
        self.assertEqual(pick['stop_bid'], math.floor(0.5 * (101 * 0.68 + 3.30) / 99 * 100 + 1e-9) / 100)

    def test_delta_tie_lower_strike_and_gap(self):
        chain = [q(731, 0.50, 0.52, delta=0.30), q(730, 0.50, 0.52, delta=0.30)]   # exact tie at the 0.30 rung
        pick, _ = select_contract(chain, self.today, 1500, lambda e: 15)
        self.assertEqual(pick['target'], 0.30); self.assertEqual(pick['strike'], 730)
        far = [q(760, 0.10, 0.11, delta=0.45)]   # nearest delta 0.45 is > 0.12 from every rung
        self.assertIsNone(select_contract(far, self.today, 1500, lambda e: 15)[0])

    def test_spread_and_sessions_rules(self):
        wide = [q(735, 0.40, 0.72, delta=0.10)]  # 57% spread -> not eligible
        self.assertIsNone(select_contract(wide, self.today, 1500, lambda e: 15)[0])
        ok = [q(735, 0.66, 0.68, delta=0.10)]
        self.assertIsNone(select_contract(ok, self.today, 1500, lambda e: 9)[0])  # < 10 sessions to expiry

    def test_expiry_nearest_21_tie_shorter(self):
        a = q(735, 0.66, 0.68, exp=D(2026, 3, 11), delta=0.10)  # 19 DTE
        b = q(736, 0.66, 0.68, exp=D(2026, 3, 15), delta=0.10)  # 23 DTE
        pick, _ = select_contract([a, b], self.today, 1500, lambda e: 15)
        self.assertEqual(pick['expiry'], '2026-03-11')

    def test_qty_capped_by_ask_size(self):
        pick, _ = select_contract([q(735, 0.20, 0.21, delta=0.10, as_=2)], self.today, 100000, lambda e: 15)
        self.assertEqual(pick['qty'], 2)


class Mark(unittest.TestCase):
    pos = dict(qty=1, cost_per_contract=101 * 1.0 + 3.30)

    def test_stop_threshold(self):
        thr = 0.5 * self.pos['cost_per_contract'] / 99
        self.assertEqual(mark_position(self.pos, q(1, thr - 0.001, thr + 0.1), 3)['action'], 'stop')
        self.assertEqual(mark_position(self.pos, q(1, thr + 0.01, thr + 0.1), 3)['action'], 'hold')

    def test_invalid_quote_no_stop_but_time_loss(self):
        bad = q(1, 0.0, 0.05)
        self.assertEqual(mark_position(self.pos, bad, 4)['action'], 'hold')
        m = mark_position(self.pos, bad, 10)
        self.assertEqual(m['action'], 'time'); self.assertAlmostEqual(m['pnl'], -self.pos['cost_per_contract'])

    def test_bid_size_must_cover(self):
        self.assertFalse(mark_position(dict(qty=3, cost_per_contract=50), q(1, 0.1, 0.12, bs=2), 2)['valid'])


class Engine(unittest.TestCase):
    def test_one_position_and_no_reentry_on_exit_day(self):
        st = new_state(1500)
        sig = dict(signal=True, date='2026-02-19', r3=-.03, threshold=-.01, ibs=.1, dip=True, low_close=True)
        chain = [q(735, 0.66, 0.68, delta=0.10)]
        today = D(2026, 2, 20)
        ev = morning_step(st, today, sig, lambda: chain, lambda s: None, lambda e: 15, lambda e: 1)
        self.assertEqual(ev[0]['kind'], 'entry')
        ev = morning_step(st, D(2026, 2, 23), sig, lambda: chain, lambda s: q(735, 0.70, 0.72), lambda e: 15, lambda e: 1)
        self.assertEqual([e['kind'] for e in ev], ['hold', 'skip'])
        ev = morning_step(st, D(2026, 2, 24), sig, lambda: chain, lambda s: q(735, 0.10, 0.12), lambda e: 15, lambda e: 2)
        self.assertEqual([e['kind'] for e in ev], ['exit', 'skip'])
        self.assertEqual(st['last_exit'], '2026-02-24')
        cheap = [q(745, 0.48, 0.50, exp=D(2026, 3, 18), delta=0.10)]  # 21 DTE from Feb 25
        ev = morning_step(st, D(2026, 2, 25), sig, lambda: cheap, lambda s: None, lambda e: 15, lambda e: 1)
        self.assertEqual(ev[0]['kind'], 'entry')


class Calendar_(unittest.TestCase):
    def test_2026_holidays(self):
        self.assertEqual(sorted(holidays(2026)), [D(2026, 1, 1), D(2026, 1, 19), D(2026, 2, 16), D(2026, 4, 3), D(2026, 5, 25),
                                                  D(2026, 6, 19), D(2026, 7, 3), D(2026, 9, 7), D(2026, 11, 26), D(2026, 12, 25)])
        self.assertEqual(sorted(early_closes(2026)), [D(2026, 11, 27), D(2026, 12, 24)])

    def test_calendar_helpers(self):
        c = Calendar(builtin_sessions(D(2026, 2, 1), D(2026, 3, 31)), 'builtin')
        self.assertEqual(c.nth_after(D(2026, 2, 6), 10), D(2026, 2, 23))   # skips Presidents Day
        self.assertEqual(c.count_after_through(D(2026, 2, 6), D(2026, 2, 27)), 14)
        self.assertEqual(c.minutes_to_close(D(2026, 2, 6)), 360)


class Feeds(unittest.TestCase):
    def test_to_quote_and_single_item_lists(self):
        o = dict(symbol='SPY261211C00777000', bid=1.3, ask=1.35, bidsize=40, asksize=12, option_type='call', root_symbol='SPY')
        x = to_quote(o)
        self.assertEqual((x.symbol, x.strike, x.expiry, x.bid_size), ('261211C00777000', 777.0, D(2026, 12, 11), 40))
        self.assertEqual(Tradier._list(o), [o]); self.assertEqual(Tradier._list(None), [])

    def test_occ_text(self):
        self.assertEqual(occ_to_text('SPY261211C00777000'), 'SPY Dec 11 2026 $777 Call')
        self.assertEqual(occ_to_text('260227C00715500'), 'SPY Feb 27 2026 $715.5 Call')


if __name__ == '__main__':
    unittest.main()
