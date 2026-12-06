import unittest, random, datetime as dt, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from dipcall.strategy import Quote, select_contract, bs_delta
from dipcall import shadow
from dipcall.notify import buy_limit, sell_limit, buy_step, buy_text

D = dt.date


def q(strike, bid, ask, exp, delta, bs=10, as_=10):
    return Quote(symbol=f"{exp:%y%m%d}C{int(strike * 1000):08d}", expiry=exp, strike=strike, bid=bid, ask=ask,
                 bid_size=bs, ask_size=as_, delta=delta)


def rand_chain(rng, today):
    out = []
    for dte in (7, 14, 17, 21, 24, 28, 35):
        e = today + dt.timedelta(days=dte)
        for i in range(25):
            ask = round(rng.uniform(0.04, 12), 2); bid = round(max(0.0, ask * rng.uniform(0.5, 0.99)), 2)
            out.append(q(650 + 5 * i, bid, ask, e, round(rng.uniform(0.01, 0.6), 4), rng.randint(0, 20), rng.randint(0, 20)))
    return out


class SelectParity(unittest.TestCase):
    def test_base_config_equals_frozen_select(self):
        rng = random.Random(7); today = D(2026, 3, 2)
        for _ in range(300):
            ch = rand_chain(rng, today); eq = rng.choice([800, 1500, 2700, 6000]); ste = lambda e, r=rng.randint(5, 20): r
            a, _ = select_contract(ch, today, eq, ste)
            b, _ = shadow.select_variant(ch, today, eq, ste, 700.0, {})
            self.assertEqual(a is None, b is None)
            if a: self.assertEqual((a['symbol'], a['qty']), (b['symbol'], b['qty']))

    def test_max_otm_skips_rung_not_prefilters(self):
        today = D(2026, 2, 20); e = D(2026, 3, 13)
        ch = [q(700, 9.0, 9.2, e, 0.30), q(740, 0.66, 0.68, e, 0.10), q(760, 0.30, 0.32, e, 0.075)]
        p, _ = shadow.select_variant(ch, today, 1500, lambda x: 15, 700.0, dict(max_otm=0.05))
        self.assertIsNone(p)   # 0.30 unaffordable, 740 and 760 are > 5% OTM
        p, _ = shadow.select_variant(ch, today, 1500, lambda x: 15, 710.0, dict(max_otm=0.05))
        self.assertEqual(p['strike'], 740)

    def test_spread_cap_and_monthly(self):
        today = D(2026, 2, 20); e = D(2026, 3, 13); m = D(2026, 3, 20)
        ch = [q(735, 0.60, 0.68, e, 0.10), q(735, 0.66, 0.68, m, 0.10)]
        p, _ = shadow.select_variant(ch, today, 1500, lambda x: 15, 700.0, dict(cap=0.10))
        self.assertEqual(p['expiry'], '2026-03-20')     # the 21-DTE weekly is 12.5% wide
        p, _ = shadow.select_variant(ch, today, 1500, lambda x: 15, 700.0, dict(monthly=True))
        self.assertEqual(p['expiry'], '2026-03-20')
        self.assertTrue(shadow.is_monthly(D(2026, 4, 2), lambda d: d != D(2026, 4, 3)) is False)   # 3rd Fri of Apr 2026 is Apr 17
        self.assertTrue(shadow.is_monthly(D(2026, 4, 16), lambda d: d != D(2026, 4, 17)))


class Context(unittest.TestCase):
    def bars(self, adj):
        return [dict(date=D(2025, 1, 1) + dt.timedelta(i), adj=a) for i, a in enumerate(adj)]

    def test_trend_and_drawdown(self):
        c = shadow.context(self.bars([100.0] * 150 + [99.0]), {})
        self.assertFalse(shadow.ctx_ok('above100', c)); self.assertTrue(shadow.ctx_ok('ddlt5', c))
        c = shadow.context(self.bars([100.0] * 150 + [94.0]), {})
        self.assertFalse(shadow.ctx_ok('ddlt5', c))
        c = shadow.context(self.bars([100.0] * 50), {})
        self.assertTrue(shadow.ctx_ok('above100', c)); self.assertTrue(shadow.ctx_ok('ddlt5', c))   # too little history: pass

    def test_iv(self):
        b = self.bars([100.0] * 120)
        s = b[-1]['date'].isoformat()
        self.assertTrue(shadow.ctx_ok('ivlt20', shadow.context(b, {s: 0.15})))
        self.assertFalse(shadow.ctx_ok('ivlt20', shadow.context(b, {s: 0.25})))
        self.assertTrue(shadow.ctx_ok('ivlt20', shadow.context(b, {})))

    def test_iv21_recovers_vol(self):
        import math
        from dipcall.strategy import _ncdf
        S, r, qd, T, v = 700.0, 0.04, 0.012, 21 / 365, 0.18
        def price(K):
            sd = v * math.sqrt(T); d1 = (math.log(S / K) + (r - qd + v * v / 2) * T) / sd
            return S * math.exp(-qd * T) * _ncdf(d1) - K * math.exp(-r * T) * _ncdf(d1 - sd)
        today = D(2026, 3, 2); e = today + dt.timedelta(21)
        ch = [q(K, round(price(K), 4), round(price(K), 4), e, None) for K in range(680, 725, 5)]
        self.assertAlmostEqual(shadow.iv21(ch, today, S, 0), v, places=3)
        self.assertEqual(shadow.nearest_21([today + dt.timedelta(x) for x in (14, 19, 23, 28)], today), today + dt.timedelta(19))


