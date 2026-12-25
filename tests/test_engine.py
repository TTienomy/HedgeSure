import unittest
from datetime import date
from unittest.mock import patch
from hedgesure.data import synthetic, load, ecb, weather
from hedgesure.engine import run, replay, settlement, fair_forward, weekly_windows

class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=synthetic()
        cls.result=run(cls.data,forward_fee_bps=0,contingent_points_bps=0)

    def test_data_reproducible_and_unambiguously_synthetic(self):
        self.assertEqual(self.data["source"],"demo")
        self.assertEqual(self.data["rain"],synthetic()["rain"])

    def test_chronological_and_nonoverlap(self):
        r=self.result
        self.assertGreater(r["train_n"],500)
        self.assertGreater(r["test_n"],300)
        self.assertTrue(all(x["start"]>="2020-01-01" for x in r["rows"]))
        self.assertTrue(all(a["end"]<b["start"] for a,b in zip(r["rows"],r["rows"][1:])))
        self.assertTrue(all(x["quote_date"]<x["start"]<x["end"]<x["settlement"] for x in r["rows"]))

    def test_full_forward_and_contingent_identity_zero_costs(self):
        for r in self.result["rows"]:
            full=r["strategies"]["M1"]
            ecf=r["strategies"]["M5"]
            self.assertAlmostEqual(full["net_cost"],r["gross_gbp"]-10000*(r["spot_end"]-r["forward"]))
            self.assertAlmostEqual(ecf["net_cost"],r["liability_eur"]*r["forward"])
            if r["trigger"]==0:
                self.assertEqual(ecf["notional"],0)
                self.assertEqual(ecf["net_cost"],0)

    def test_fixed_and_rolling_notional_bounds(self):
        for r in self.result["rows"]:
            for s in r["strategies"].values():
                self.assertGreaterEqual(s["notional"],0)
                self.assertLessEqual(s["notional"],10000)

    def test_future_perturbation_does_not_change_earlier_inputs(self):
        data={**self.data,"rain":dict(self.data["rain"])}
        for d in data["rain"]:
            if d >= "2024-01-01": data["rain"][d]+=500
        result=run(data,forward_fee_bps=0,contingent_points_bps=0)
        self.assertEqual(result["threshold_mm"],self.result["threshold_mm"])
        self.assertEqual(result["mv_notional"],self.result["mv_notional"])
        before=lambda x:[r for r in x["rows"] if r["start"]<"2024-01-01" and r["end"]<"2024-01-01"]
        self.assertEqual(before(result),before(self.result))

    def test_rain_publication_lag(self):
        rows=weekly_windows(self.data,.04,.02)
        self.assertTrue(all((date.fromisoformat(r["available"])-date.fromisoformat(r["end"])).days==7 for r in rows))

    def test_historical_replay_subset(self):
        r=replay(self.data)
        self.assertEqual(len(r["cases"]),6)
        g=next(x for x in r["cases"] if x["country"]=="Guatemala")
        self.assertEqual(g["payout_usd"],6376184)
        self.assertEqual(g["reference_date"],"2024-07-01")
        self.assertIn("synthetic FX",r["warning"])

    def test_settlement_fallback(self):
        self.assertEqual(settlement(10000,.85,depeg_pct=2)["chosen"],"Fiat fallback")
        self.assertEqual(settlement(10000,.85,stable_failed=True)["chosen"],"Fiat fallback")
        self.assertEqual(settlement(10000,.85,stable_pct=.1)["chosen"],"Stablecoin (simulated)")
        self.assertEqual(settlement(0,.85)["total_gbp"],0)
        self.assertEqual(settlement(0,.85)["chosen"],"No payout")

    def test_forward_direction(self):
        self.assertGreater(fair_forward(.85,1,.05,.02),.85)
        self.assertAlmostEqual(fair_forward(.85,1,.02,.02),.85)

    def test_invalid_input(self):
        with self.assertRaises(ValueError): run(self.data,percentile=2)
        with self.assertRaises(ValueError): settlement(1,.85,depeg_pct=100)

    def test_missing_real_never_substitutes_demo(self):
        with patch("pathlib.Path.exists", return_value=False):
            with self.assertRaises(FileNotFoundError): load("real","Cologne")

    def test_api_parser_formats(self):
        raw="TIME_PERIOD,OBS_VALUE\n"+"\n".join(f"2010-01-{i:03},0.85" for i in range(110))
        with patch("hedgesure.data.download_text",return_value=raw):
            vals,url=ecb("D.GBP.EUR.SP00.A");self.assertEqual(len(vals),110);self.assertIn("format=csvdata",url)
        import json
        fake=json.dumps({"daily":{"time":[str(i) for i in range(110)],"precipitation_sum":[1]*110}})
        with patch("hedgesure.data.download_text",return_value=fake):
            vals,url=weather("Cologne");self.assertEqual(len(vals),110);self.assertIn("precipitation_sum",url)

if __name__=="__main__": unittest.main()
