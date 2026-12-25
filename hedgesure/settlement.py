"""v0.6 settlement experiment. Hard capped GBP credit, claim/margin queue,
pre-agreed claims support, and auditable as-of receipt routing.

This is a conditional cashflow feasibility test, not insurer solvency,
a dealer CSA, or an actual blockchain payment system.
"""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from math import isfinite
from .data import load, days
from .portfolio import build_book, validate_book, shared_fx
from .decision import run_decision, DEFAULT_LOCATIONS
from .engine import Quotes, fair_forward
from .treasury import business_posting
from .rolling import rolling_estimate
from .sponsor import SponsorFacility

EPS=1e-8
MODELS=[("S0","Bank only"),("S1","All USD receipts via stablecoin"),("S2","Cost-aware USD routing"),("S3","Feasibility-first USD routing")]
RESEARCH_MODELS=MODELS+[("S4","Rolling known-cash routing")]
RISK_MODELS=RESEARCH_MODELS+[("S5","Buffered stress-aware rolling routing")]
SPONSOR_POLICIES=("cash_only_daily","strict_due")
DEFAULT_SETTLEMENT=dict(opening_cash_gbp=1000.,weekly_allowance_gbp=30.,support_ratio=1.,
    credit_limit_gbp=4000.,borrowing_rate=.08,commitment_rate=.01,capital_rate=.06,
    late_claim_rate=.30,initial_margin_rate=.02,variation_margin=True,
    bank_receipt_lag=1,bank_fee_bps=0.,stablecoin_fee_bps=10.,
    haircut_probability=0.,haircut_severity_bps=100.,haircut_seed=20261225)

def terms(config=None):
    if config is not None and not isinstance(config,dict):raise ValueError("Settlement terms must be an object")
    t=dict(DEFAULT_SETTLEMENT,**(config or {}))
    if set(t)!=set(DEFAULT_SETTLEMENT):raise ValueError("Unknown settlement term")
    for key,val in t.items():
        if key=="variation_margin":
            if type(val) is not bool:raise ValueError("variation margin must be boolean")
        elif type(val) not in (float,int) or not isfinite(val) or val<0:
            raise ValueError("Invalid nonnegative settlement term: "+key)
    for k in ("bank_receipt_lag","haircut_seed"):
        if type(t[k]) is not int:raise ValueError(k+" must be integer")
    if t["bank_receipt_lag"]>5:raise ValueError("Bank lag must be 0–5 business days")
    for k in ("support_ratio","borrowing_rate","commitment_rate","capital_rate","late_claim_rate","initial_margin_rate","haircut_probability"):
        if t[k]>1:raise ValueError(k+" must be in [0,1]")
    if t["stablecoin_fee_bps"]+t["haircut_severity_bps"]>10000 or t["bank_fee_bps"]>10000:
        raise ValueError("Rail charge must not exceed receipt principal")
    return t

def prepare(decision_config=None,datasets=None):
    if decision_config is not None and not isinstance(decision_config,dict):raise ValueError("Decision must be an object")
    args=dict(receipt_delay_days=7,matched_receipt_share=.5)
    args.update(decision_config or {})
    allowed={"source","locations","book","payout","percentile","lookback","gbp_rate","eur_rate","usd_rate",
             "settlement_delay_days","forward_fee_bps","ticket_fee_gbp","receivable_ratio","receipt_delay_days",
             "matched_receipt_share","risk_tolerance_gbp","vol_lookback","evaluation_start","evaluation_end"}
    if not set(args)<=allowed:raise ValueError("Unknown decision input")
    source=args.get("source","demo")
    book=validate_book(args.get("book") or build_book(args.get("locations",DEFAULT_LOCATIONS),args.get("payout",10000.)))
    locs={p["location"] for p in book}
    if datasets is None:datasets={l:load(source,l) for l in locs}
    r=run_decision(**args,datasets=datasets)
    demo_end=(date.fromisoformat(max(max(datasets[l]["rain"]) for l in locs))
              if args.get("evaluation_end") is not None and source=="demo" else None)
    fx=shared_fx({l:datasets[l] for l in locs},source,demo_end=demo_end)
    ev=defaultdict(list);receipts=defaultdict(list);trades=[];budgets=defaultdict(int)
    support=defaultdict(list);last=[]
    def add(d,category,amount,cohort,currency,ident):
        if abs(amount)>EPS:ev[d].append(dict(category=category,amount=amount,cohort=cohort,currency=currency,id=ident))
    for w in r["rows"]:
        cohort=w["start"]
        budgets[min(date.fromisoformat(b["quote_date"]) for b in w["buckets"])]+=1
        for b in w["buckets"]:
            c=b["currency"];d=date.fromisoformat(b["settlement"]);late=date.fromisoformat(b["receipt_settlement"])
            ident=f"{cohort}:{c}";last.extend([d,late])
            # Claim date native funding commitment is sized to confirmed NET
            # underwriting obligation. No use of future receipt FX fixing.
            claim_spot=fx[c][d.isoformat()]
            net_native=b["claims_native"]-b["matched_receipt_native"]-b["delayed_receipt_native"]
            net=net_native*claim_spot
            support[d if net>=0 else late].append(dict(id=ident,cohort=cohort,currency=c,net=net))
            add(d,"claim",-b["gross_claim_gbp"],cohort,c,ident+":claim")
            for label,due,amt in [("matched",d,b["total_receipt_gbp"]-b["delayed_receipt_gbp"]),
                                  ("delayed",late,b["delayed_receipt_gbp"])]:
                if amt>EPS:receipts[due].append(dict(id=ident+":"+label,cohort=cohort,currency=c,amount=amt))
            for i,leg in enumerate(b["results"]["D9"]["legs"]):
                tid=ident+f":hedge:{i}";q=date.fromisoformat(leg["quote_date"]);s=date.fromisoformat(leg["settlement"])
                add(q,"execution_fee",-leg["variable_fee"]-leg["ticket_fee"],cohort,c,tid+":fee")
                add(s,"forward_pnl",leg["hedge_pnl"],cohort,c,tid+":pnl")
                trades.append(dict(leg,id=tid,cohort=cohort))
                last.append(s)
    start=min(budgets)
    # Common final date across every permitted bank lag, every policy.
    end=business_posting(max(last),5)+timedelta(days=7)
    decision_cost=next(m for m in r["metrics"] if m["id"]=="D9")["total"]
    contractual_cost=-sum(e["amount"] for a in ev.values() for e in a)-sum(e["amount"] for a in receipts.values() for e in a)
    if abs(contractual_cost-decision_cost)>1e-5:raise RuntimeError("Decision ledger fails reconciliation")
    return dict(r=r,fx=fx,events=ev,receipts=receipts,trades=trades,budgets=budgets,support=support,
                start=start,end=end,decision_cost=decision_cost)

