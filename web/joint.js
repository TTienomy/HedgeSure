"use strict";
const $=id=>document.getElementById(id),gbp=x=>new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP",maximumFractionDigits:2}).format(x);
const colors=["#8196ad","#73b8ff","#5dd6b1","#f1bf75","#c7a5ff"];let report=null;
const el=(tag,val,cls)=>{const n=document.createElement(tag);if(val!==undefined)n.textContent=val;if(cls)n.className=cls;return n};
function row(id,vals){const tr=el("tr");vals.forEach(v=>tr.append(el("td",v)));$(id).append(tr)}
function draw(){
 if(!report||$("panel").hidden)return;
 const can=$("chart"),bounds=can.getBoundingClientRect(),dpr=window.devicePixelRatio||1;
 can.width=Math.max(240,bounds.width)*dpr;can.height=250*dpr;const ctx=can.getContext("2d");ctx.scale(dpr,dpr);
 const w=can.width/dpr,h=can.height/dpr,margin={l:86,r:18,t:12,b:30},k=$("metric").value;
 const series=report.metrics.map(m=>report.daily.filter(x=>x.strategy===m.id));
 const vals=report.daily.map(x=>x[k]),line=k==="drawn_credit_gbp"?report.settlement_parameters.credit_limit_gbp:0;
 const lo=Math.min(0,...vals),hi=Math.max(1,line,...vals);
 const y=v=>margin.t+(hi-v)/(hi-lo)*(h-margin.t-margin.b),x=i=>margin.l+i/Math.max(1,series[0].length-1)*(w-margin.l-margin.r);
 ctx.font="11px sans-serif";ctx.strokeStyle="#334456";ctx.fillStyle="#98acc1";ctx.textAlign="right";
 for(let i=0;i<5;i++){const v=lo+(hi-lo)*i/4,yy=y(v);ctx.beginPath();ctx.moveTo(margin.l,yy);ctx.lineTo(w-margin.r,yy);ctx.stroke();ctx.fillText(gbp(v),margin.l-5,yy+4)}
 if(k==="drawn_credit_gbp"){ctx.setLineDash([4,4]);ctx.strokeStyle="#efc26a";ctx.beginPath();ctx.moveTo(margin.l,y(line));ctx.lineTo(w-margin.r,y(line));ctx.stroke();ctx.setLineDash([])}
 series.forEach((s,j)=>{ctx.strokeStyle=colors[j];ctx.lineWidth=1.35;ctx.beginPath();s.forEach((p,i)=>i?ctx.lineTo(x(i),y(p[k])):ctx.moveTo(x(i),y(p[k])));ctx.stroke()});
 ctx.textAlign="center";const ticks=w<500?3:5;
 for(let i=0;i<ticks;i++){const j=Math.round((series[0].length-1)*i/(ticks-1));ctx.fillText(series[0][j].date.slice(0,7),x(j),h-8)}
}
function audit(){
 $("routes").replaceChildren();if(!report)return;
 let all=report.routing.filter(x=>x.strategy===$("route-policy").value),f=$("route-filter").value,r=all.filter(x=>f==="all"||x.selected_rail===f);
 for(const x of r.slice(-30).reverse())row("routes",[x.date,gbp(x.amount_gbp),x.bank_posting_date,x.selected_rail,gbp(x.strategy==="S4"?x.rolling_cost_saving_gbp:x.estimated_net_benefit_gbp),x.realized_haircut_bps.toFixed(1)+" bps"]);
 $("route-note").textContent=r.length?("Showing "+Math.min(30,r.length)+" of "+r.length+" matching decisions; full audit in CSV."):"No matching decisions in this scenario.";
}
function render(r){
 report=r;for(const id of ["kpis","metrics","comparisons","warnings","legend","periods"])$(id).replaceChildren();
 $("mode").textContent=r.source==="real"?"Historical FX + weather":"Synthetic demo";$("mode").className="badge "+(r.source==="real"?"real":"amber");
 const bank=r.metrics[0],adaptive=r.metrics[3],feasibility=r.metrics[4];
 for(const [label,val,sub] of [["Hard credit cap",gbp(r.settlement_parameters.credit_limit_gbp),"No emergency overdraft"],["Sponsor deferral cap",gbp(bank.sponsor_cap_gbp),"Max "+bank.sponsor_tenor_days+" calendar days"],["S3 peak joint usage",gbp(adaptive.peak_joint_funding_usage_gbp),adaptive.full_cycle_feasible?"Full-cycle feasible":"Shortfall or terminal deficit"],["Rolling controller arrears",feasibility.days_claim_arrears+" days","S4 · "+feasibility.stablecoin_count+" stable receipts"]]){
  const card=el("article",undefined,"kpi");card.append(el("span",label),el("strong",val),el("small",sub));$("kpis").append(card)}
 for(const m of r.metrics)row("metrics",[m.id+" · "+m.name,gbp(m.total_economic_cost_gbp-m.decision_cost_gbp),m.days_claim_arrears,m.days_hedge_or_margin_shortfall,m.days_sponsor_return_arrears,gbp(m.peak_total_shortfall_gbp),gbp(m.peak_drawn_credit_gbp),gbp(m.peak_deferred_capital_return_gbp),gbp(m.peak_joint_funding_usage_gbp),gbp(m.sponsor_commitment_fee_gbp),m.stablecoin_count,m.feasible_all_contracts?"Yes":"No",m.full_cycle_feasible?"Yes":"No"]);
 for(const c of r.comparisons)row("comparisons",[c.benchmark+" → "+c.candidate,gbp(c.economic_saving_gbp),c.compulsory_shortfall_days_avoided,gbp(c.claim_amount_days_reduction),gbp(c.peak_draw_reduction_gbp),gbp(c.borrowing_interest_gbp_saving),gbp(c.commitment_fees_gbp_saving)]);
 for(const p of r.periods)row("periods",[p.strategy,p.year,gbp(p.peak_drawn_credit_gbp),p.compulsory_shortfall_days,gbp(p.ending_deferred_capital_return_gbp),gbp(p.settlement_incremental_cost_gbp)]);
 r.warnings.forEach(w=>$("warnings").append(el("li",w)));
 r.metrics.forEach((m,i)=>{const n=el("span",m.id);n.style.setProperty("--series-color",colors[i]);$("legend").append(n)});
 $("scope").textContent=r.cash_start+" – "+r.cash_end+" · Credit plot dashed line = hard credit cap";
 $("panel").hidden=false;$("export").disabled=false;$("route-export").disabled=false;draw();audit();
}
$("preset").addEventListener("change",()=>{
 const v=$("preset").value,f=$("routing-form").elements,p={support_ratio:100,credit_limit_gbp:4000,bank_receipt_lag:1,haircut_probability:0,haircut_severity_bps:100,stablecoin_fee_bps:10};
 if(v==="tight")Object.assign(p,{credit_limit_gbp:1000,bank_receipt_lag:3});
 if(v==="depeg")Object.assign(p,{credit_limit_gbp:1000,bank_receipt_lag:3,haircut_probability:10,haircut_severity_bps:300});
 if(v==="gap")Object.assign(p,{support_ratio:90});
 if(v==="zero")Object.assign(p,{bank_receipt_lag:0});
 Object.entries(p).forEach(([k,x])=>f[k].value=x);
});
$("metric").addEventListener("change",draw);$("route-filter").addEventListener("change",audit);$("route-policy").addEventListener("change",audit);window.addEventListener("resize",draw);
$("routing-form").addEventListener("submit",async e=>{
 e.preventDefault();$("run").disabled=true;$("panel").hidden=true;$("error").hidden=true;$("export").disabled=true;$("route-export").disabled=true;$("status").textContent="Replaying obligations and settlement routes…";
 try{
 const raw=Object.fromEntries(new FormData(e.target)),decision={source:raw.source,receipt_delay_days:+raw.receipt_delay_days,matched_receipt_share:+raw.matched_receipt_share/100},settlement={};
 for(const k of ["opening_cash_gbp","weekly_allowance_gbp","credit_limit_gbp","bank_receipt_lag","bank_fee_bps","stablecoin_fee_bps","haircut_severity_bps"])settlement[k]=+raw[k];
 for(const k of ["support_ratio","borrowing_rate","commitment_rate","late_claim_rate","initial_margin_rate","haircut_probability"])settlement[k]=+raw[k]/100;
 settlement.variation_margin=e.target.elements.variation_margin.checked;
 const response=await fetch("/api/joint-funding",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({decision,settlement,sponsor_cap_gbp:+raw.sponsor_cap_gbp,sponsor_tenor_days:+raw.sponsor_tenor_days,sponsor_commitment_rate:+raw.sponsor_commitment_rate/100})});
 const r=await response.json();if(!response.ok)throw Error(r.error||"Replay failed");render(r);$("status").textContent="Replay complete";
 }catch(err){$("error").textContent=err.message;$("error").hidden=false;$("status").textContent="Replay failed"}finally{$("run").disabled=false}
});
function exportCsv(rows,name){
 if(!rows.length)return;const cols=[...new Set(rows.flatMap(Object.keys))],quote=x=>'"'+String(x??"").replace(/"/g,'""')+'"';
 const csv=[cols.map(quote).join(","),...rows.map(m=>cols.map(k=>quote(m[k])).join(","))].join("\n");
 const url=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
 const a=el("a");a.href=url;a.download=name;a.click();URL.revokeObjectURL(url);
}
$("export").addEventListener("click",()=>{if(report)exportCsv(report.metrics,"joint_scenario_metrics.csv")});
$("route-export").addEventListener("click",()=>{if(report)exportCsv(report.routing.filter(x=>x.strategy===$("route-policy").value),"joint_routing_audit.csv")});
