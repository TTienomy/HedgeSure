import unittest
from datetime import timedelta,date
from pathlib import Path
from hedgesure.depeg import DailyPrice,load_daily_price
from hedgesure.settlement import replay,prepare,margin_schedule,terms
from hedgesure.rolling import rolling_estimate
from test_settlement_routing import miniature,baseline,margins
from risk_suite import metrics_summary,capacity_summary

class RiskTests(unittest.TestCase):
    def test_real_low_and_close_are_distinct(self):
        path=Path(__file__).resolve().parents[1]/"data"/"USDCUSD_1440.csv"
        c=load_daily_price(path,"Kraken","kraken","bank_warmup")
        l=load_daily_price(path,"Kraken","kraken","bank_warmup","historical_low")
        d=date(2023,3,11)
        self.assertAlmostEqual(c.realized(d,10),330)
        self.assertAlmostEqual(l.realized(d,10),1260)
        self.assertAlmostEqual(c.expected(d,10),l.expected(d,10))
        self.assertLess(c.stress_prior(d,10),1260)
        self.assertGreaterEqual(c.stress_prior(d+timedelta(days=1),10),1260-1e-6)
    def test_no_current_low_leak_to_s5(self):
        p=miniature(1000.,800.,0);d=p["start"]
        closes={d-timedelta(days=i):1. for i in range(31)}
        lows=dict(closes);lower=dict(lows);lower[d]=.87
        a=DailyPrice(closes,"fixture",valuation="historical_low",lows=lows)
        b=DailyPrice(closes,"fixture",valuation="historical_low",lows=lower)
        cfg=baseline(bank_receipt_lag=3,stablecoin_fee_bps=0)
        x,_,_,rx=replay(p,cfg,"S5",margins(p),price=a,risk_buffer_gbp=10,risk_floor_bps=100)
        y,_,_,ry=replay(p,cfg,"S5",margins(p),price=b,risk_buffer_gbp=10,risk_floor_bps=100)
        self.assertEqual(rx[0]["selected_rail"],ry[0]["selected_rail"])
        self.assertEqual(rx[0]["stress_haircut_bps"],ry[0]["stress_haircut_bps"])
        self.assertEqual(rx[0]["stress_haircut_bps"],100)
        self.assertEqual(rx[0]["forecast_effective_credit_limit_gbp"],190)
        self.assertEqual(x["stablecoin_count"],1)
        self.assertAlmostEqual(y["realized_haircut_loss_gbp"],104)
        self.assertLessEqual(y["peak_drawn_credit_gbp"],200+1e-6)
    def test_low_must_exist(self):
        with self.assertRaises(ValueError):DailyPrice({date(2020,1,1):1},"fixture",valuation="historical_low")
        with self.assertRaises(ValueError):DailyPrice({date(2020,1,1):1},"fixture",lows={date(2020,1,1):2})
    def test_forecast_reserve_does_not_change_committed_fee(self):
        d=date(2020,1,6);cfg=baseline(credit_limit_gbp=1000,commitment_rate=.1)
        base=rolling_estimate(d,d+timedelta(days=1),1000,0,0,100,{},cfg,0)
        guarded=rolling_estimate(d,d+timedelta(days=1),1000,0,0,100,{},cfg,0,forecast_limit=750)
        self.assertEqual(base,guarded)
    def test_risk_summary_requires_all_scenarios_and_tail(self):
        rows=[]
        for line,lowok in [(3750,True),(4000,False),(5250,True)]:
            for valuation in ("par_control","historical_close","historical_low"):
                rows.append(dict(id="S5",sponsor_cap_gbp=0,credit_limit_gbp=line,valuation=valuation,
                    full_cycle_feasible=valuation!="historical_low" or lowok,settlement_incremental_cost_gbp=100,
                    realized_haircut_loss_gbp=0,stablecoin_count=1,days_any_shortfall=int(not lowok and valuation=="historical_low"),peak_joint_funding_usage_gbp=100))
        c=capacity_summary(metrics_summary(rows))[0]
        self.assertEqual(c["minimum_line_all_three_gbp"],3750)
        self.assertEqual(c["upper_tail_floor_all_three_gbp"],5250)
if __name__=="__main__":unittest.main()
