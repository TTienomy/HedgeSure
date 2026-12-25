"""Limited-information two-branch rolling receipt controller (not global MPC).

Only currently payable obligations, current margin gap and receipts whose
GBP amount is already fixed and bank posting already scheduled are known.
No future new obligations, returns, support, FX, margin targets or weather.
Current arrears persist until paid; no assumed future margin release.
"""
from datetime import timedelta

EPS=1e-8
def rolling_estimate(d,post,balance,claim_due,total_due,amount,bank,cfg,expected_bps,forecast_limit=None):
    """Score both routes to bank posting date inclusive; feasibility then cost.
    Shortfall score is GBP-days and current modeled claim priority is retained.
    """
    limit=cfg["credit_limit_gbp"] if forecast_limit is None else forecast_limit
    bank_fee=amount*cfg["bank_fee_bps"]/10000
    stable_fee=amount*cfg["stablecoin_fee_bps"]/10000
    expected_loss=amount*expected_bps/10000
    known={k:sum(e["amount"]*(1-cfg["bank_fee_bps"]/10000) for e in v)
           for k,v in bank.items() if d<=k<=post}
    commitment=cfg["credit_limit_gbp"]*cfg["commitment_rate"]/365
    def branch(stable):
        cash=balance
        claims=claim_due
        other=max(0.,total_due-claim_due)
        late=gap=interest_total=0.
        first_gap=0.
        for i in range((post-d).days+1):
            day=d+timedelta(days=i)
            cash+=known.get(day,0.)
            if stable and i==0:cash+=max(0.,amount-stable_fee-expected_loss)
            if not stable and day==post:cash+=amount-bank_fee
            paid=min(claims,max(0.,cash+limit));claims-=paid;cash-=paid
            paid=min(other,max(0.,cash+limit));other-=paid;cash-=paid
            interest=max(0.,-cash)*cfg["borrowing_rate"]/365
            interest_total+=interest
            other+=interest+commitment
            paid=min(other,max(0.,cash+limit));other-=paid;cash-=paid
            late+=claims;gap+=claims+other
            if i==0:first_gap=claims+other
        cost=interest_total+late*cfg["late_claim_rate"]/365+(stable_fee+expected_loss if stable else bank_fee)
        return gap,late,cost,first_gap,interest_total
    b,s=branch(False),branch(True)
    choose=(post>d and (s[0]<b[0]-EPS or (abs(s[0]-b[0])<=EPS and s[2]<b[2]-EPS)))
    return dict(rolling_known_bank_volume_gbp=sum(known.values()),rolling_horizon_days=(post-d).days+1,
                rolling_shortfall_bank_gbp_days=b[0],rolling_shortfall_stable_gbp_days=s[0],
                rolling_claim_bank_gbp_days=b[1],rolling_claim_stable_gbp_days=s[1],
                rolling_cost_bank_gbp=b[2],rolling_cost_stable_gbp=s[2],
                rolling_first_day_gap_bank_gbp=b[3],rolling_first_day_gap_stable_gbp=s[3],
                rolling_cost_saving_gbp=b[2]-s[2],choose_stable_rolling=choose)
