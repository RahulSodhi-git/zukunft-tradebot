import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

import autobot
import bot
import data
import signals


class NormalEntryFilterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cwd = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, cwd)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for target, kwargs in [
            ("requests.sessions.Session.request", {"side_effect": AssertionError("Network disabled")}),
            ("trader.client.Client", {"side_effect": AssertionError("Real exchange disabled")}),
            ("bot.log", {}), ("bot.note", {}),
        ]:
            self.stack.enter_context(patch(target, **kwargs))
        for name, value in {"LAST_CLOSE": {}, "LOSS_TIMES": {}, "RECENT_OPENS": [],
                            "LAST_NORMAL_CLOSE": [0.0], "_BTC24": {"ts": 0, "pct": None}}.items():
            self.stack.enter_context(patch.object(bot, name, value))
        self.df = pd.DataFrame({"time": pd.date_range("2026-01-01", periods=499, freq="4h"),
                                "open": 100., "high": 101., "low": 99., "close": 100., "volume": 1.})
        self.rules = {"normal_min_confirmation_families": 2, "normal_short_btc24_filter": True}

    def test_correlated_votes_count_once(self):
        votes = {name: 1 for name in signals.CONFIRMATION_FAMILIES["MA"]}
        self.assertEqual(signals.confirming_families(votes, 1), ["MA"])

    def test_family_majority_ties_flats_and_sides(self):
        votes = {"SMA Cross (50/200)": 1, "EMA Cross (20/50)": -1,
                 "MACD (12/26/9)": -1, "Momentum (ROC-14)": -1, "TRIX (15,9)": 1,
                 "RSI Mean-Reversion": 0}
        self.assertEqual(signals.confirming_families(votes, -1), ["Momentum"])
        self.assertEqual(signals.confirming_families(votes, 1), [])
        self.assertEqual(signals.confirming_families(votes, 0), [])

    def test_duplicate_and_unmapped_signals_do_not_inflate_families(self):
        votes = {"RSI Mean-Reversion": 1, "Bollinger Mean-Reversion": -1,
                 "Z-Score Mean-Reversion": -1, "CCI (20)": -1, "Buy & Hold": -1}
        self.assertEqual(signals.confirming_families(votes, -1), [])

    def test_disabled_strategies_never_vote_or_change_winner(self):
        registry = {name: (lambda df: np.ones(len(df)), "Basic") for name in
                    ("EMA Fast (9/21)", "Williams %R (14)", "MACD (12/26/9)")}
        stats = {"trades": 20, "return_pct": 10, "win_rate": 60}
        with patch.object(signals, "STRATEGIES", registry), patch.object(signals, "run", return_value=stats):
            best = signals.pick_best_strategy(self.df, exclude={"EMA Fast (9/21)", "Williams %R (14)"})
        self.assertEqual(best["name"], "MACD (12/26/9)")
        self.assertEqual(best["confirmation_family_names"], ["Momentum"])
        self.assertEqual(best["confirmations"], 1)

    def test_family_threshold_missing_metadata_and_rollback(self):
        self.assertFalse(signals.normal_families_ok({"confirmation_families": 1}, self.rules))
        self.assertTrue(signals.normal_families_ok({"confirmation_families": 2}, self.rules))
        self.assertFalse(signals.normal_families_ok({}, self.rules))
        self.assertTrue(signals.normal_families_ok({}, {}))

    def test_btc_short_boundaries_and_missing_data(self):
        for pct, allowed in [(-1., True), (0., True), (0.000001, False), (1., False),
                             (None, False), (float("nan"), False), (float("inf"), False)]:
            with self.subTest(pct=pct), patch.object(bot, "_btc_24h_change", return_value=pct):
                self.assertEqual(bot._normal_short_btc_ok(self.rules, -1), allowed)

    def test_long_and_disabled_gate_never_fetch_btc(self):
        with patch.object(bot, "_btc_24h_change") as fetch:
            self.assertTrue(bot._normal_short_btc_ok(self.rules, 1))
            self.assertTrue(bot._normal_short_btc_ok({}, -1))
        fetch.assert_not_called()

    def test_final_btc_check_bypasses_cached_value(self):
        bot._BTC24.update(ts=bot.time.time(), pct=-1)
        with patch.object(data, "_get", return_value={"priceChangePercent": "0.1"}) as fetch:
            self.assertFalse(bot._normal_short_btc_ok(self.rules, -1, fresh=True))
        fetch.assert_called_once()
        self.assertEqual(bot._BTC24["pct"], 0.1)

    def entry_context(self, side=1, families=2, btc=-1):
        trader = Mock(futures_positions=Mock(return_value=[]), futures_price=Mock(return_value=100))
        trader._pending_entries.return_value = {}
        trader.futures_market_order.return_value = {"margin": 100, "filled_qty": 3, "avg_price": 100}
        trader.place_stops.return_value = {"STOP_MARKET": "placed", "TAKE_PROFIT_MARKET": "placed"}
        best = {"name": "MACD (12/26/9)", "fn": lambda df: np.full(len(df), side),
                "ret": 10, "trades": 20, "signal": side, "confirmations": 3,
                "confirmation_families": families, "confirmation_family_names": ["MA", "Momentum"]}
        for target, kwargs in [
            ("get_ohlcv", {"return_value": self.df}),
            ("crypto_perp_symbols", {"return_value": {"TESTUSDT"}}),
            ("pick_best_strategy", {"return_value": best}),
            ("auto_leverage", {"return_value": 3}),
            ("auto_tp_sl", {"return_value": (120, 94, 20, 6)}),
            ("_entry_liquidity", {}),
            ("_btc_24h_change", {"return_value": btc}),
            ("_read_with_watch", {"side_effect": lambda t, r, s, fn, *a, **kw: fn(*a, **kw)}),
        ]:
            self.stack.enter_context(patch.object(bot, target, **kwargs))
        self.stack.enter_context(patch.object(bot.guards, "check_order"))
        return trader, best

    def test_one_family_blocks_execution_before_oi_or_order(self):
        trader, _ = self.entry_context(families=1)
        with patch.object(bot.coinalyze, "oi_change") as oi:
            bot.step(trader, "TESTUSDT", 100, {**self.rules, "normal_require_oi_rising": True}, {})
        oi.assert_not_called()
        trader.futures_market_order.assert_not_called()

    def test_positive_btc_blocks_short_execution(self):
        trader, _ = self.entry_context(side=-1, btc=0.1)
        bot.step(trader, "TESTUSDT", 100, self.rules, {})
        trader.futures_market_order.assert_not_called()

    def test_allowed_entry_saves_family_audit_and_both_stops(self):
        for side, btc in [(1, 1), (-1, 0), (-1, -1)]:
            with self.subTest(side=side, btc=btc):
                trader, _ = self.entry_context(side=side, btc=btc)
                bot.RECENT_OPENS.clear()
                state = {}
                bot.step(trader, "TESTUSDT", 100, self.rules, state)
                trader.futures_market_order.assert_called_once()
                self.assertEqual(state["TESTUSDT"]["confirmation_families"], 2)
                self.assertTrue(state["TESTUSDT"]["stop_placed"])
                self.assertTrue(state["TESTUSDT"]["tp_placed"])

    def test_btc_flip_or_outage_before_order_blocks_entry(self):
        for final in (0.1, None):
            trader, _ = self.entry_context(side=-1)
            with patch.object(bot, "_btc_24h_change", side_effect=[-1, final]):
                bot.step(trader, "TESTUSDT", 100, self.rules, {})
            trader.futures_market_order.assert_not_called()

    def test_stale_candidate_cannot_override_fresh_family_gate(self):
        trader, best = self.entry_context(families=1)
        candidate = {"strategy": best["name"], "signal": 1, "confirmation_families": 5,
                     "signal_bar": str(self.df["time"].iloc[-1])}
        bot.step(trader, "TESTUSDT", 100, self.rules, {}, candidate=candidate)
        trader.futures_market_order.assert_not_called()

    def test_fresh_short_check_preserves_existing_strategy_btc_gate(self):
        rules = {**self.rules, "normal_strategy_filters": {"Parabolic SAR": "btc24"},
                 "normal_strategy_btc24_min_pct": 0}
        for pct, allowed in [(-0.1, False), (0, True), (0.1, False)]:
            with patch.object(bot, "_btc_24h_change", return_value=pct):
                self.assertEqual(bot._normal_short_btc_ok(rules, -1, fresh=True,
                                                         strategy="Parabolic SAR"), allowed)
        trader, best = self.entry_context(side=-1)
        best["name"] = "Parabolic SAR"
        with patch.object(bot, "_btc_24h_change", side_effect=[0, 0, -0.1]):
            bot.step(trader, "TESTUSDT", 100, rules, {})
        trader.futures_market_order.assert_not_called()

    def test_existing_short_exit_is_not_blocked(self):
        trader, _ = self.entry_context(side=-1, btc=1, families=0)
        trader.futures_price.return_value = 80
        trader.futures_positions.return_value = [{"symbol": "TESTUSDT"}]
        state = {"TESTUSDT": {"side": -1, "entry": 100, "sl": 104, "peak": 100,
                              "leverage": 5, "strategy": "MACD (12/26/9)", "qty": 5, "size": 100}}
        with patch.object(bot, "_safe_close") as close:
            bot.step(trader, "TESTUSDT", 100,
                     {**self.rules, "normal_exit_mode": "ladder", "normal_target_margin_pct": 100}, state)
        close.assert_called_once()
        trader.futures_market_order.assert_not_called()

    def test_scanner_filters_original_winner_without_reranking(self):
        stats = {"return_pct": 10, "gross_return_pct": 11, "fees_pct": 1,
                 "trades": 20, "win_rate": 60, "max_dd": -5}
        chosen = {"name": "MACD (12/26/9)", "signal": 1, "score": 10,
                  "confirmations": 3, "confirmation_families": 1, "backtest": stats}
        with patch.object(autobot, "_fetch", side_effect=lambda task: (*task, self.df)), \
                patch.object(autobot, "pick_best_strategy", return_value=chosen) as pick, \
                patch.object(autobot, "auto_leverage", return_value=3):
            self.assertEqual(autobot.scan_and_rank(["TESTUSDT"], rules=self.rules), [])
            self.assertEqual(pick.call_count, 1)
            chosen["confirmation_families"] = 2
            results = autobot.scan_and_rank(["TESTUSDT"], rules=self.rules)
        self.assertEqual(results[0]["confirmation_families"], 2)

    def test_production_configuration_keeps_existing_rules(self):
        config = json.loads((Path(bot.__file__).parent / "risk_rules.json").read_text())
        self.assertTrue(config["normal_short_btc24_filter"])
        self.assertEqual(config["normal_min_confirmation_families"], 2)
        self.assertEqual([config[k] for k in ("regular_slots", "special_slots", "gainer_slots")], [7, 3, 0])
        self.assertEqual(config["normal_stop_ladder"], [[25, 0], [50, 25], [75, 50], [90, 75]])
        self.assertEqual(config["stop_loss_pct"], 20)
        self.assertEqual(config["special_stop_margin_pct"], 10)
        self.assertEqual(config["special_btc24_min_pct"], 1)


if __name__ == "__main__":
    unittest.main()