def margin_schedule(prepared, cfg):
    """Per-trade contractual targets, as-of prior daily fixing. Actual cash
    posted is separately tracked. Do not release collateral never posted."""
    quotes={c:Quotes(s) for c,s in prepared["fx"].items()}
    params=prepared["r"]["parameters"]
    opens=defaultdict(list);active={};schedule={}
    for t in prepared["trades"]:opens[date.fromisoformat(t["quote_date"])].append(t)
    for d in days(prepared["start"],prepared["end"]):
        for t in opens.get(d,[]):active[t["id"]]=t
        targets={}
        for tid,t in list(active.items()):
            s=date.fromisoformat(t["settlement"]);q=date.fromisoformat(t["quote_date"])
            if d>=s:
                targets[tid]=0.;del active[tid];continue
            im=cfg["initial_margin_rate"]*t["gbp_turnover"];vm=0.
            if cfg["variation_margin"] and d>q:
                mark,spot=quotes[t["currency"]].prior(d,strict=True)
                foreign=params["eur_rate"] if t["currency"]=="EUR" else params["usd_rate"]
                fwd=fair_forward(spot,(s-date.fromisoformat(mark)).days/365,params["gbp_rate"],foreign)
                vm=max(0.,-t["signed_notional"]*(fwd-t["strike"]))
            targets[tid]=im+vm
        schedule[d]=targets
    return schedule

def routing_estimate(balance,claim_due,total_due,receipt,lag_days,cfg):
    """Only current-day due obligations, opening/current cash and today's
    known receipts. Constant-balance approximation over bank posting delay,
    not a forecast of future claims, actual haircut draw or future credits."""
    amount=receipt
    bank_fee=amount*cfg["bank_fee_bps"]/10000
    stable_fee=amount*cfg["stablecoin_fee_bps"]/10000
    expected_haircut=amount*cfg["haircut_probability"]*cfg["haircut_severity_bps"]/10000
    net=max(0.,amount-stable_fee-expected_haircut)
    limit=cfg["credit_limit_gbp"]
    def projected(cash):
        arrears=max(0.,claim_due-max(0.,cash+limit))
        debt=min(limit,max(0.,total_due-cash))
        shortfall=max(0.,total_due-max(0.,cash+limit))
        return debt,arrears,shortfall
    # Zero bank delay: compare actual same-day net amounts only, but adaptive
    # retains the bank by construction in the zero-lag control experiment.
    debt0,late0,gap0=projected(balance)
    debt1,late1,gap1=projected(balance+net)
    interest=(debt0-debt1)*cfg["borrowing_rate"]*lag_days/365
    delay=(late0-late1)*cfg["late_claim_rate"]*lag_days/365
    extra=stable_fee+expected_haircut-bank_fee
    benefit=interest+delay-extra
    return dict(estimated_interest_saving_gbp=interest,estimated_claim_delay_saving_gbp=delay,
        estimated_extra_rail_cost_gbp=extra,estimated_net_benefit_gbp=benefit,
        projected_claim_shortfall_bank_gbp=late0,projected_claim_shortfall_stable_gbp=late1,
        projected_total_shortfall_bank_gbp=gap0,projected_total_shortfall_stable_gbp=gap1,
        choose_stable=lag_days>0 and benefit>EPS,
        choose_stable_feasibility=lag_days>0 and (gap0-gap1>EPS or benefit>EPS))

