"use strict";
const $=id=>document.getElementById(id);
const gbp=x=>new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP",maximumFractionDigits:0}).format(x);
const colors=["#8196ad","#73b8ff","#f1bf75","#5dd6b1","#b49af3","#fc8585"];
let report=null;
const el=(tag,val,cls)=>{const n=document.createElement(tag); if(val!==undefined)n.textContent=val;if(cls)n.className=cls;return n};
function row(id,vals){const tr=el("tr");vals.forEach(v=>tr.append(el("td",v)));$(id).append(tr)}
function draw(){
 if(!report||$("panel").hidden)return;
 const can=$("chart"),bounds=can.getBoundingClientRect(),dpr=window.devicePixelRatio||1;
 can.width=Math.max(300,bounds.width)*dpr;can.height=250*dpr;const ctx=can.getContext("2d");ctx.scale(dpr,dpr);
 const w=can.width/dpr,h=can.height/dpr,margin={l:75,r:15,t:12,b:30},k=$("metric").value;
 const series=report.metrics.map(m=>report.daily.filter(x=>x.strategy===m.id));
 const vals=report.daily.map(x=>x[k]); const line=k==="peak_funding_need_gbp"?report.treasury_parameters.credit_limit_gbp:0;
 const lo=Math.min(0,...vals),hi=Math.max(1,line,...vals),y=v=>margin.t+(hi-v)/(hi-lo)*(h-margin.t-margin.b),x=i=>margin.l+i/(series[0].length-1)*(w-margin.l-margin.r);
 ctx.font="11px sans-serif";ctx.strokeStyle="#334456";ctx.fillStyle="#98acc1";ctx.textAlign="right";
 for(let i=0;i<5;i++){const v=lo+(hi-lo)*i/4,yy=y(v);ctx.beginPath();ctx.moveTo(margin.l,yy);ctx.lineTo(w-margin.r,yy);ctx.stroke();ctx.fillText(gbp(v),margin.l-5,yy+4)}
 if(k==="peak_funding_need_gbp"){ctx.setLineDash([4,4]);ctx.strokeStyle="#efc26a";ctx.beginPath();ctx.moveTo(margin.l,y(line));ctx.lineTo(w-margin.r,y(line));ctx.stroke();ctx.setLineDash([])}
 series.forEach((s,j)=>{ctx.strokeStyle=colors[j];ctx.lineWidth=1.25;ctx.beginPath();s.forEach((p,i)=>i?ctx.lineTo(x(i),y(p[k])):ctx.moveTo(x(i),y(p[k])));ctx.stroke()});
 ctx.textAlign="center";for(let i=0;i<5;i++){const j=Math.round((series[0].length-1)*i/4);ctx.fillText(series[0][j].date.slice(0,7),x(j),h-8)}
}
function render(r){
 report=r;for(const id of ["kpis","metrics","comparisons","warnings","legend"])$(id).replaceChildren();
 $("mode").textContent=r.source==="real"?"Historical FX + weather":"Synthetic demo";$("mode").className="badge "+(r.source==="real"?"real":"amber");
 const t2=r.metrics[2],t4=r.metrics[4],t5=r.metrics[5];
 for(const [label,val,sub] of [["Cohorts",r.test_n,r.test_start+" → "+r.test_end],["D9 peak funding",gbp(t2.peak_funding_need_gbp),"T2 before buffer / pooling"],["Pooled peak funding",gbp(t4.peak_funding_need_gbp),"T4 daily GBP net settlement"],["USD rail marginal cost",gbp(t5.total_economic_cost_gbp-t4.total_economic_cost_gbp),"T5 minus T4"]]){
 const card=el("article",undefined,"kpi");card.append(el("span",label),el("strong",val),el("small",sub));$("kpis").append(card)}
 for(const m of r.metrics)row("metrics",[m.id+" "+m.name,gbp(m.total_economic_cost_gbp),gbp(m.incremental_economic_cost_gbp),gbp(m.peak_funding_need_gbp),gbp(m.peak_collateral_gbp),m.days_line_exceeded,gbp(m.closing_debt_gbp),gbp(m.fx_es95)]);
 for(const c of r.comparisons)row("comparisons",[c.benchmark+" → "+c.candidate,gbp(c.economic_cost_saving_gbp),gbp(c.peak_funding_reduction_gbp),gbp(c.borrowing_interest_saving_gbp),gbp(c.intraday_fee_saving_gbp),gbp(c.reserve_cost_saving_gbp),gbp(c.rail_cost_saving_gbp)]);
 r.warnings.forEach(w=>$("warnings").append(el("li",w)));
 r.metrics.forEach((m,i)=>{const n=el("span",m.id);n.style.setProperty("--series-color",colors[i]);$("legend").append(n)});
 $("scope").textContent=r.cash_start+" to "+r.cash_end+" · dashed line: credit limit (funding plot)";
 $("panel").hidden=false;$("export").disabled=false;draw();
}
$("preset").addEventListener("change",()=>{
 const v=$("preset").value,f=$("treasury-form").elements,params={weekly_budget_gbp:2500,opening_buffer_gbp:5000,credit_limit_gbp:30000,receipt_delay_days:7,matched_receipt_share:50,stablecoin_fee_bps:10,stablecoin_haircut_bps:0};
 if(v==="thin")Object.assign(params,{weekly_budget_gbp:0,opening_buffer_gbp:1000,credit_limit_gbp:10000});
 if(v==="late")Object.assign(params,{receipt_delay_days:14,matched_receipt_share:0});
 if(v==="stress")Object.assign(params,{stablecoin_fee_bps:25,stablecoin_haircut_bps:100});
 Object.entries(params).forEach(([k,x])=>f[k].value=x);
});
$("metric").addEventListener("change",draw);window.addEventListener("resize",draw);
$("treasury-form").addEventListener("submit",async e=>{
 e.preventDefault();$("run").disabled=true;$("panel").hidden=true;$("error").hidden=true;$("export").disabled=true;$("status").textContent="Replaying daily cashflows…";
 try{
 const raw=Object.fromEntries(new FormData(e.target)),decision={source:raw.source,receipt_delay_days:+raw.receipt_delay_days,matched_receipt_share:+raw.matched_receipt_share/100},treasury={};
 for(const k of ["weekly_budget_gbp","opening_buffer_gbp","buffer_cap_gbp","credit_limit_gbp","bank_receipt_lag","stablecoin_fee_bps","stablecoin_haircut_bps"])treasury[k]=+raw[k];
 for(const k of ["borrowing_rate","capital_rate","initial_margin_rate"])treasury[k]=+raw[k]/100;
 treasury.variation_margin=e.target.elements.variation_margin.checked;
 const response=await fetch("/api/treasury",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({decision,treasury})});
 const r=await response.json();if(!response.ok)throw Error(r.error||"Replay failed");render(r);$("status").textContent="Replay complete";
 }catch(err){$("error").textContent=err.message;$("error").hidden=false;$("status").textContent="Replay failed"}finally{$("run").disabled=false}
});
$("export").addEventListener("click",()=>{
 if(!report)return;const cols=Object.keys(report.metrics[0]),csv=[cols.join(","),...report.metrics.map(m=>cols.map(k=>JSON.stringify(m[k]??"")).join(","))].join("\n"),url=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));
 const a=el("a");a.href=url;a.download="treasury_metrics.csv";a.click();URL.revokeObjectURL(url)
});
