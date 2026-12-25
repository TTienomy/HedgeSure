"""Weekly parametric liability + FX hedge research model; all amounts in GBP unless noted."""
import bisect
import math
import statistics as st
from datetime import date, timedelta
from .data import DATA, days
import csv

STRATEGIES = [
    ("M0", "No hedge"), ("M1", "Full static forward"),
    ("M2", "Expected liability"), ("M3", "Minimum variance"),
    ("M4", "Rolling probability"), ("M5", "Event-contingent forward"),
    ("M3B", "FX residual min variance"), ("M6", "Post-trigger forward"),
    ("M7", "FX call option"), ("M8", "Hybrid rolling + post-trigger"),
]

def quantile(vals, q):
    vals = sorted(vals)
    if not vals:
        raise ValueError("Empty sample")
    x = (len(vals)-1)*q
    i = int(x)
    return vals[i] + (vals[min(i+1, len(vals)-1)]-vals[i])*(x-i)


class Quotes:
    def __init__(self, series):
        self.series = series
        self.keys = sorted(series)
    def prior(self, when, strict=False):
        s = when.isoformat()
        i = (bisect.bisect_left if strict else bisect.bisect_right)(self.keys, s)-1
        if i < 0 or (when-date.fromisoformat(self.keys[i])).days > 7:
            raise ValueError("No recent prior quote")
        return self.keys[i], self.series[self.keys[i]]
    def next(self, when):
        i = bisect.bisect_left(self.keys, when.isoformat())
        if i >= len(self.keys) or (date.fromisoformat(self.keys[i])-when).days > 7:
            raise ValueError("No nearby settlement quote")
        return self.keys[i], self.series[self.keys[i]]


def fair_forward(spot, years, gbp_rate, foreign_rate):
    """Simple CIP proxy with hypothetical annualized rates, not an executable quote."""
    return spot*(1+gbp_rate*years)/(1+foreign_rate*years)


def weekly_windows(data, gbp_rate, eur_rate, settlement_delay_days=0, last_monday=None):
    rain = data["rain"]
    quotes = Quotes(data["gbp_per_eur"])
    result = []
    monday = date(2010, 1, 4)
    last_monday = last_monday or date(2025, 12, 22)  # legacy end unchanged
    if not isinstance(last_monday, date) or last_monday.weekday()!=0 or last_monday<monday:
        raise ValueError("last_monday must be a Monday within supported history")
    while monday <= last_monday:
        sunday = monday + timedelta(days=6)
        obs = [rain.get(d.isoformat()) for d in days(monday, sunday)]
        # Conservative assumed publication/settlement: Monday eight days after Sunday.
        target = sunday + timedelta(days=8+settlement_delay_days)
        if all(v is not None for v in obs):
            try:
                fixing_date, s0 = quotes.prior(monday, strict=True)
                end_date, stx = quotes.next(target)
                years = (target-date.fromisoformat(fixing_date)).days/365
                release=sunday+timedelta(days=7)
                # First observable market fixing after the assumed release date.
                # If the fixing is on settlement day, there is no forward tenor.
                try:
                    pd, ps=quotes.next(release)
                except ValueError:
                    pd, ps=None, None
                post_fwd=None
                if pd is not None and pd<end_date:
                    post_fwd=fair_forward(ps,(date.fromisoformat(end_date)-date.fromisoformat(pd)).days/365,gbp_rate,eur_rate)
                result.append(dict(start=monday.isoformat(), end=sunday.isoformat(),
                                   available=(sunday+timedelta(days=7)).isoformat(),
                                   quote_date=fixing_date, settlement=end_date, rainfall=sum(obs),
                                   spot_start=s0, spot_end=stx, tenor_years=years,
                                   post_quote_date=pd, post_spot=ps, post_forward=post_fwd,
                                   forward=fair_forward(s0, years, gbp_rate, eur_rate)))
            except ValueError:
                pass
        monday += timedelta(days=7)
    return result