def haircut_draw(receipt_id,cfg):
    # Preassigned reproducible independent pseudo-random receipt shock; same
    # receipt gets the same shock across policies, unrelated to chosen route.
    key=f'{cfg["haircut_seed"]}|{receipt_id}'.encode()
    u=int.from_bytes(sha256(key).digest()[:8],"big")/2**64
    return cfg["haircut_severity_bps"] if u<cfg["haircut_probability"] else 0.

def replay(prepared,cfg,model,margin=None,include_details=True,*,sponsor_policy="cash_only_daily",price=None,
           sponsor_cap_gbp=None,sponsor_tenor_days=0,sponsor_commitment_rate=0.,
           risk_buffer_gbp=250.,risk_floor_bps=100.):
    if model not in dict(RISK_MODELS):raise ValueError("Unknown route policy")
    if model=="S5":
        if price is None or not price.lows:raise ValueError("S5 requires historical USDC close and daily low data")
        if not isfinite(risk_buffer_gbp) or risk_buffer_gbp<0 or not isfinite(risk_floor_bps) or not 0<=risk_floor_bps<=10000:
            raise ValueError("Risk buffer and floor must be nonnegative finite; floor <= 10000 bps")
    if sponsor_policy not in (*SPONSOR_POLICIES,"bounded"):raise ValueError("Unknown sponsor policy")
    facility=SponsorFacility(sponsor_cap_gbp,sponsor_tenor_days,sponsor_commitment_rate) if sponsor_policy=="bounded" else None
    if facility is None and (sponsor_cap_gbp is not None or sponsor_tenor_days!=0 or sponsor_commitment_rate!=0):
        raise ValueError("Sponsor facility terms require bounded policy")
    if price is not None:
        price.validate(prepared)
        if cfg["haircut_probability"]!=0:raise ValueError("Historical and random haircut modes are mutually exclusive")
    if margin is None:margin=margin_schedule(prepared,cfg)
    limit=cfg["credit_limit_gbp"];balance=0.;paid_collateral={};pending=[];bank=defaultdict(list)
    daily=[];ledger=[];route=[];totals=defaultdict(float);deferred_return=0.
    fx_missed_days=0;claim_missed_days=0;all_missed_days=0;claim_delayed_batches=0;claim_due_total=0.;claim_late_initial=0.
    usd_receipts=0;stable_count=0;stable_volume=0.;bank_volume=0.
    warmup_usd_receipts=0;warmup_usd_volume=0.;eligible_usd_receipts=0;eligible_usd_volume=0.
    max_credit=0.;max_claim_arrears=0.;max_margin_shortfall=0.;max_total_shortfall=0.;days_at_limit=0
    peak_margin_required=0.;peak_margin_posted=0.;daily_count=0
    max_deferred_return=0.;sponsor_missed_days=0
    peak_joint_usage=0.;sponsor_cap_breach_days=0;max_voluntary=0.
    cash_sum=0.;due_sum=0.;paid_sum=0.
    start=prepared["start"];end=prepared["end"]
    def available():return max(0.,balance+limit)
    for d in days(start,end):
        daily_count+=1;ds=d.isoformat();opening=balance;new_claims=[];claim_paid_today=0.
        def cash(category,amount,ident="",cohort="",currency="GBP",due="",note=""):
            nonlocal balance,cash_sum
            balance+=amount;cash_sum+=amount
            if include_details:ledger.append(dict(date=ds,category=category,cash_delta_gbp=amount,reference=ident,cohort=cohort,currency=currency,contractual_date=due,note=note))
        def obligation(category,amount,ident,cohort="",currency="GBP"):
            nonlocal due_sum,claim_due_total
            if amount<=EPS:return
            p=dict(category=category,remaining=amount,due=ds,id=ident,cohort=cohort,currency=currency)
            pending.append(p);due_sum+=amount
            if category=="claim":new_claims.append(p);claim_due_total+=amount
            if include_details:ledger.append(dict(date=ds,category="due_"+category,cash_delta_gbp=0.,reference=ident,cohort=cohort,currency=currency,contractual_date=ds,note="Obligation scheduled",obligation_gbp=amount))
        def settle(categories):
            nonlocal paid_sum,claim_paid_today,deferred_return
            # FIFO within explicit priority group. Partial GBP payments allowed.
            for cat in categories:
                for p in pending:
                    if p["category"]!=cat or p["remaining"]<=EPS:continue
                    amount=min(p["remaining"],available())
                    if amount<=EPS:continue
                    p["remaining"]-=amount;paid_sum+=amount
                    if cat=="claim":claim_paid_today+=amount
                    if cat=="sponsor_return":
                        deferred_return-=amount;totals["returned"]+=amount
                    cash("paid_"+cat,-amount,p["id"],p["cohort"],p["currency"],p["due"])
            pending[:]=[p for p in pending if p["remaining"]>EPS]
        if d==start:
            cash("opening_capital",cfg["opening_cash_gbp"]);totals["opening"]+=cfg["opening_cash_gbp"]
        allowance=prepared["budgets"].get(d,0)*cfg["weekly_allowance_gbp"]
        if allowance:
            cash("operating_allowance",allowance);totals["allowance"]+=allowance
        for e in prepared["support"].get(d,[]):
            net=e["net"]
            if net>EPS:
                funded=net*cfg["support_ratio"];totals["target_support"]+=net;totals["support"]+=funded
                if funded:cash("claims_capital_support",funded,e["id"],e["cohort"],e["currency"],ds)
            elif net<-EPS:
                deferred_return-=net;totals["scheduled_return"]-=net
                if sponsor_policy=="strict_due":obligation("sponsor_return",-net,e["id"],e["cohort"],e["currency"])
                if facility is not None:facility.add(d,e,-net)
                if include_details:ledger.append(dict(date=ds,category="capital_return_scheduled",cash_delta_gbp=0.,reference=e["id"],cohort=e["cohort"],currency=e["currency"],contractual_date=ds,note=sponsor_policy,obligation_gbp=-net))
        if facility is not None:
            for b in facility.promote(d):
                obligation("sponsor_return",b["remaining"],b["id"],b["cohort"],b["currency"])
                if include_details:ledger.append(dict(date=ds,category="sponsor_return_promoted",cash_delta_gbp=0.,reference=b["id"],cohort=b["cohort"],currency=b["currency"],contractual_date=ds,note=b["reason"],obligation_gbp=b["remaining"],original_booking=b["booked"].isoformat()))
        for e in prepared["events"].get(d,[]):
            if e["amount"]>0:cash(e["category"],e["amount"],e["id"],e["cohort"],e["currency"],ds)
            else:obligation(e["category"],-e["amount"],e["id"],e["cohort"],e["currency"])
        # Only previously posted margin may be released. Cancel stale unmet
        # target on reduction/maturity rather than release phantom cash.
        targets=margin[d]
        for tid,old in list(paid_collateral.items()):
            target=targets.get(tid,0.)
            release=max(0.,old-target)
            if release>EPS:cash("margin_release",release,tid);old-=release
            if old>EPS:paid_collateral[tid]=old
            else:paid_collateral.pop(tid,None)
        def margin_gap():return sum(max(0.,v-paid_collateral.get(k,0.)) for k,v in targets.items())
        def post_receipt(e,rail,fee,haircut):
            # Fee/haircut deducted from same-day gross receipt. No overdraft
            # grant in order to pay rail costs; charges cannot exceed amount.
            cash("receipt_"+rail,e["amount"],e["id"],e["cohort"],e["currency"],e["due"])
            if fee>EPS:cash("rail_fee_"+rail,-fee,e["id"],e["cohort"],e["currency"],e["due"])
            if haircut>EPS:cash("rail_haircut",-haircut,e["id"],e["cohort"],e["currency"],e["due"])
            totals["rail_fee"]+=fee;totals["haircut"]+=haircut;totals["receipt_gross"]+=e["amount"]
        for e in bank.pop(d,[]):post_receipt(e,"bank",e["amount"]*cfg["bank_fee_bps"]/10000,0.)
        # All same-day bank receipts with zero lag are known before routing;
        # otherwise today's EUR and chosen-bank USD post at a future date.
        todays=sorted(prepared["receipts"].get(d,[]),key=lambda x:(x["currency"],x["id"]))
        for e0 in todays:
            e=dict(e0,due=ds)
            amount=e["amount"];is_usd=e["currency"]=="USD";usd_receipts+=int(is_usd)
            post=business_posting(d,cfg["bank_receipt_lag"]);lag=(post-d).days
            claim_due=sum(p["remaining"] for p in pending if p["category"]=="claim")
            total_due=sum(p["remaining"] for p in pending)+margin_gap()
            if facility is not None:total_due+=facility.cap*facility.fee/365
            # Current-day observation only. No projected future FX/weather or
            # realized haircut; actual haircut drawn AFTER rail decision.
            decision_balance=balance
            decision_cfg=cfg
            price_ready=price is None or price.eligible(d)
            if is_usd:
                if price_ready:eligible_usd_receipts+=1;eligible_usd_volume+=amount
                else:warmup_usd_receipts+=1;warmup_usd_volume+=amount
            expected_bps=cfg["haircut_probability"]*cfg["haircut_severity_bps"]
            if is_usd and price is not None and price_ready:
                expected_bps=price.expected(d,cfg["stablecoin_fee_bps"])
                decision_cfg=dict(cfg,haircut_probability=1.,haircut_severity_bps=expected_bps)
            estimate=routing_estimate(decision_balance,claim_due,total_due,amount,lag,decision_cfg) if is_usd and price_ready else {}
            if is_usd and price_ready and model=="S4":
                estimate.update(rolling_estimate(d,post,decision_balance,claim_due,total_due,amount,bank,cfg,expected_bps))
            if is_usd and price_ready and model=="S5":
                # Stress-value estimate + headroom reserve only in decision;
                # actual credit line and realized venue valuation unchanged.
                stress_bps=min(10000-cfg["stablecoin_fee_bps"],max(expected_bps,price.stress_prior(d,cfg["stablecoin_fee_bps"]),risk_floor_bps))
                effective_limit=max(0.,limit-risk_buffer_gbp)
                estimate.update(rolling_estimate(d,post,decision_balance,claim_due,total_due,amount,bank,
                    cfg,stress_bps,forecast_limit=effective_limit))
                estimate.update(stress_haircut_bps=stress_bps,forecast_effective_credit_limit_gbp=effective_limit,risk_buffer_gbp=risk_buffer_gbp)
            stable=is_usd and price_ready and (model=="S1" or (model=="S2" and estimate["choose_stable"]) or
                               (model=="S3" and estimate["choose_stable_feasibility"]) or
                               (model in ("S4","S5") and estimate["choose_stable_rolling"]))
            if stable:
                stable_count+=1;stable_volume+=amount
                shock=price.realized(d,cfg["stablecoin_fee_bps"]) if price is not None else haircut_draw(e["id"],cfg)
                post_receipt(e,"stablecoin",amount*cfg["stablecoin_fee_bps"]/10000,amount*shock/10000)
                actual_post=ds
            else:
                shock=0.;bank_volume+=amount
                if post==d:post_receipt(e,"bank",amount*cfg["bank_fee_bps"]/10000,0.)
                else:bank[post].append(e)
                actual_post=post.isoformat()
            if is_usd and include_details:route.append(dict(date=ds,receipt_id=e["id"],cohort=e["cohort"],amount_gbp=amount,
                selected_rail="stablecoin" if stable else "bank",posting_date=actual_post,bank_posting_date=post.isoformat(),
                bank_delay_calendar_days=lag,observed_balance_before_routing_gbp=decision_balance,
                claim_due_at_decision_gbp=claim_due,total_due_at_decision_gbp=total_due,
                realized_haircut_bps=shock,expected_haircut_bps=expected_bps if price_ready else None,price_eligible=price_ready,
                routing_reason="bank_only_price_warmup" if not price_ready else "normal_policy",
                market_close_ex_post=price.prices.get(d) if price else None,market_low_ex_post=price.lows.get(d) if price else None,**estimate))
        # Claims first, then contractual forward losses/fees, then margin.
        # This is a modeled priority rule, not a legal/CSA ranking.
        settle(("claim","forward_pnl","execution_fee"))
        for tid,target in sorted(targets.items()):
            amount=min(max(0.,target-paid_collateral.get(tid,0.)),available())
            if amount>EPS:
                cash("margin_post",-amount,tid);paid_collateral[tid]=paid_collateral.get(tid,0.)+amount
        settle(("financing",))
        # Financing cash charges accrue daily and also obey the hard cap.
        drawn=max(0.,-balance)
        interest=drawn*cfg["borrowing_rate"]/365
        commitment=limit*cfg["commitment_rate"]/365
        sponsor_fee=facility.cap*facility.fee/365 if facility is not None else 0.
        totals["interest"]+=interest;totals["commitment"]+=commitment;totals["sponsor_commitment"]+=sponsor_fee
        obligation("financing",interest+commitment+sponsor_fee,ds+":facility")
        settle(("financing",))
        if sponsor_policy in ("strict_due","bounded"):settle(("sponsor_return",))
        # Voluntary sponsor distributions do not consume committed credit
        # or compete with compulsory payments; unreturned equity identifiable.
        claim_arrears=sum(p["remaining"] for p in pending if p["category"]=="claim")
        hedge_arrears=sum(p["remaining"] for p in pending if p["category"] in ("forward_pnl","execution_fee"))
        financing_arrears=sum(p["remaining"] for p in pending if p["category"]=="financing")
        margin_shortfall=margin_gap()
        queue=sum(p["remaining"] for p in pending)
        if sponsor_policy in ("cash_only_daily","bounded") and queue<=EPS and margin_shortfall<=EPS:
            voluntary=facility.outstanding if facility is not None else deferred_return
            sweep=min(voluntary,max(0.,balance-cfg["opening_cash_gbp"]))
            if sweep>EPS:
                deferred_return-=sweep;totals["returned"]+=sweep;cash("capital_return",-sweep)
                if facility is not None:facility.sweep(sweep)
        sponsor_arrears=sum(p["remaining"] for p in pending if p["category"]=="sponsor_return")
        voluntary_balance=facility.outstanding if facility is not None else (deferred_return if sponsor_policy=="cash_only_daily" else 0.)
        if facility is not None:
            if abs(voluntary_balance+sponsor_arrears-deferred_return)>1e-4:raise RuntimeError("Sponsor facility reconciliation failure")
            if voluntary_balance>facility.cap+1e-5:raise RuntimeError("Optional sponsor facility exceeded")
            sponsor_cap_breach_days+=int(deferred_return>facility.cap+EPS)
        max_voluntary=max(max_voluntary,voluntary_balance)
        if sponsor_policy=="strict_due" and abs(sponsor_arrears-deferred_return)>1e-4:
            raise RuntimeError("Sponsor return queue reconciliation failure")
        sponsor_missed_days+=int(sponsor_arrears>EPS)
        max_deferred_return=max(max_deferred_return,deferred_return)
        totals["deferred_return_amount_days"]+=deferred_return
        # Noncash economic charges, not extra payment debits or new claims.
        delay_cost=claim_arrears*cfg["late_claim_rate"]/365
        capital_cost=(cfg["opening_cash_gbp"]+deferred_return)*cfg["capital_rate"]/365
        totals["delay_cost"]+=delay_cost;totals["capital_cost"]+=capital_cost
        totals["claim_amount_days"]+=claim_arrears;totals["margin_amount_days"]+=margin_shortfall
        totals["hedge_amount_days"]+=hedge_arrears;totals["financing_amount_days"]+=financing_arrears
        new_overdue=sum(p["remaining"] for p in new_claims if p["remaining"]>EPS)
        claim_late_initial+=new_overdue
        claim_delayed_batches+=sum(p["remaining"]>EPS for p in new_claims)
        credit=max(0.,-balance);peak_joint_usage=max(peak_joint_usage,credit+deferred_return);posted=sum(paid_collateral.values());target=sum(targets.values())
        shortfall=queue+margin_shortfall
        claim_missed_days+=int(claim_arrears>EPS);fx_missed_days+=int(hedge_arrears+margin_shortfall>EPS)
        all_missed_days+=int(shortfall>EPS);days_at_limit+=int(limit>EPS and credit>=limit-EPS)
        max_credit=max(max_credit,credit);max_claim_arrears=max(max_claim_arrears,claim_arrears)
        max_margin_shortfall=max(max_margin_shortfall,margin_shortfall);max_total_shortfall=max(max_total_shortfall,shortfall)
        peak_margin_required=max(peak_margin_required,target);peak_margin_posted=max(peak_margin_posted,posted)
        if balance < -limit-1e-5:raise RuntimeError("Hard credit limit exceeded")
        if abs(due_sum-paid_sum-queue)>1e-4:raise RuntimeError("Obligation reconciliation failure")
        if abs(cash_sum-balance)>1e-5:raise RuntimeError("Cash reconciliation failure")
        if include_details:daily.append(dict(date=ds,opening_balance_gbp=opening,closing_balance_gbp=balance,
            drawn_credit_gbp=credit,available_credit_gbp=max(0.,limit-credit),closing_cash_gbp=max(0.,balance),
            claim_paid_gbp=claim_paid_today,new_claim_overdue_gbp=new_overdue,claim_arrears_gbp=claim_arrears,
            hedge_arrears_gbp=hedge_arrears,financing_arrears_gbp=financing_arrears,
            required_margin_gbp=target,posted_margin_gbp=posted,margin_shortfall_gbp=margin_shortfall,
            total_shortfall_gbp=shortfall,deferred_capital_return_gbp=deferred_return,sponsor_return_arrears_gbp=sponsor_arrears,
            borrowing_interest_gbp=interest,commitment_fee_gbp=commitment,sponsor_commitment_fee_gbp=sponsor_fee,claim_delay_cost_gbp=delay_cost,capital_cost_gbp=capital_cost,
            optional_sponsor_balance_gbp=voluntary_balance,joint_funding_usage_gbp=credit+deferred_return))
    if bank or paid_collateral:raise RuntimeError("Incomplete receipt or margin coverage")
    gross=sum(e["amount"] for rows in prepared["receipts"].values() for e in rows)
    if abs(totals["receipt_gross"]-gross)>1e-5:raise RuntimeError("Receipt reconciliation failure")
    if abs(totals["returned"]+deferred_return-totals["scheduled_return"])>1e-5:raise RuntimeError("Capital return reconciliation failure")
    decision=prepared["decision_cost"]
    cost=decision+totals["rail_fee"]+totals["haircut"]+totals["interest"]+totals["commitment"]+totals["sponsor_commitment"]+totals["capital_cost"]+totals["delay_cost"]
    # Economic cost includes accrued contractual obligations (whether paid or
    # unpaid). An unpaid claim is NOT a saving. Funding transfers are not profit.
    structural_gap=decision-totals["support"]-totals["allowance"]+totals["scheduled_return"]
    full_cycle=all_missed_days==0 and structural_gap<=EPS and deferred_return<=EPS and balance>=-EPS
    result=dict(id=model,name=dict(RISK_MODELS)[model],cohorts=prepared["r"]["test_n"],days=daily_count,
        decision_cost_gbp=decision,total_economic_cost_gbp=cost,rail_fees_gbp=totals["rail_fee"],
        realized_haircut_loss_gbp=totals["haircut"],borrowing_interest_gbp=totals["interest"],commitment_fees_gbp=totals["commitment"],
        capital_cost_gbp=totals["capital_cost"],claim_delay_cost_gbp=totals["delay_cost"],
        sponsor_support_gbp=totals["support"],unfunded_support_target_gbp=totals["target_support"]-totals["support"],
        operating_allowance_gbp=totals["allowance"],scheduled_capital_return_gbp=totals["scheduled_return"],
        actual_capital_return_gbp=totals["returned"],ending_deferred_capital_return_gbp=deferred_return,
        sponsor_policy=sponsor_policy,days_sponsor_return_arrears=sponsor_missed_days,
        sponsor_cap_gbp=facility.cap if facility is not None else None,
        sponsor_tenor_days=facility.tenor if facility is not None else None,
        sponsor_commitment_rate=facility.fee if facility is not None else None,
        sponsor_commitment_fee_gbp=totals["sponsor_commitment"],
        combined_committed_capacity_gbp=limit+facility.cap if facility is not None else None,
        peak_joint_funding_usage_gbp=peak_joint_usage,peak_optional_sponsor_balance_gbp=max_voluntary,
        days_total_sponsor_balance_above_cap=sponsor_cap_breach_days,
        peak_deferred_capital_return_gbp=max_deferred_return,deferred_sponsor_amount_days_gbp=totals["deferred_return_amount_days"],
        ending_sponsor_return_arrears_gbp=sponsor_arrears,
        structural_gap_before_financing_gbp=structural_gap,
        structurally_funded_before_financing=structural_gap<=EPS,full_cycle_feasible=full_cycle,
        peak_drawn_credit_gbp=max_credit,days_at_credit_limit=days_at_limit,peak_total_shortfall_gbp=max_total_shortfall,
        ending_drawn_credit_gbp=max(0.,-balance),ending_cash_gbp=max(0.,balance),
        peak_required_margin_gbp=peak_margin_required,peak_posted_margin_gbp=peak_margin_posted,
        peak_margin_shortfall_gbp=max_margin_shortfall,margin_shortfall_amount_days_gbp=totals["margin_amount_days"],
        hedge_arrears_amount_days_gbp=totals["hedge_amount_days"],financing_arrears_amount_days_gbp=totals["financing_amount_days"],
        days_hedge_or_margin_shortfall=fx_missed_days,days_claim_arrears=claim_missed_days,days_any_shortfall=all_missed_days,
        peak_claim_arrears_gbp=max_claim_arrears,ending_claim_arrears_gbp=claim_arrears,ending_hedge_arrears_gbp=hedge_arrears,
        ending_financing_arrears_gbp=financing_arrears,ending_total_shortfall_gbp=shortfall,
        claim_due_gbp=claim_due_total,claim_delayed_gbp=claim_late_initial,claim_delayed_buckets=claim_delayed_batches,
        claim_amount_days_gbp=totals["claim_amount_days"],claim_on_time_amount_share=1-claim_late_initial/claim_due_total if claim_due_total else None,
        receipts_gross_gbp=gross,usd_receipt_count=usd_receipts,depeg_warmup_usd_receipt_count=warmup_usd_receipts,
        depeg_warmup_usd_volume_gbp=warmup_usd_volume,depeg_eligible_usd_receipt_count=eligible_usd_receipts,
        depeg_eligible_usd_volume_gbp=eligible_usd_volume,stablecoin_count=stable_count,stablecoin_volume_gbp=stable_volume,
        bank_volume_gbp=bank_volume,feasible_all_contracts=all_missed_days==0,feasible_claims_and_hedges=claim_missed_days==0 and fx_missed_days==0)
    return result,daily,ledger,route