class Stop(unittest.TestCase):
    def test_stop_80(self):
        pos = dict(entry='2026-03-02', symbol='x', qty=1, ask=1.0, cost_per_contract=104.3)
        def run(cfg, bid):
            book = dict(equity=1500.0, position=dict(pos), last_exit=None, trades=[])
            shadow.step(book, cfg, D(2026, 3, 5), None, None, None, lambda s: Quote('x', D(2026, 3, 27), 700, bid, bid + 0.02, 5, 5),
                        None, lambda e: 3, lambda: 700.0, lambda d: True)
            return book['position'] is None
        self.assertTrue(run({}, 0.40)); self.assertFalse(run(dict(stop=0.8), 0.40)); self.assertTrue(run(dict(stop=0.8), 0.20))


class EValue(unittest.TestCase):
    def test_null_stays_low_and_edge_grows(self):
        from dipcall.evalue import e_process, excesses
        import random
        rng = random.Random(3)
        hits = 0
        for _ in range(400):
            xs = [rng.choice([-0.6, -0.6, -0.6, 1.8]) for _ in range(150)]   # mean exactly 0
            if max(e_process(xs)) >= 20: hits += 1
        self.assertLess(hits / 400, 0.06)
        xs = [rng.choice([-0.6, -0.6, 2.5]) for _ in range(300)]            # mean +0.43
        self.assertGreater(max(e_process(xs)), 20)
        tr = [dict(entry='2026-01-02', exit='2026-01-09', ret=0.5)]
        self.assertAlmostEqual(excesses(tr, {'2026-01-02': 100.0, '2026-01-09': 110.0})[0], 0.4)


class Hold12(unittest.TestCase):
    def test_hd12_exits_on_12th_session(self):
        pos = dict(entry='2026-03-02', symbol='x', qty=1, ask=1.0, cost_per_contract=104.3)
        def run(cfg, k):
            book = dict(equity=1500.0, position=dict(pos), last_exit=None, trades=[])
            shadow.step(book, cfg, D(2026, 3, 20), None, None, None, lambda s: Quote('x', D(2026, 4, 17), 700, 0.9, 0.95, 5, 5),
                        None, lambda e: k, lambda: 700.0, lambda d: True)
            return book['position'] is None
        self.assertTrue(run({}, 10)); self.assertFalse(run(dict(hold=12), 10)); self.assertFalse(run(dict(hold=12), 11)); self.assertTrue(run(dict(hold=12), 12))

    def test_hd12_needs_12_sessions_to_expiry(self):
        today = D(2026, 2, 20); e = D(2026, 3, 13)
        ch = [q(735, 0.66, 0.68, e, 0.10)]
        self.assertIsNotNone(shadow.select_variant(ch, today, 1500, lambda x: 11, 700.0, {})[0])
        self.assertIsNone(shadow.select_variant(ch, today, 1500, lambda x: 11, 700.0, dict(hold=12))[0])
        self.assertIsNotNone(shadow.select_variant(ch, today, 1500, lambda x: 12, 700.0, dict(hold=12))[0])


class Limits(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(buy_limit(0.60, 0.65), 0.63)   # mid 0.625 rounded up
        self.assertEqual(buy_limit(0.64, 0.65), 0.65)
        self.assertEqual(sell_limit(0.60, 0.68), 0.62)
        self.assertEqual(sell_limit(0.60, 0.61), 0.60)

    def test_buy_step(self):
        self.assertEqual(buy_step(0.56, 0.65), 0.63)    # 0.56 + 0.75 * 0.09 = 0.6275 -> 0.63
        self.assertEqual(buy_step(0.64, 0.65), 0.65)    # one tick: never above the ask
        self.assertEqual(buy_step(0.40, 0.42), 0.42)    # 0.415 -> 0.42 (the ask)
        self.assertGreaterEqual(buy_step(0.40, 0.48), buy_limit(0.40, 0.48))
        self.assertIn('nothing to save', buy_text(1, 0.64, 0.65))
        self.assertIn('75% of the spread', buy_text(1, 0.56, 0.65))
        self.assertNotIn('75% of the spread', buy_text(1, 0.40, 0.42))


if __name__ == '__main__':
    unittest.main()
