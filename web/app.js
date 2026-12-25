"use strict";
let report=null;
const $=id=>document.getElementById(id);
const gbp=x=>x==null?"—":new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP",maximumFractionDigits:2}).format(x);
const fmt=x=>x==null?"—":new Intl.NumberFormat("en-GB",{maximumFractionDigits:1}).format(x);
const usd=x=>new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:0}).format(x);
const pct=x=>x==null?"—":(x*100).toFixed(1)+"%";
async function post(endpoint,body){
  const res=await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const data=await res.json();
  if(!res.ok)throw Error(data.error||"Request failed");
  return data;
}
function make(tag,cls,text){const el=document.createElement(tag); if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el}
function cell(row,value,cls){row.append(make("td",cls,value));}
function clear(id){$(id).replaceChildren();}
function numForm(form,skip=[]){
  const out={};
  for(const [key,val] of new FormData(form)){
    out[key]=skip.includes(key)?String(val):Number(val);
  }
  return out;
}
function render(r){
  report=r;
  $("sourceBadge").textContent=r.source==="real"?"Historical · ECB + ERA5":"Demo · Synthetic data";
  $("sourceBadge").className="badge "+(r.source==="real"?"real":"amber");
  $("train").textContent=fmt(r.train_n); $("test").textContent=fmt(r.test_n);
  $("threshold").textContent=fmt(r.threshold_mm)+" mm"; $("events").textContent=fmt(r.metrics[0].event_count);
  $("prob").textContent="Train "+pct(r.train_probability)+" · Test "+pct(r.test_probability);
  clear("metrics"); clear("bars"); clear("chartStrategy"); clear("replay"); clear("warnings");
  const max=Math.max(...r.metrics.map(m=>m.fx_sd),.0001), min=Math.min(...r.metrics.map(m=>m.fx_sd));
  for(const m of r.metrics){
    const row=make("tr");cell(row,m.id+" · "+m.name);cell(row,gbp(m.total));cell(row,gbp(m.incremental_cost),m.incremental_cost>0?"bad":"good");cell(row,gbp(m.fx_sd),m.fx_sd===min?"good":"");cell(row,pct(m.fx_sd_reduction),m.fx_sd_reduction<0?"bad":"good");cell(row,gbp(m.fx_es95));cell(row,gbp(m.es95));cell(row,pct(m.no_event_loss_rate));cell(row,fmt(m.mean_notional));cell(row,gbp(m.premium_total));cell(row,fmt(m.post_trade_count));$("metrics").append(row);
    const bar=make("div","barrow");bar.append(make("span","",m.id+" "+m.name));const track=make("div","bartrack"),fill=make("div","barfill"+(m.fx_sd===min?" best":""));fill.style.width=(100*m.fx_sd/max)+"%";track.append(fill);bar.append(track,make("span","barvalue",gbp(m.fx_sd)));$("bars").append(bar);
    const opt=make("option","",m.id+" "+m.name);opt.value=m.id;$("chartStrategy").append(opt);
  }
  const all=make("option","","All strategies");all.value="all";$("chartStrategy").prepend(all);
  $("chartStrategy").value="M5";
  clear("diagnostics");
  for(const [name,value] of [["M3 gross hedge", "€"+fmt(r.mv_notional)],["M3B FX hedge","€"+fmt(r.mv_fx_notional)],["Training option volatility",pct(r.option_training_vol)],["Post-trigger hedgeable claims",r.post_trigger_claim_windows+" / "+r.metrics[0].event_count],["Fixed Brier score",r.brier_fixed.toFixed(5)],["Rolling Brier score",r.brier_rolling.toFixed(5)]]){
    const box=make("div");box.append(make("small","",name),make("strong","",value));$("diagnostics").append(box);
  }
  clear("reserveFilter");
  for(const v of [...new Set(r.pricing_grid.map(m=>m.reservation_bps))].sort((a,b)=>a-b)){const opt=make("option","",v+" bps");opt.value=v;$("reserveFilter").append(opt)}
  $("reserveFilter").value=String(r.parameters.contingent_reservation_bps);
  renderPricing();
  $("priceNote").textContent="Training physical-measure zero expected dealer payout balance: "+fmt(r.pricing_diagnostics.train_empirical_markup_bps)+" bps conditional markup at the configured reservation. Negative values are possible; not a fair market quote. "+r.pricing_diagnostics.note;
  clear("policyWeek");
  for(let i=0;i<r.rows.length;i++){const w=r.rows[i],opt=make("option","",w.start+" · "+(w.trigger?"Triggered":"No claim"));opt.value=String(i);$("policyWeek").append(opt);}
  const triggeredIndex=r.rows.findIndex(w=>w.trigger);
  $("policyWeek").value=String(Math.max(0,triggeredIndex));renderPolicy();
  for(const c of r.replay.cases){
    const row=make("tr");const first=make("td");first.append(make("span","",c.country),make("small","",c.event));row.append(first);
    const date=make("td");date.append(make("span","",c.reference_date),make("small","",c.date_basis));row.append(date);
    cell(row,usd(c.payout_usd));cell(row,gbp(c.gross_gbp));cell(row,gbp(c.full_hedged_gbp));cell(row,gbp(c.difference_gbp),c.difference_gbp>=0?"good":"bad");$("replay").append(row);
  }
  $("replayNote").textContent=r.replay.warning;
  for(const w of r.warnings)$("warnings").append(make("li","",w));
  if(r.source==="demo")$("warnings").prepend(make("li","bad","All weather and FX series are synthetic, not historical market evidence. Only CCRIF payout amounts are published facts."));
  $("provenance").textContent=JSON.stringify(r.provenance,null,2);
  $("panel").hidden=false; $("export").disabled=false; drawChart();
}
function renderPricing(){
  if(!report)return;
  clear("priceGrid");
  for(const m of report.pricing_grid.filter(m=>m.reservation_bps===Number($("reserveFilter").value))){
    const row=make("tr");cell(row,m.markup_bps+" bps");cell(row,gbp(m.incremental_cost));cell(row,gbp(m.premium_total));cell(row,gbp(m.fx_sd));cell(row,gbp(m.fx_es95));cell(row,pct(m.fx_sd_reduction));cell(row,gbp(m.claims_es95));$("priceGrid").append(row);
  }
}
$("reserveFilter").addEventListener("change",renderPricing);
function renderPolicy(){
  if(!report)return;
  const w=report.rows[Number($("policyWeek").value)], x=w.strategies.M5;
  $("policyDetail").textContent=fmt(w.rainfall)+" mm / threshold "+fmt(report.threshold_mm)+" mm · "+(w.trigger?"TRIGGERED":"NOT TRIGGERED")+" · Claim €"+fmt(w.liability_eur)+" · M5 net GBP "+gbp(x.net_cost);
  $("policyDetail").className=w.trigger?"good":"baseline";
}
$("policyWeek").addEventListener("change",renderPolicy);
$("loadPolicy").addEventListener("click",()=>{
  if(!report)return;const w=report.rows[Number($("policyWeek").value)], form=$("settlement");
  form.elements.claim.value=w.liability_eur;form.elements.gbp_per_eur.value=w.spot_end.toFixed(3);form.requestSubmit();
});
function drawChart(){
  if(!report||$("panel").hidden)return;
  const canvas=$("line"), dpr=window.devicePixelRatio||1, width=canvas.clientWidth,height=canvas.clientHeight;
  if(!width||!height)return;
  canvas.width=width*dpr;canvas.height=height*dpr;
  const ctx=canvas.getContext("2d");ctx.scale(dpr,dpr);
  const id=$("chartStrategy").value||"M5";
  function series(key){let sum=0;return report.rows.map(r=>sum+=r.strategies[key].fx_residual)}
  const allSeries=report.metrics.map(m=>({id:m.id,name:m.name,data:series(m.id)}));
  const a=allSeries[0].data;
  const shown=id==="all"?allSeries:allSeries.filter(m=>m.id==="M0"||m.id===id);
  const pooled=allSeries.flatMap(m=>m.data);
  let lo=Math.min(0,...pooled),hi=Math.max(0,...pooled); if(lo===hi){lo-=1;hi+=1;}
  let pad=(hi-lo)*.08;lo-=pad;hi+=pad;
  const x0=73,x1=width-15,y0=14,y1=height-28;
  const x=i=>x0+i*(x1-x0)/Math.max(1,a.length-1),y=v=>y1-(v-lo)*(y1-y0)/(hi-lo);
  ctx.font="11px system-ui";ctx.fillStyle="#98acc1";ctx.strokeStyle="#28374a";ctx.textAlign="right";
  for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4, yy=y(v);ctx.beginPath();ctx.moveTo(x0,yy);ctx.lineTo(x1,yy);ctx.stroke();ctx.fillText("£"+Math.round(v).toLocaleString("en-GB"),x0-8,yy+4)}
  ctx.textAlign="center";const step=Math.max(1,Math.floor((a.length-1)/5));
  for(let i=0;i<a.length;i+=step){ctx.fillText(report.rows[i].start.slice(0,7),x(i),height-7);}
  const colors=["#758da5","#ff8d83","#71b8ff","#be8ee9","#eac36e","#5dd6b1","#f8a5c6","#8bdfef","#d5df83","#f3a16c"];
  $("legend").replaceChildren();
  for(const m of shown){
    const color=colors[allSeries.indexOf(m)];ctx.strokeStyle=color;ctx.lineWidth= m.id==="M5"?2.6:1.6;ctx.beginPath();m.data.forEach((v,i)=>i?ctx.lineTo(x(i),y(v)):ctx.moveTo(x(i),y(v)));ctx.stroke();
    const label=make("span","",m.id+" "+m.name);label.style.setProperty("--series-color",color);$("legend").append(label);
  }
}
async function runBacktest(e){
  e?.preventDefault();const button=$("run");button.disabled=true;button.textContent="Running…";$("error").hidden=true;$("status").textContent="Computing chronological holdout…";
  // Hide stale results until successful: source switching cannot mislabel an older report.
  $("panel").hidden=true;$("export").disabled=true;report=null;
  try{
    const body=numForm($("experiment"),["source","location"]);
    body.gbp_rate/=100;body.eur_rate/=100;
    render(await post("/api/backtest",body));$("status").textContent="Complete · "+new Date().toLocaleTimeString();
  }catch(e){$("error").textContent=e.message;$("error").hidden=false;$("status").textContent="Could not complete. Check settings or download real data first."}
  finally{button.disabled=false;button.textContent="Run backtest →"}
}
function csvQuote(x){return '"'+String(x??"").replaceAll('"','""')+'"'}
$("export").addEventListener("click",()=>{
  if(!report)return;
  const headers=["source","location","start","end","available","quote_date","settlement","rainfall","spot_start","spot_end","forward","trigger","liability_eur","gross_gbp","rolling_probability","tenor_years","post_quote_date","post_spot","post_forward"];
  for(const m of report.metrics)for(const k of ["notional","strike","hedge_pnl","fee","premium","initial_notional","post_notional","net_cost","fx_residual"])headers.push(m.id+"_"+k);
  const lines=[headers.map(csvQuote).join(",")];
  for(const r of report.rows){const flat={...r,source:report.source,location:report.location};for(const [id,s] of Object.entries(r.strategies))for(const [k,v] of Object.entries(s))flat[id+"_"+k]=v;lines.push(headers.map(h=>csvQuote(flat[h])).join(","))}
  const url=URL.createObjectURL(new Blob([lines.join("\n")],{type:"text/csv"})),a=make("a");a.href=url;a.download="hedgesure-"+report.source+"-backtest.csv";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
$("experiment").addEventListener("submit",runBacktest);
$("chartStrategy").addEventListener("change",drawChart);window.addEventListener("resize",drawChart);
$("settlement").addEventListener("submit",async e=>{
  e.preventDefault();const body=numForm($("settlement"));body.stable_failed=$("settlement").elements.stable_failed.checked;
  const target=$("settleResult");target.textContent="Evaluating…";
  try{const r=await post("/api/settlement",body);target.replaceChildren();
    for(const [label,value] of [["Bank fee",gbp(r.bank_cost)],["Stablecoin fee incl. loss",gbp(r.stable_cost)],["Selected rail",r.chosen],["Net payment expense",gbp(r.total_gbp)]]){
      const box=make("div");box.append(make("small","",label),make("strong","",value));target.append(box)
    }
    target.append(make("p","",r.warning));
  }catch(e){target.textContent=e.message}
});
runBacktest();
