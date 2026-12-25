import copy
import json
import tempfile
import unittest
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
from hedgesure.data import synthetic
from hedgesure.decision import run_decision
from hedgesure.settlement import prepare
from hedgesure.depeg import load_daily_price
from oos_suite import (LOCATIONS,PROTOCOL,EVAL_START,EVAL_END,EXT_START,EXT_END,OLD_END,
                       demo_datasets,training_signature,real_datasets,digest,PRICE_PATH,NoPriorLow)


class TemporalHoldoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old,cls.extended,_=demo_datasets()
        cls.baseline=prepare(dict(source="demo"),datasets=cls.old)
        cls.args=dict(source="demo",evaluation_start=EVAL_START,evaluation_end=EVAL_END)
        cls.prep=prepare(cls.args,datasets=cls.extended)

    def test_frozen_training_and_exact_cohorts(self):
        self.assertEqual(training_signature(self.baseline),training_signature(self.prep))
        self.assertEqual(self.prep["r"]["test_start"],EVAL_START)
        self.assertEqual(self.prep["r"]["test_end"],EVAL_END)
        self.assertEqual(self.prep["r"]["test_n"],29)
        self.assertGreater(self.prep["start"],self.baseline["end"])

    def test_missing_cohort_fails_instead_of_trimming(self):
        bad=copy.deepcopy(self.extended)
        del bad[LOCATIONS[0]]["rain"][EVAL_START]
        with self.assertRaisesRegex(ValueError,"Incomplete fixed evaluation period"):
            prepare(self.args,datasets=bad)

    def test_late_weather_does_not_change_earlier_cohort(self):
        bad=copy.deepcopy(self.extended)
        for d in bad[LOCATIONS[0]]["rain"]:
            if d>="2026-07-01":
                bad[LOCATIONS[0]]["rain"][d]+=10000.
        other=prepare(self.args,datasets=bad)
        self.assertEqual(training_signature(self.prep),training_signature(other))
        self.assertEqual(self.prep["r"]["rows"][0],other["r"]["rows"][0])

    def test_price_coverage_and_forecast_ablation(self):
        price=load_daily_price(PRICE_PATH,"Kraken","kraken","bank_warmup","historical_low")
        p=price.validate(self.prep)
        self.assertEqual(p["warmup_usd_receipts"],0)
        no=NoPriorLow(price)
        d=date(2026,5,1)
        self.assertEqual(no.realized(d,10),price.realized(d,10))
        self.assertEqual(no.expected(d,10),price.expected(d,10))
        self.assertEqual(no.stress_prior(d,10),0.)


class ExtensionCacheTests(unittest.TestCase):
    def test_append_prefix_and_hash_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)
            def series(a,b,v):return {(a+timedelta(days=i)).isoformat():v for i in range((b-a).days+1)}
            prefix_dates=series(OLD_END-timedelta(days=150),OLD_END,1.)
            for loc in LOCATIONS:
                (dest/f"real_{loc}.json").write_text(json.dumps(dict(source="real",location=loc,
                  rain=prefix_dates,gbp_per_eur=prefix_dates,gbp_per_usd=prefix_dates,provenance={"test":True})))
            hashes={loc:digest(dest/f"real_{loc}.json") for loc in LOCATIONS}
            with patch("oos_suite.DATA",dest),patch("oos_suite.ecb",side_effect=lambda _,a,b:(series(a,b,1.),"test_fx")),patch("oos_suite.weather",side_effect=lambda _,a,b:(series(a,b,2.),"test_rain")):
                old,new,meta=real_datasets(True,dest/"new")
                self.assertTrue(meta["prefix_preserved"])
                for loc in LOCATIONS:
                    self.assertEqual(hashes[loc],digest(dest/f"real_{loc}.json"))
                    self.assertEqual(new[loc]["rain"][OLD_END.isoformat()],1.)
                    self.assertEqual(new[loc]["rain"][EXT_START.isoformat()],2.)
                old2,new2,meta2=real_datasets(False,dest/"new")
                self.assertEqual(meta,meta2);self.assertEqual(new,new2)
                (dest/"new"/f"extended_{LOCATIONS[0]}.json").write_text("{}")
                with self.assertRaisesRegex(ValueError,"checksum mismatch"):
                    real_datasets(False,dest/"new")


if __name__=="__main__":unittest.main()