def stats(costs, residuals, notionals, flags):
    n = len(costs)
    def tail(v):
        k = max(1, math.ceil(.05*len(v)))
        return st.mean(sorted(v, reverse=True)[:k])
    no_event = [c for c, f in zip(costs, flags) if not f]
    event = [c for c, f in zip(costs, flags) if f]
    return dict(n=n, mean=st.mean(costs), sd=st.pstdev(costs), var95=quantile(costs,.95),
                es95=tail(costs), fx_sd=st.pstdev(residuals), fx_es95=tail(residuals),
                mean_notional=st.mean(notionals), total=sum(costs),
                event_mean=st.mean(event) if event else None,
                no_event_loss_rate=(sum(x>1e-8 for x in no_event)/len(no_event)
                                    if no_event else None),
                event_count=sum(flags))


def bounded_mv(exposure, hedge_payoff, limit):
    """Minimum variance coefficient, fitted to training sample only."""
    v=st.variance(hedge_payoff)
    raw=st.covariance(exposure,hedge_payoff)/v if v>0 else 0.0
    return min(limit,max(0.0,raw)),raw


def training_vol(data, cutoff="2020-01-01"):
    """Historical daily fixing volatility; annualized sqrt(252), not implied vol."""
    series=data["gbp_per_eur"]
    vals=[series[k] for k in sorted(series) if k<cutoff]
    returns=[math.log(b/a) for a,b in zip(vals,vals[1:])]
    if len(returns)<100:
        raise ValueError("Insufficient training FX fixings for option volatility")
    return st.stdev(returns)*math.sqrt(252)


def black_call_fv(forward, strike, years, vol):
    """Black-76 call value expressed at expiry (undiscounted).
    Actual inception premium = FV discounted at domestic rate.
    No transaction or risk-neutral calibration beyond assumed lognormal model.
    """
    if years<=0 or vol<=0:
        return max(forward-strike,0.0)
    z=vol*math.sqrt(years)
    d1=(math.log(forward/strike)+.5*z*z)/z
    d2=d1-z
    cdf=lambda x: .5*math.erfc(-x/math.sqrt(2))
    return max(0.0,forward*cdf(d1)-strike*cdf(d2))


def outcome(gross,benchmark,h,strike,pnl,fee=0.,premium=0.,initial=0.,post=0.):
    cost=gross-pnl+fee+premium
    return dict(notional=h,strike=strike,hedge_pnl=pnl,fee=fee,premium=premium,
                initial_notional=initial,post_notional=post,net_cost=cost,fx_residual=cost-benchmark)


def contingent_grid(rows,payout,fee_bps,gbp_rate,markup_values=(0,10,25,50,100),reservation_values=(0,5,10,25)):
    """Holdout stress, not optimization or market quotes. Premium bps on all policies."""
    flags=[r["trigger"] for r in rows]
    benchmark=[r["liability_eur"]*r["forward"] for r in rows]
    base=sum(r["strategies"]["M0"]["net_cost"] for r in rows)
    base_sd=st.pstdev(r["strategies"]["M0"]["fx_residual"] for r in rows)
    out=[]
    for markup in sorted(set(markup_values)):
        for reserve in sorted(set(reservation_values)):
            premiums=[payout*r["spot_start"]*reserve/10000*math.exp(gbp_rate*r["tenor_years"]) for r in rows]
            res=[b*markup/10000+r["liability_eur"]*r["spot_start"]*fee_bps/10000+p
                 for b,r,p in zip(benchmark,rows,premiums)]
            costs=[b+x for b,x in zip(benchmark,res)]
            m=stats(costs,res,[r["liability_eur"] for r in rows],flags)
            out.append(dict(markup_bps=markup,reservation_bps=reserve,incremental_cost=m["total"]-base,
                            fx_sd=m["fx_sd"],fx_es95=m["fx_es95"],claims_es95=m["es95"],
                            premium_total=sum(premiums),fx_sd_reduction=1-m["fx_sd"]/base_sd if base_sd else None,
                            total=m["total"]))
    return out


