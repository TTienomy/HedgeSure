"use strict";
const $=id=>document.getElementById(id);
const money=x=>x==null?"—":new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP",maximumFractionDigits:2}).format(x);
const num=x=>x==null?"—":new Intl.NumberFormat("en-GB",{maximumFractionDigits:2}).format(x);
const pct=x=>x==null?"—":(100*x).toFixed(2)+"%";
const el=(tag,content,cls)=>{let e=document.createElement(tag);if(content!==undefined)e.textContent=content;if(cls)e.className=cls;return e};
let report;
function row(target,values){let tr=el("tr");for(const x of values)tr.append(el("td",x));$(target).append(tr)}
function option(value,label){let e=el("option",label);e.value=value;return e}
function render(r){
 report=r;$("mode").textContent=r.source==="real"?"Historical · ECB + ERA5":"Demo · synthetic";$("mode").className="badge "+(r.source==="real"?"real":"amber");
 for(const id of ["kpis","comparison","metrics","currency","validation","corr","bars","warnings","week","strategy"])$(id).replaceChildren();
 for(const [title,value,sub] of [["Policies / cohort",r.book.length,"Synthetic contracts"],["Holdout weeks",r.test_n,"Common dates"],["Triggered policies",r.event_count,"All locations"],["Currencies",r.currency_summary.length,"Distinct native books"]]){
  let k=el("article",undefined,"kpi");k.append(el("span",title),el("strong",num(value)),el("small",sub));$("kpis").append(k);
 }
 for(const c of r.comparisons)row("comparison",[c.separate+" → "+c.pooled,money(c.cost_saving_gbp),num(c.ticket_saving),money(c.turnover_saving_gbp),money(c.fx_sd_change),money(c.fx_es_change)]);
 const max=Math.max(...r.metrics.map(x=>x.fx_sd),1e-9);
 for(const m of r.metrics){
  row("metrics",[m.id+" "+m.name+(m.efficient_cost_sd?" *":""),money(m.incremental_cost),money(m.fx_sd),money(m.fx_es95),pct(m.fx_sd_reduction),num(m.ticket_count),money(m.turnover_gbp),money(m.ticket_fee)]);
  let b=el("div",undefined,"barrow"),track=el("div",undefined,"bartrack"),fill=el("div",undefined,"barfill "+(m.efficient_cost_sd?"best":""));fill.style.width=(100*m.fx_sd/max)+"%";track.append(fill);b.append(el("span",m.id+" "+m.name),track,el("span",money(m.fx_sd),"barvalue"));$("bars").append(b);
  $("strategy").append(option(m.id,m.id+" "+m.name));
 }
 for(const c of r.currency_summary)row("currency",[c.currency,num(c.gross_claim_native),num(c.booked_receipt_native),num(c.net_liability_native),num(c.offset_native),num(c.training_optimal_signed_notional)]);
 for(const p of r.validation)row("validation",[p.id,p.currency,num(p.threshold_mm),pct(p.train_probability),pct(p.test_probability),num(p.brier_fixed),num(p.brier_rolling),money(p.fx_sd_nohedge),money(p.fx_sd_post_trigger)]);
 const ids=r.book.map(p=>p.id),head=el("tr");head.append(el("th","Policy"));for(const i of ids)head.append(el("th",i));$("corr").append(head);
 const corr=new Map(r.trigger_correlation.map(c=>[JSON.stringify([c.policy_a,c.policy_b]),c.correlation]));
 for(const a of ids){let tr=el("tr");tr.append(el("td",a));for(const b of ids){let x=corr.get(JSON.stringify([a,b])),t=el("td",x==null?"—":x.toFixed(2)); if(x!=null)t.style.backgroundColor="rgba("+(x>=0?"93,214,177":"252,133,133")+","+Math.abs(x)*.28+")";tr.append(t)}$("corr").append(tr)}
 for(const w of r.rows)$("week").append(option(w.start,w.start+" · "+w.event_count+" trigger(s)"));
 const first=r.rows.find(w=>w.event_count>0);if(first)$("week").value=first.start;$("strategy").value="P5";
 for(const w of r.warnings)$("warnings").append(el("li",w));
 $("panel").hidden=false;$("export").disabled=false;renderLedger();
}
function renderLedger(){
 if(!report)return;$("ledger").replaceChildren();
 const w=report.rows.find(x=>x.start===$("week").value);if(!w)return;
 for(const g of w.groups){const s=g.results[$("strategy").value],label="Net "+num(g.net_liability_native);
  if(!s.legs.length)row("ledger",[g.currency,label,"—",g.settlement,"No trade","0",money(0),money(0)]);
  for(const l of s.legs)row("ledger",[g.currency,label,l.quote_date,l.settlement,l.phase+(l.policy?" · "+l.policy:""),num(l.signed_notional),money(l.variable_fee+l.ticket_fee),money(l.hedge_pnl)]);
 }
}
$("week").addEventListener("change",renderLedger);$("strategy").addEventListener("change",renderLedger);
$("portfolio-form").addEventListener("submit",async e=>{
 e.preventDefault();$("run").disabled=true;$("error").hidden=true;$("panel").hidden=true;$("export").disabled=true;$("status").textContent="Calculating…";
 try{
  let data=Object.fromEntries(new FormData(e.target));let locations=[...$("locations").querySelectorAll("input:checked")].map(x=>x.value);if(!locations.length)throw Error("Select at least one location");
  for(const k of Object.keys(data))if(k!=="source")data[k]=Number(data[k]);
  for(const k of ["gbp_rate","eur_rate","usd_rate","receivable_ratio"])data[k]/=100;
  data.locations=locations;let res=await fetch("/api/portfolio",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});let r=await res.json();if(!res.ok)throw Error(r.error||"Request failed");render(r);$("status").textContent="Completed.";
 }catch(err){$("error").textContent=String(err.message||err);$("error").hidden=false;$("status").textContent="Failed. Check input and historical files."}finally{$("run").disabled=false}
});
$("export").addEventListener("click",()=>{
 if(!report)return;const rows=report.metrics.map(m=>({source:report.source,...m}));let keys=Object.keys(rows[0]),esc=x=>'"'+String(x??"").replaceAll('"','""')+'"';let csv=[keys.map(esc).join(","),...rows.map(r=>keys.map(k=>esc(r[k])).join(","))].join("\n");let a=el("a");a.href=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));a.download="portfolio_metrics.csv";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
});
$("portfolio-form").requestSubmit();
