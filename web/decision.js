"use strict";
const $=id=>document.getElementById(id);
const fmt=x=>x==null?"—":new Intl.NumberFormat("en-GB",{maximumFractionDigits:2}).format(x);
const gbp=x=>x==null?"—":new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP",maximumFractionDigits:2}).format(x);
const pct=x=>x==null?"—":(100*x).toFixed(2)+"%";
let report;
const node=(tag,content,cls)=>{let e=document.createElement(tag);if(content!==undefined)e.textContent=content;if(cls)e.className=cls;return e};
function row(target,values){let t=node("tr");for(const v of values)t.append(node("td",v));$(target).append(t)}
function render(r){
 report=r;$("mode").textContent=r.source==="real"?"Historical · ECB + ERA5":"Synthetic demo";$("mode").className="badge "+(r.source==="real"?"real":"amber");
 for(const id of ["kpis","metrics","comparison","maturity","warnings","week"])$(id).replaceChildren();
 const d=r.metrics.find(x=>x.id==="D9"),full=r.metrics.find(x=>x.id==="D5");
 for(const [label,value,sub] of [["Holdout cohorts",r.test_n,r.test_start+"–"+r.test_end],["D9 post orders",d.post_trade_count,"vs "+full.post_trade_count+" full rebalance"],["D9 FX SD",gbp(d.fx_sd),"Residual vs matched forwards"],["D9 extra vs D0",gbp(d.incremental_cost),"Net modeled expense"]]){
   const e=node("article",undefined,"kpi");e.append(node("span",label),node("strong",value),node("small",sub));$("kpis").append(e);
 }
 for(const m of r.metrics)row("metrics",[m.id+" "+m.name,gbp(m.incremental_cost),gbp(m.fx_sd),gbp(m.fx_es95),pct(m.fx_sd_reduction),fmt(m.post_trade_count),gbp(m.variable_fee+m.ticket_fee)]);
 for(const c of r.comparisons)row("comparison",[c.benchmark+" → "+c.candidate,gbp(c.cost_saving_gbp),gbp(c.fixed_fee_saving_gbp+c.variable_fee_saving_gbp),gbp(c.historical_pnl_difference_gbp),fmt(c.post_trade_saving),gbp(c.fx_sd_change)]);
 for(const m of r.maturity_summary)row("maturity",[m.currency,fmt(m.matched_receipts_native),fmt(m.delayed_receipts_native),fmt(m.net_at_claim_maturity_native),gbp(m.peak_single_cohort_bridge_proxy_gbp),m.max_delay_days]);
 for(const w of r.rows){let e=node("option",w.start);e.value=w.start;$("week").append(e)}
 for(const w of r.warnings)$("warnings").append(node("li",w));
 if(r.common_excluded_dates.length)$("warnings").append(node("li","Excluded for common maturity coverage: "+r.common_excluded_dates.join(", ")));
 $("panel").hidden=false;$("export").disabled=false;renderAudit();
}
function renderAudit(){
 if(!report)return;$("audit").replaceChildren();$("audit-detail").replaceChildren();
 for(const a of report.audits.filter(x=>x.start===$("week").value&&x.strategy===$("strategy").value)){
  row("audit",[a.currency,a.decision_date??"—",a.vol_last_settlement??"—",fmt(a.residual_before_native),fmt(a.no_trade_band_native),fmt(a.trade_native),a.reason,gbp(a.objective_no_trade_gbp==null?null:a.objective_no_trade_gbp-a.objective_trade_gbp)]);
  const p=node("p",a.currency+" · Estimated post-release SD "+gbp(a.estimated_sd_before_gbp)+" → "+gbp(a.estimated_sd_after_gbp)+" · Sample "+a.vol_sample_n+" settled weeks","note");$("audit-detail").append(p);
 }
}
$("week").addEventListener("change",renderAudit);$("strategy").addEventListener("change",renderAudit);
$("decision-form").addEventListener("submit",async e=>{
 e.preventDefault();$("run").disabled=true;$("error").hidden=true;$("panel").hidden=true;$("export").disabled=true;$("status").textContent="Calculating…";
 try{
  const d=Object.fromEntries(new FormData(e.target));const loc=[...$("locations").querySelectorAll("input:checked")].map(x=>x.value);if(!loc.length)throw Error("Select a location");
  for(const k of Object.keys(d))if(k!=="source")d[k]=Number(d[k]);d.receivable_ratio/=100;d.matched_receipt_share/=100;d.locations=loc;
  const res=await fetch("/api/decision",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)});const r=await res.json();if(!res.ok)throw Error(r.error||"Request failed");render(r);$("status").textContent="Completed.";
 }catch(err){$("error").textContent=String(err.message||err);$("error").hidden=false;$("status").textContent="Check settings and cached real data."}finally{$("run").disabled=false}
});
$("export").addEventListener("click",()=>{
 if(!report)return;const r=report.metrics.map(m=>({source:report.source,...m}));const keys=Object.keys(r[0]);const e=x=>'"'+String(x??"").replaceAll('"','""')+'"';let csv=[keys.map(e).join(","),...r.map(x=>keys.map(k=>e(x[k])).join(","))].join("\n");
 const a=node("a");a.href=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));a.download="decision_metrics.csv";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
});
$("decision-form").requestSubmit();
