import math
import unittest
from copy import deepcopy
from hedgesure.data import synthetic
from hedgesure.engine import run,black_call_fv,bounded_mv

class V02Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=synthetic()
        cls.base=run(cls.data)
        cls.delay=run(cls.data,settlement_delay_days=7,contingent_reservation_bps=5)

    def test_legacy_demo_metrics_unchanged(self):
        expected=[28.921724352208145,106.0589155581587,28.163179697816236,
                  28.921724352208145,28.103102583789948,7.126421780082685]
        for m,x in zip(self.base["metrics"],expected):
            self.assertAlmostEqual(m["fx_sd"],x,places=8)

    def test_minimum_variance_fit(self):
        h,raw=bounded_mv([2,4,6],[1,2,3],10)
        self.assertAlmostEqual(h,2)
        self.assertEqual(bounded_mv([2,4,6],[1,2,3],1)[0],1)
        self.assertEqual(bounded_mv([6,4,2],[1,2,3],10)[0],0)
        self.assertTrue(0<=self.base["mv_fx_notional"]<=10000)

    def test_post_trigger_timing_and_activation(self):
        for r in self.base["rows"]:
            self.assertEqual(r["strategies"]["M6"]["post_notional"],0)
            self.assertEqual(r["strategies"]["M6"]["net_cost"],r["strategies"]["M0"]["net_cost"])
            self.assertAlmostEqual(r["strategies"]["M8"]["net_cost"],r["strategies"]["M4"]["net_cost"])
        self.assertGreater(self.delay["post_trigger_claim_windows"],0)
        for r in self.delay["rows"]:
            s=r["strategies"]["M6"]
            if s["post_notional"]:
                self.assertEqual(r["trigger"],1)
                self.assertLessEqual(r["available"],r["post_quote_date"])
                self.assertLess(r["post_quote_date"],r["settlement"])
                self.assertAlmostEqual(s["net_cost"],r["liability_eur"]*r["post_forward"]+s["fee"])
            else:
                self.assertEqual(s["hedge_pnl"],0)
            hybrid=r["strategies"]["M8"]
            self.assertLessEqual(hybrid["notional"],10000+1e-9)
            if r["trigger"] and r["post_forward"] is not None:
                self.assertAlmostEqual(hybrid["notional"],10000)
            if not r["trigger"]:
                self.assertEqual(hybrid["post_notional"],0)

    def test_option_price_and_payoff(self):
        self.assertEqual(black_call_fv(.9,1,0,.2),0)
        self.assertAlmostEqual(black_call_fv(1,1,1,.2),.079655674554,places=10)
        self.assertGreater(black_call_fv(1,1,1,.3),black_call_fv(1,1,1,.2))
        for r in self.base["rows"]:
            s=r["strategies"]["M7"]
            self.assertAlmostEqual(s["hedge_pnl"],10000*max(r["spot_end"]-r["forward"],0))
            self.assertGreater(s["premium"],0)
            self.assertAlmostEqual(s["net_cost"],r["gross_gbp"]-s["hedge_pnl"]+s["fee"]+s["premium"])

    def test_contingent_reservation_and_surface(self):
        for r in self.delay["rows"]:
            s=r["strategies"]["M5"]
            self.assertGreater(s["premium"],0)
            if not r["trigger"]:
                self.assertAlmostEqual(s["net_cost"],s["premium"])
            self.assertAlmostEqual(s["net_cost"],r["liability_eur"]*s["strike"]+s["fee"]+s["premium"])
        m=next(m for m in self.delay["metrics"] if m["id"]=="M5")
        grid=next(g for g in self.delay["pricing_grid"] if g["markup_bps"]==25 and g["reservation_bps"]==5)
        for key in ["total","incremental_cost","fx_sd","fx_es95","premium_total"]:
            self.assertAlmostEqual(m[key],grid[key],places=6)
        grid_no=next(g for g in self.delay["pricing_grid"] if g["markup_bps"]==25 and g["reservation_bps"]==0)
        self.assertGreater(grid["total"],grid_no["total"])

    def test_training_no_lookahead(self):
        perturbed=deepcopy(self.data)
        for d in perturbed["rain"]:
            if d>="2024-01-01":perturbed["rain"][d]+=100
        for d in perturbed["gbp_per_eur"]:
            if d>="2024-01-01":perturbed["gbp_per_eur"][d]*=1.5
        b=run(perturbed)
        for k in ["threshold_mm","mv_fx_notional","option_training_vol","pricing_diagnostics"]:
            self.assertEqual(self.base[k],b[k])
        self.assertEqual([r for r in self.base["rows"] if r["settlement"]<"2024-01-01"],
                         [r for r in b["rows"] if r["settlement"]<"2024-01-01"])

    def test_no_free_option(self):
        b=run(self.data,option_ratio=0)
        for r in b["rows"]:
            self.assertEqual(r["strategies"]["M7"]["net_cost"],r["strategies"]["M0"]["net_cost"])

    def test_invalid_parameters(self):
        for kwargs in [dict(settlement_delay_days=8),dict(option_ratio=1.1),dict(contingent_reservation_bps=-1)]:
            with self.assertRaises(ValueError):run(self.data,**kwargs)

if __name__=="__main__":unittest.main()