def compare(metrics):
    by={m["id"]:m for m in metrics};res=[]
    for a,b in (("S0","S1"),("S0","S2"),("S0","S3"),("S1","S2"),("S2","S3")):
        x,y=by[a],by[b]
        saving=x["total_economic_cost_gbp"]-y["total_economic_cost_gbp"]
        improved_claim=x["claim_amount_days_gbp"]-y["claim_amount_days_gbp"]
        improved_hedge=x["margin_shortfall_amount_days_gbp"]-y["margin_shortfall_amount_days_gbp"]
        hedge_pay_saving=x["hedge_arrears_amount_days_gbp"]-y["hedge_arrears_amount_days_gbp"]
        financing_saving=x["financing_arrears_amount_days_gbp"]-y["financing_arrears_amount_days_gbp"]
        res.append(dict(benchmark=a,candidate=b,economic_saving_gbp=saving,
            claim_delay_days_avoided=x["days_claim_arrears"]-y["days_claim_arrears"],
            claim_amount_days_reduction_gbp=improved_claim,claim_delay_principal_reduction_gbp=x["claim_delayed_gbp"]-y["claim_delayed_gbp"],
            total_shortfall_peak_reduction_gbp=x["peak_total_shortfall_gbp"]-y["peak_total_shortfall_gbp"],
            hedge_margin_days_avoided=x["days_hedge_or_margin_shortfall"]-y["days_hedge_or_margin_shortfall"],
            margin_amount_days_reduction_gbp=improved_hedge,hedge_arrears_amount_days_reduction_gbp=hedge_pay_saving,
            financing_arrears_amount_days_reduction_gbp=financing_saving,interest_saving_gbp=x["borrowing_interest_gbp"]-y["borrowing_interest_gbp"],
            claim_delay_cost_saving_gbp=x["claim_delay_cost_gbp"]-y["claim_delay_cost_gbp"],
            capital_cost_saving_gbp=x["capital_cost_gbp"]-y["capital_cost_gbp"],
            extra_rail_and_haircut_gbp=y["rail_fees_gbp"]+y["realized_haircut_loss_gbp"]-x["rail_fees_gbp"]-x["realized_haircut_loss_gbp"],
            benchmark_feasible=x["feasible_all_contracts"],candidate_feasible=y["feasible_all_contracts"],
            benchmark_full_cycle=x["full_cycle_feasible"],candidate_full_cycle=y["full_cycle_feasible"],
            feasible_and_cheaper=y["feasible_all_contracts"] and saving>EPS,
            lower_cost_and_no_worse_shortfall=(saving>EPS and improved_claim>=-EPS and improved_hedge>=-EPS and hedge_pay_saving>=-EPS and financing_saving>=-EPS and
                    y["ending_total_shortfall_gbp"]<=x["ending_total_shortfall_gbp"]+EPS and
                    y["days_any_shortfall"]<=x["days_any_shortfall"] and y["days_hedge_or_margin_shortfall"]<=x["days_hedge_or_margin_shortfall"])))
    return res

