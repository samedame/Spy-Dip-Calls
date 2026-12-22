"""Market-data source order (Alpaca first, Tradier second) added 2026-12-09. Offline: Alpaca calls are stubbed."""
import datetime as dt
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from dipcall import feeds, alpaca_options as alp
from dipcall.market_calendar import Calendar

D = dt.date


def row(occ, bid, ask):
    r = alp.row_from_snapshot(occ, {"latestQuote": {"bp": bid, "ap": ask, "bs": 3, "as": 4}})
    return r


class Dummy:
    def __init__(self, name, fail=False):
        self.name, self.fail, self.calls = name, fail, []

    def spot(self):
        self.calls.append('spot')
        if self.fail: raise RuntimeError(f'{self.name} down')
        return 700.0, {}

    def calendar(self, y, m):
        if self.fail: raise RuntimeError('no')
        return {}


class MarketOrder(unittest.TestCase):
    def test_first_source_wins_and_is_recorded(self):
        a, t = Dummy('alpaca'), Dummy('tradier')
        m = feeds.Market([a, t])
        self.assertEqual(m.spot()[0], 700.0)
        self.assertEqual(m.sources['spot'], 'alpaca')
        self.assertEqual(t.calls, [])

    def test_falls_back_and_reports_both_errors(self):
        m = feeds.Market([Dummy('alpaca', fail=True), Dummy('tradier')])
        m.spot()
        self.assertEqual(m.sources['spot'], 'tradier')
        m2 = feeds.Market([Dummy('alpaca', fail=True), Dummy('tradier', fail=True)])
        with self.assertRaises(RuntimeError) as cm:
            m2.spot()
        self.assertIn('alpaca: alpaca down', str(cm.exception))
        self.assertIn('tradier: tradier down', str(cm.exception))

    def test_no_sources_is_a_clear_error(self):
        with self.assertRaises(RuntimeError) as cm:
            feeds.Market([])
        self.assertIn('ALPACA_API_KEY_ID', str(cm.exception))

    def test_market_factory_order(self):
        with mock.patch.dict(os.environ, {'ALPACA_API_KEY_ID': 'PK', 'ALPACA_API_SECRET_KEY': 's', 'TRADIER_API_KEY': 't'}):
            self.assertEqual(feeds.market().name, 'alpaca+tradier')
        with mock.patch.dict(os.environ, {'ALPACA_API_KEY_ID': '', 'ALPACA_API_SECRET_KEY': '', 'TRADIER_API_KEY': 't'}):
            self.assertEqual(feeds.market().name, 'tradier')

    def test_calendar_falls_back_to_builtin_when_no_source_has_one(self):
        cal = Calendar.load(feeds.Market([Dummy('alpaca', fail=True)]), D(2026, 12, 9))
        self.assertEqual(cal.source, 'builtin')
        self.assertTrue(cal.is_session(D(2026, 12, 9)))
        self.assertFalse(cal.is_session(D(2026, 12, 25)))


class AlpacaMarketMapping(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {'ALPACA_API_KEY_ID': 'PK', 'ALPACA_API_SECRET_KEY': 's'})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_chain_and_expirations(self):
        rows = [row('SPY261230C00740000', 1.0, 1.05), row('SPY261230C00760000', 0.3, 0.32), row('SPY270108C00740000', 2.0, 2.1)]
        with mock.patch.object(alp, 'stock_snapshot', return_value={'latestTrade': {'p': 724.0}}), \
                mock.patch.object(alp, 'chain', return_value=rows) as ch:
            m = feeds.AlpacaMarket()
            self.assertEqual(m.expirations(), [D(2026, 12, 30), D(2027, 1, 8)])
            q = m.chain(D(2026, 12, 30))
            self.assertEqual(ch.call_count, 1)                       # one fetch serves every expiry
            kw = ch.call_args.kwargs
            self.assertEqual(kw['type'], 'call')
            self.assertEqual((kw['strike_gte'], kw['strike_lte']), (round(724 * 0.8), round(724 * 1.3)))
        self.assertEqual([x.symbol for x in q], ['261230C00740000', '261230C00760000'])
        self.assertEqual((q[0].bid, q[0].ask, q[0].bid_size, q[0].ask_size, q[0].strike), (1.0, 1.05, 3, 4, 740.0))

    def test_option_quote_and_history(self):
        with mock.patch.object(alp, 'snapshots', return_value={'SPY261230C00740000': row('SPY261230C00740000', 1.1, 1.2)}):
            q = feeds.AlpacaMarket().option_quote('261230C00740000')
        self.assertEqual((q.bid, q.ask), (1.1, 1.2))
        bars = [dict(date=D(2026, 12, 8), open=1, high=2, low=0.5, close=1.5, volume=1)]
        with mock.patch.object(alp, 'stock_daily_bars', return_value=bars):
            h = feeds.AlpacaMarket().history(D(2026, 12, 1), D(2026, 12, 8))
        self.assertEqual(h[0]['adj'], 1.5)

    def test_spot_without_price_raises(self):
        with mock.patch.object(alp, 'stock_snapshot', return_value={}):
            with self.assertRaises(RuntimeError):
                feeds.AlpacaMarket().spot()


class SharedClient(unittest.TestCase):
    def test_shared_client_suite(self):
        sys.path.insert(0, os.path.dirname(__file__))
        import test_alpaca_options as t
        for name in [n for n in dir(t) if n.startswith('test_')]:
            t.setup_function()
            try:
                getattr(t, name)()
            finally:
                t.teardown_function()


if __name__ == '__main__':
    unittest.main()
