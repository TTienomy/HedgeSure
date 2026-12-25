import unittest,csv,tempfile
from pathlib import Path
from datetime import date,timedelta
from hedgesure.depeg import DailyPrice,load_daily_price
from hedgesure.settlement import replay
from hedgesure.research import run_research
from test_settlement_routing import miniature,baseline,margins

class CoverageTests(unittest.TestCase):
    def test_uploaded_kraken_7_columns(self):
        p=Path(__file__).resolve().parents[1]/"data"/"USDCUSD_1440.csv"
        price=load_daily_price(p,"Kraken USDC/USD","kraken","bank_warmup")
        self.assertEqual(len(price.prices),2458)
        self.assertEqual(min(price.prices),date(2020,1,8))
        self.assertEqual(max(price.prices),date(2026,9,30))
        self.assertAlmostEqual(price.prices[date(2023,3,11)],.967)
        self.assertFalse(price.eligible(date(2020,2,6)))
        self.assertTrue(price.eligible(date(2020,2,7)))
    def test_warmup_forces_bank_and_par_control_does_not_change_coverage(self):
        p=miniature(0.,800.,0);d=p["start"]
        # Two distinct USD receipts, first in the warmup and second after.
        existing=p["receipts"][d][0]
        later=d+timedelta(days=5);p["receipts"][later]=[dict(existing,id="second")]
        prices={d+timedelta(days=i):.99 for i in range(-25,10)}
        historical=DailyPrice(prices,"test",coverage="bank_warmup")
        par=DailyPrice(prices,"test",coverage="bank_warmup",valuation="par_control")
        self.assertEqual(historical.validate(p)["warmup_usd_receipts"],1)
        with self.assertRaises(ValueError):DailyPrice(prices,"test").validate(p)
        a,_,_,routes=replay(p,baseline(bank_receipt_lag=1),"S1",margins(p),price=historical)
        b,_,_,routes2=replay(p,baseline(bank_receipt_lag=1),"S1",margins(p),price=par)
        self.assertEqual([x["selected_rail"] for x in routes],["bank","stablecoin"])
        self.assertEqual([x["selected_rail"] for x in routes2],["bank","stablecoin"])
        self.assertEqual(a["depeg_warmup_usd_receipt_count"],1)
        self.assertEqual(a["depeg_eligible_usd_receipt_count"],1)
        self.assertAlmostEqual(a["realized_haircut_loss_gbp"],8)
        self.assertAlmostEqual(b["realized_haircut_loss_gbp"],0)
        self.assertIsNone(routes[0]["expected_haircut_bps"])
        self.assertEqual(routes[0]["routing_reason"],"bank_only_price_warmup")
    def test_gap_after_warmup_is_not_masked(self):
        p=miniature(0.,800.,0);d=p["start"]
        prices={d+timedelta(days=i):1. for i in range(-40,2)}
        prices.pop(d-timedelta(days=2))
        with self.assertRaisesRegex(ValueError,"missing"):DailyPrice(prices,"fixture",coverage="bank_warmup").validate(p)
