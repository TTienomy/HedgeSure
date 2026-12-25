"""Bounded sponsor-return facility: voluntary principal and compulsory return.

A facility permits deferral of already scheduled sponsor distributions only;
it is not a new injection of capital or a cap on gross underwriting support.
Limits and tenor apply at end of calendar day. Optional balances are promoted
to due obligations when they expire or exceed the permitted facility cap.
"""
from datetime import timedelta
from math import isfinite
EPS=1e-8

def validate_facility(cap,tenor,fee):
    if type(cap) not in (int,float) or not isfinite(cap) or cap<0:
        raise ValueError("Sponsor deferral cap must be finite and nonnegative")
    if type(tenor) is not int or not 0<=tenor<=365:
        raise ValueError("Sponsor deferral tenor must be 0–365 calendar days")
    if type(fee) not in (int,float) or not isfinite(fee) or not 0<=fee<=1:
        raise ValueError("Sponsor facility annual fee must be in [0,1]")
    return float(cap),tenor,float(fee)

class SponsorFacility:
    def __init__(self,cap,tenor,fee):
        self.cap,self.tenor,self.fee=validate_facility(cap,tenor,fee)
        self.batches=[]
    def add(self,d,e,amount):
        if amount>EPS:
            self.batches.append(dict(id=e["id"],cohort=e["cohort"],currency=e["currency"],
                booked=d,expiry=d+timedelta(days=self.tenor),remaining=amount))
    @property
    def outstanding(self):
        return sum(b["remaining"] for b in self.batches)
    def promote(self,d):
        # Expiry is independent of the size limit. Remaining excess is
        # promoted FIFO. No credit is manufactured by promotion.
        due=[];deferred=[]
        for b in self.batches:
            if b["expiry"]<=d:
                due.append(dict(b,reason="tenor"))
            else:deferred.append(b)
        self.batches=deferred
        excess=max(0.,self.outstanding-self.cap)
        for b in self.batches:
            x=min(excess,b["remaining"])
            if x>EPS:
                due.append(dict(b,remaining=x,reason="cap"))
                excess-=x;b["remaining"]-=x
        self.batches=[b for b in self.batches if b["remaining"]>EPS]
        return due
    def sweep(self,amount):
        for b in self.batches:
            x=min(amount,b["remaining"]);b["remaining"]-=x;amount-=x
        self.batches=[b for b in self.batches if b["remaining"]>EPS]
        if amount>1e-5:raise RuntimeError("Sponsor voluntary repayment exceeds outstanding")