def run_settlement(decision_config=None,settlement_config=None,datasets=None,prepared=None,include_details=True):
    cfg=terms(settlement_config)
    p=prepared if prepared is not None else prepare(decision_config,datasets)
    r=p["r"];margin=margin_schedule(p,cfg);metrics=[];all_daily=[];all_ledger=[];all_route=[]
    for model,_ in MODELS:
        m,d,l,a=replay(p,cfg,model,margin,include_details)
        metrics.append(m);all_daily.extend(dict(strategy=model,**x) for x in d)
        all_ledger.extend(dict(strategy=model,**x) for x in l);all_route.extend(dict(strategy=model,**x) for x in a)
    return dict(version="0.6",source=r["source"],test_n=r["test_n"],cohort_dates=[w["start"] for w in r["rows"]],
        test_start=r["test_start"],test_end=r["test_end"],cash_start=p["start"].isoformat(),cash_end=p["end"].isoformat(),
        decision_parameters=r["parameters"],settlement_parameters=cfg,book=r["book"],provenance=r["provenance"],
        metrics=metrics,comparisons=compare(metrics),daily=all_daily,ledger=all_ledger,routing=all_route,
        warnings=[
        "Historical mode uses real FX/weather but modeled contracts, treasury backing, pre-agreed support, rail and credit terms. No actual insurer or stablecoin settlement data.",
        "Sponsor contributes the confirmed positive net native underwriting obligation (claims less all booked receipts) at claim fixing times support ratio; later-date receipt FX is not used. Sponsor sweeps surplus only from excess positive cash, not borrowed funds. Support is capital financing, not revenue. No sponsor credit risk or funding capacity model.",
        "Fixed opening working capital and fee allowance replace v0.5 running equity injection; structural gap before financing uses scheduled sponsor returns, whether paid or deferred. It excludes rail and financing costs. Funding terms are scenario assumptions, not fit on holdout.",
        "Hard committed line: no emergency overdraft beyond limit; partial claims/fees/FX payments queue; margin target gaps tracked separately. Claims-first daily priority is illustrative. Same-day GBP cash pooling assumed.",
        "No phantom collateral release. Only actually posted collateral is returned. If hedge/margin payments miss, future D9 contractual flows are retained solely for diagnostic replay; the path is operationally infeasible, not a model of dealer liquidation, close-out or insurer insolvency.",
        "Bank delay weekdays only; contractual receipt maturity unchanged. USD-only stablecoin rail, assumed immediate posting and GBP conversion. Fees deducted from gross receipt; seeded independent hypothetical haircut, no actual token price or rail integration. No EUR stablecoin benefit.",
        "S2 cost-aware rule uses observed same-day cash/obligations and expected haircut; assumes constant marginal debt and claim-arrears savings over bank delay. S3 also routes if expected immediate receipt reduces current compulsory shortfall (including margin), even when cost test fails. Neither is optimal multi-period policy or a feasibility guarantee. Realized shock used only after routing. For zero bank lag, adaptive rules use bank by design.",
        "Contract feasibility means no daily compulsory payment or margin gap; full-cycle flag additionally requires nonpositive structural gap, no terminal credit and no deferred sponsor return. Neither is a solvency guarantee.",
        "Economic cost includes accrued contractual expenses even when unpaid, annual facility fee on committed line, daily drawn credit interest and noncash claim-delay penalty/capital cost. Unpaid claims are not savings; deferred sponsor returns incur capital cost.",
        "Holdout previously used in project development. Results are sensitivity experiments, not independent validation; no causal evidence of real-world stablecoin advantage."])