def run(data, payout=10000.0, percentile=.90, gbp_rate=.04, eur_rate=.02,
        forward_fee_bps=5.0, contingent_points_bps=25.0, lookback=52,
        settlement_delay_days=0, contingent_reservation_bps=0.0, option_ratio=1.0):
    if not (0<payout<=1e8 and .5<=percentile<=.99 and -0.05<=gbp_rate<=.30
            and -.05<=eur_rate<=.30 and 0<=forward_fee_bps<=1000
            and 0<=contingent_points_bps<=2000 and isinstance(lookback,int) and 4<=lookback<=520
            and isinstance(settlement_delay_days,int) and 0<=settlement_delay_days<=7
            and 0<=contingent_reservation_bps<=1000 and 0<=option_ratio<=1):
        raise ValueError("Input outside supported range")
    windows=weekly_windows(data,gbp_rate,eur_rate,settlement_delay_days)
    train=[r for r in windows if r["start"]<"2020-01-01" and r["available"]<"2020-01-01"
           and r["settlement"]<"2020-01-01"]
    test=[r for r in windows if r["start"]>="2020-01-01"]
    if len(train)<100 or len(test)<50:
        raise ValueError("Insufficient complete training/testing weeks")
    threshold=quantile([r["rainfall"] for r in train],percentile)
    p=st.mean(r["rainfall"]>=threshold for r in train)
    xs=[r["spot_end"]-r["forward"] for r in train]
    ls=[payout*(r["rainfall"]>=threshold) for r in train]
    ys=[l*r["spot_end"] for l,r in zip(ls,train)]
    mv,raw_mv=bounded_mv(ys,xs,payout)
    # Minimize variance of FX residual including the linear per-unit fee.
    fee_adj=[x-r["spot_start"]*forward_fee_bps/10000 for x,r in zip(xs,train)]
    mv_fx,raw_mv_fx=bounded_mv([l*x for l,x in zip(ls,xs)],fee_adj,payout)
    vol=training_vol(data)
    # Physical-measure mean discounted hedge payout, excluding any dealer execution
    # fee, capital charge or risk premium. This does NOT identify market fair value.
    pv=[math.exp(-gbp_rate*r["tenor_years"]) for r in train]
    payout_pv=sum(l*x*d for l,x,d in zip(ls,xs,pv))
    strike_pv=sum(l*r["forward"]*d for l,r,d in zip(ls,train,pv))
    reserve_base=sum(payout*r["spot_start"] for r in train)
    empirical_markup=(payout_pv-reserve_base*contingent_reservation_bps/10000)/strike_pv*10000 if strike_pv else None
    empirical_reserve=(payout_pv-strike_pv*contingent_points_bps/10000)/reserve_base*10000
    rows=[]
    for r in test:
        flag=int(r["rainfall"]>=threshold)
        liability=payout*flag
        gross=liability*r["spot_end"]
        benchmark=liability*r["forward"]
        eligible=[v for v in windows if v["available"]<r["start"]][-lookback:]
        recent_p=(sum(v["rainfall"]>=threshold for v in eligible)+8*p)/(len(eligible)+8)
        result={}
        F,S,s0=r["forward"],r["spot_end"],r["spot_start"]
        fee_rate=forward_fee_bps/10000
        def regular(h):
            return outcome(gross,benchmark,h,F,h*(S-F),h*s0*fee_rate,initial=h)
        for key,h in zip(("M0","M1","M2","M3","M4","M3B"),(0.,payout,payout*p,mv,payout*recent_p,mv_fx)):
            result[key]=regular(h)
        strike=F*(1+contingent_points_bps/10000)
        reservation=payout*s0*contingent_reservation_bps/10000*math.exp(gbp_rate*r["tenor_years"])
        result["M5"]=outcome(gross,benchmark,liability,strike,liability*(S-strike),
                             liability*s0*fee_rate,reservation)
        def after_trigger(h):
            # No forward if confirmation fixing is the settlement fixing.
            return h if flag and r["post_forward"] is not None else 0.
        h2=after_trigger(liability)
        pf=r["post_forward"]
        result["M6"]=outcome(gross,benchmark,h2,pf if h2 else None,
                             h2*(S-pf) if h2 else 0.,h2*r["post_spot"]*fee_rate if h2 else 0.,post=h2)
        # Ordinary ATM-forward EUR call, pays for every policy (even no claim).
        oh=payout*option_ratio
        premium=oh*black_call_fv(F,F,r["tenor_years"],vol)
        result["M7"]=outcome(gross,benchmark,oh,F,oh*max(S-F,0),oh*s0*fee_rate,premium,initial=oh)
        # Pre-trigger rolling hedge; top up only a known residual liability.
        h1=payout*recent_p
        h2=after_trigger(max(0.,liability-h1))
        strike=(h1*F+h2*pf)/(h1+h2) if h2 else F
        result["M8"]=outcome(gross,benchmark,h1+h2,strike,h1*(S-F)+(h2*(S-pf) if h2 else 0.),
                             h1*s0*fee_rate+(h2*r["post_spot"]*fee_rate if h2 else 0.),initial=h1,post=h2)
        rows.append(dict(r,trigger=flag,liability_eur=liability,gross_gbp=gross,
                         rolling_probability=recent_p,strategies={key:result[key] for key,_ in STRATEGIES}))
    metrics=[]
    flags=[r["trigger"] for r in rows]
    for key,label in STRATEGIES:
        costs=[r["strategies"][key]["net_cost"] for r in rows]
        residuals=[r["strategies"][key]["fx_residual"] for r in rows]
        ns=[r["strategies"][key]["notional"] for r in rows]
        m=stats(costs,residuals,ns,flags)
        event_res=[v for v,f in zip(residuals,flags) if f]
        m.update(premium_total=sum(r["strategies"][key]["premium"] for r in rows),
                 fee_total=sum(r["strategies"][key]["fee"] for r in rows),
                 event_fx_sd=st.pstdev(event_res) if event_res else None,
                 post_trade_count=sum(r["strategies"][key]["post_notional"]>0 for r in rows))
        metrics.append(dict(id=key,name=label,**m))
    base=metrics[0]
    for m in metrics:
        m["fx_sd_reduction"]=1-m["fx_sd"]/base["fx_sd"] if base["fx_sd"]>0 else None
        m["incremental_cost"]=m["total"]-base["total"]
        m["fx_es_reduction"]=1-m["fx_es95"]/base["fx_es95"] if base["fx_es95"]>0 else None
    brier_fixed=st.mean((p-f)**2 for f in flags)
    brier_rolling=st.mean((r["rolling_probability"]-r["trigger"])**2 for r in rows)
    return {"version":"0.2","source":data["source"],"location":data["location"],
            "provenance":data["provenance"],"train_n":len(train),"test_n":len(test),
            "threshold_mm":threshold,"train_probability":p,"mv_notional":mv,
            "mv_fx_notional":mv_fx,"mv_raw":raw_mv,"mv_fx_raw":raw_mv_fx,
            "option_training_vol":vol,"test_probability":st.mean(flags),
            "post_trigger_windows":sum(r["post_forward"] is not None for r in rows),
            "post_trigger_claim_windows":sum(r["trigger"] and r["post_forward"] is not None for r in rows),
            "brier_fixed":brier_fixed,"brier_rolling":brier_rolling,
            "pricing_diagnostics":{"train_empirical_markup_bps":empirical_markup,
              "train_empirical_reservation_bps":empirical_reserve,
              "train_expected_discounted_dealer_payout_per_policy":payout_pv/len(train),
              "note":"Physical-sample zero expected dealer payout balance before dealer costs, not risk-neutral fair value; may be negative."},
            "parameters":dict(payout=payout,percentile=percentile,gbp_rate=gbp_rate,eur_rate=eur_rate,
                forward_fee_bps=forward_fee_bps,contingent_points_bps=contingent_points_bps,lookback=lookback,
                settlement_delay_days=settlement_delay_days,contingent_reservation_bps=contingent_reservation_bps,
                option_ratio=option_ratio),
            "metrics":metrics,"rows":rows,
            "pricing_grid":contingent_grid(rows,payout,forward_fee_bps,gbp_rate,
                markup_values=(0,10,25,50,100,contingent_points_bps),
                reservation_values=(0,5,10,25,contingent_reservation_bps)),
            "warnings":["Policy, rate, fee, publication and pricing assumptions are hypothetical; not insurer transactions.",
              "M0–M5 definitions retained at the v0.1 settings (delay=0, reservation=0). M3 uses gross variance; M3B minimizes fee-adjusted FX residual variance on training only.",
              "M4 and M8 update across policies from previously assumed released weather data, not real historical forecasts.",
              "M6/M8 post-trigger execution uses first fixing on/after assumed release, strictly before settlement; no forward if both fixing dates coincide. Delay >0 changes all strategies' settlement horizon and possibly training membership.",
              "M7 is a cash-settled ATM-forward EUR call on an unconditional notional, priced by Black-76 with training historical volatility; premium carried to expiry. No implied vol, dealer price, collateral or option exercise frictions.",
              "M5 charges conditional markup and execution fee plus any unconditional reservation premium on full insured limit (carried to settlement). 0 reservation is a scenario only, not a free market contract.",
              "Forward strike uses fixed assumed rates and simple covered-interest parity; ECB reference fixings are proxies, not executable prices. No interim collateral/variation margin or credit risk.",
              "Physical training expected payout is not fair derivative price; markup/reservation grid is holdout stress, not an optimized trading recommendation.",
              "Claims windows overlap FX settlement periods; tail statistics are descriptive, not significance tests."]}



def replay(data, gbp_rate=.04, usd_rate=.04, fee_bps=5):
    """Event-only stress replay. No inferred non-claim weeks/trigger probabilities."""
    quotes = Quotes(data["gbp_per_usd"])
    out = []
    with (DATA/"ccrif_cases.csv").open(encoding="utf-8", newline="") as f:
        for case in csv.DictReader(f):
            ref = date.fromisoformat(case["reference_date"])
            try:
                # Hypothetical 30-day pre-reference hedge, not an inferred insurance trade.
                trade_date, start = quotes.prior(ref-timedelta(days=30))
                settle_date, end = quotes.next(ref)
            except ValueError:
                continue
            years = (date.fromisoformat(settle_date)-date.fromisoformat(trade_date)).days/365
            fwd = fair_forward(start, years, gbp_rate, usd_rate)
            n = float(case["payout_usd"])
            gross = n*end
            hedged = n*fwd + n*start*fee_bps/10000
            out.append(dict(case, payout_usd=n, trade_date=trade_date, settlement_date=settle_date,
                            spot_start=start, spot_end=end, forward_proxy=fwd, gross_gbp=gross,
                            full_hedged_gbp=hedged, difference_gbp=gross-hedged))
    return {"source": data["source"], "cases": out,
            "warning": "Public payout amounts; dates may be event-end/month-end proxies, not actual payment dates. "
                       "Hypothetical UK GBP reporting entity and 30-day hedge; event-only hindsight stress, "
                       "not evidence of actual insurer FX exposure or hedge performance. "
                       "DEMO uses synthetic FX; REAL uses ECB reference cross rates."}


def settlement(claim, gbp_per_eur, depeg_pct=0., bank_pct=.8, bank_fixed=.50,
               stable_pct=.5, stable_fixed=.25, threshold=.5, stable_failed=False):
    """Assumed costs in GBP; EUR liability contract unchanged. No actual money/token movement."""
    if not (0<=claim<=1e8 and .001<=gbp_per_eur<=100 and 0<=depeg_pct<=99
            and 0<=bank_pct<=100 and 0<=stable_pct<=100 and bank_fixed>=0
            and stable_fixed>=0 and 0<=threshold<=100):
        raise ValueError("Settlement input out of range")
    gross = claim*gbp_per_eur
    # Model assumes GBP-token acquired at par, redeeming at (1-depeg) of par.
    bank_fee = gross*bank_pct/100+bank_fixed if gross else 0
    stable_fee = (gross*stable_pct/100+stable_fixed + gross*depeg_pct/(100-depeg_pct)) if gross else 0
    allowed = not stable_failed and depeg_pct <= threshold
    rail = "No payout" if not gross else ("Stablecoin (simulated)" if allowed and stable_fee<bank_fee else "Fiat fallback")
    return dict(claim_eur=claim, gross_gbp=gross, bank_cost=bank_fee, stable_cost=stable_fee,
                chosen=rail, total_gbp=gross+(stable_fee if rail.startswith("Stablecoin") else bank_fee),
                stable_allowed=allowed, warning="Assumed GBP-token redemption loss and illustrative fees; "
                "no on-chain execution, liquidity, FX quote or actual timing measured.")
