"use strict";
const $=id=>document.getElementById(id);
const el=(tag,txt,cls)=>{const n=document.createElement(tag);if(txt!==undefined&&txt!==null)n.textContent=txt;if(cls)n.className=cls;return n};
const gbp=x=>new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP",minimumFractionDigits:2,maximumFractionDigits:2}).format(x);
const line=x=>new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP",maximumFractionDigits:0}).format(x);
const num=x=>new Intl.NumberFormat("en-GB",{maximumFractionDigits:2}).format(x);
const pct=x=>num(x*100)+"%";
const policies={S0:"Bank only",S4:"Rolling routing",S5:"Buffered + stress-aware",S5B:"Buffer-only ablation"};
const definitions={
 S0:"All receipts use the bank rail.",
 S4:"Choose the route using known cash flows, projected shortfall and modeled cost.",
 S5:"S4 with £250 forecast headroom, a 100 bps forecast haircut floor and prior daily-low stress.",
 S5B:"S5 with £250 headroom, but without the additional prior-low forecast component or fixed floor."
};
let data,selected="S5",frontierSelected=null;
function set(id,text){$(id).textContent=text}
function badge(pass){return el("span",pass?"Pass":"Fail","pill "+(pass?"good":"bad"))}
function option(target,value,text){const o=el("option",text);o.value=value;target.append(o)}
function td(tr,text){tr.append(el("td",text))}
function bar(container,label,value,max,color){
 const row=el("div",null,"bar-row"), track=el("div",null,"bar-track"),fill=el("div",null,"bar-fill "+color);
 fill.style.width=(max>0?Math.max(0,Math.min(100,value/max*100)):0)+"%";track.append(fill);
 row.append(el("span",label,"bar-label"),track,el("span",gbp(value),"bar-number"));container.append(row);
}
function caseOf(id,l,lag,fee){return data.oos_cases.find(r=>r.id===id&&r.credit_limit_gbp===l&&r.bank_receipt_lag===lag&&r.stablecoin_fee_bps===fee)}
function showOverview(){
 const m=data.oos_manifest,p=data.oos_comparison.find(x=>x.primary);
 set("period",m.protocol.evaluation_cohorts.join(" to ")+" · 3 business days · 10 bps");
 set("primaryBankLine",line(p.benchmark_line_gbp));set("primaryS5Line",line(p.candidate_line_gbp));
 set("primaryBankPeak",gbp(p.benchmark_worst_peak_shortfall_gbp));set("primaryS5Peak",gbp(p.candidate_worst_peak_shortfall_gbp));
 set("primaryBankDays",p.benchmark_max_shortfall_days);set("primaryS5Days",p.candidate_max_shortfall_days);
 for(const [id,pass] of [["primaryBankPass",p.benchmark_feasible],["primaryS5Pass",p.candidate_feasible]]){
  const a=$(id);a.textContent=pass?"Feasible":"Not feasible";a.className="pill "+(pass?"good":"bad");
 }
 const c=data.oos_comparison.find(x=>x.comparison==="matched_3750"&&x.bank_receipt_lag===3&&x.stablecoin_fee_bps===10);
 set("matchedReduction",pct(1-c.candidate_worst_peak_shortfall_gbp/c.benchmark_worst_peak_shortfall_gbp));
 const bars=$("matchedBars");bars.replaceChildren();
 bar(bars,"S0",c.benchmark_worst_peak_shortfall_gbp,c.benchmark_worst_peak_shortfall_gbp,"red");
 bar(bars,"S5",c.candidate_worst_peak_shortfall_gbp,c.benchmark_worst_peak_shortfall_gbp,"green");
 set("matchedBankDays",c.benchmark_max_shortfall_days);set("matchedS5Days",c.candidate_max_shortfall_days);
 set("kCohorts",m.cohort_count);set("kPaths",m.policy_paths);set("kPass",data.oos_cases.filter(r=>r.all_three_feasible).length+"/"+m.settings);
 set("kDepeg",m.usd_receipt_days_low_below_0995+"/"+m.usd_receipt_days);set("kMin","Lowest receipt-day low: $"+m.lowest_usdc_low_on_receipt_date.toFixed(3));
}
function initFilters(){
 const m=data.oos_manifest.protocol;
 m.bank_lines_gbp.forEach(l=>option($("credit"),l,line(l)));
 m.terms.forEach(t=>option($("condition"),t.bank_lag+"|"+t.fee_bps,t.bank_lag+" business day"+(t.bank_lag===1?"":"s")+" · "+t.fee_bps+" bps"));
 $("credit").value="5125";$("condition").value="3|10";
 $("credit").addEventListener("change",renderScenario);$("condition").addEventListener("change",renderScenario);
 $("viewFive").addEventListener("click",()=>{$("credit").value="5125";$("condition").value="5|10";selected="S5";renderScenario();$("validation").scrollIntoView({behavior:"smooth"});$("condition").focus({preventScroll:true})});
}
function renderScenario(){
 const l=Number($("credit").value),[lag,fee]=$("condition").value.split("|").map(Number);
 const rows=data.oos_cases.filter(r=>r.credit_limit_gbp===l&&r.bank_receipt_lag===lag&&r.stablecoin_fee_bps===fee);
 set("scenarioPass",rows.filter(r=>r.all_three_feasible).length+"/"+rows.length);
 const tbody=$("scenarioRows");tbody.replaceChildren();
 rows.forEach(r=>{
  const tr=el("tr");if(r.id===selected)tr.className="selected";
  const cell=el("td"),btn=el("button",r.id+" · "+policies[r.id],"policy-button");btn.type="button";btn.setAttribute("aria-pressed",String(r.id===selected));
  btn.addEventListener("click",()=>{selected=r.id;renderScenario();const b=[...$("scenarioRows").querySelectorAll("button")].find(x=>x.textContent.startsWith(r.id+" ·"));if(b)b.focus()});cell.append(btn);tr.append(cell);
  const status=el("td");status.append(badge(r.all_three_feasible));tr.append(status);
  td(tr,gbp(r.worst_scenario_cost_gbp));td(tr,r.max_scenario_shortfall_days);td(tr,gbp(r.worst_peak_shortfall_gbp));td(tr,r.low_stable_receipts);td(tr,gbp(r.low_haircut_loss_gbp));tbody.append(tr);
 });
 const bars=$("shortfallBars");bars.replaceChildren();const max=Math.max(...rows.map(r=>r.worst_peak_shortfall_gbp),1);rows.forEach(r=>bar(bars,r.id,r.worst_peak_shortfall_gbp,max,r.all_three_feasible?"green":"red"));
 const r=rows.find(r=>r.id===selected)||rows[0];set("policyDetailTitle",r.id+" · Valuation detail");set("policyDescription",definitions[r.id]);
 const v=$("valuationRows");v.replaceChildren();
 [["Par control","par"],["Historical close","close"],["Daily-low stress","low"]].forEach(([name,key])=>{
  const a=el("div",null,"valuation-row");a.append(el("span",name),badge(r[key+"_feasible"]),el("b",gbp(r[key+"_cost_gbp"])));v.append(a);
 });
}
function renderFive(){
 const a=caseOf("S4",5125,5,10),b=caseOf("S5",5125,5,10);
 set("fiveReceipts",a.low_stable_receipts+" → "+b.low_stable_receipts);
 set("fiveHaircut",gbp(a.low_haircut_loss_gbp)+" → "+gbp(b.low_haircut_loss_gbp));
 set("fiveCost",gbp(a.worst_scenario_cost_gbp)+" → "+gbp(b.worst_scenario_cost_gbp));
 set("fiveDaySummary","S4, S5 and S5B all remained feasible. Relative to S4, S5 uses fewer stablecoin receipts under the low valuation and reduces modeled cost by "+gbp(a.worst_scenario_cost_gbp-b.worst_scenario_cost_gbp)+". No receipt date crossed $0.995 in this holdout.");
}
function showFrontierDetail(r,button){
 if(frontierSelected)frontierSelected.setAttribute("aria-pressed","false");frontierSelected=button;button.setAttribute("aria-pressed","true");
 set("frontierDetail",r.id+" · "+line(r.credit_limit_gbp)+" · "+(r.all_three_feasible?"All three feasible":"Not jointly feasible")+" · Worst modeled cost "+gbp(r.worst_scenario_cost_gbp)+" · Maximum shortfall days "+r.max_scenario_shortfall_days+" · Peak shortfall "+gbp(r.worst_peak_shortfall_gbp)+". Development sample only.");
}
function renderFrontier(){
 const rows=data.development_cases.filter(r=>r.stages.split(";").includes("capacity")),out=$("frontier");out.replaceChildren();
 ["S0","S4","S5"].forEach(id=>{
  const rr=rows.filter(r=>r.id===id).sort((a,b)=>a.credit_limit_gbp-b.credit_limit_gbp),row=el("div",null,"frontier-grid-row");row.append(el("strong",id));
  rr.forEach(r=>{const b=el("button",r.all_three_feasible?"✓":"×","frontier-cell "+(r.all_three_feasible?"pass":""));b.type="button";b.title=id+" "+line(r.credit_limit_gbp)+": "+(r.all_three_feasible?"pass":"fail");b.setAttribute("aria-label",b.title);b.setAttribute("aria-pressed","false");b.addEventListener("click",()=>showFrontierDetail(r,b));row.append(b);if(id==="S5"&&r.credit_limit_gbp===3750)showFrontierDetail(r,b)});out.append(row);
 });
 const sum=$("frontierSummary");sum.replaceChildren();data.development_capacity.forEach(r=>{
  const tr=el("tr");td(tr,r.id);td(tr,r.all_three_feasible_count+"/25");td(tr,line(r.minimum_line_all_three_gbp));td(tr,line(r.upper_tail_floor_all_three_gbp));td(tr,gbp(r.lowest_tested_worst_cost_gbp)+" at "+line(r.line_at_lowest_worst_cost_gbp));sum.append(tr);
 });
 const a=$("ablationRows");a.replaceChildren();
 const variants=[[0,0,false,"No buffer, no extra stress"],[125,100,true,"£125 buffer, default stress"],[250,100,true,"£250 buffer, default stress"],[500,100,true,"£500 buffer, default stress"],[250,0,false,"£250 buffer only"]];
 variants.forEach(([buffer,floor,low,label])=>{
  const r=data.development_cases.filter(x=>x.id==="S5"&&x.stages.split(";").includes("guardrails")&&x.risk_buffer_gbp===buffer&&x.risk_floor_bps===floor&&x.use_prior_low_forecast===low);
  const row=el("div",null,"ablation-row");row.append(el("span",label),el("span",r.filter(x=>x.all_three_feasible).length+"/"+r.length,"pill "+(r.every(x=>x.all_three_feasible)?"good":"bad")));a.append(row);
 });
}
function renderAudit(){
 const names={frozen_protocol_match:"Frozen protocol hash matched",engine_hashes_match:"Model code checksums matched",price_hash_match:"Kraken daily input hash matched",case_grid_match:"Prespecified case grid complete",comparison_reconciled:"Primary and secondary comparisons reconciled",frontier_reconciled:"Development frontier reconciled"};
 const list=$("checkList");list.replaceChildren();Object.entries(names).forEach(([k,v])=>{const row=el("div",null,"check-row");row.append(el("span",data.checks[k]?"✓":"×","check-icon"),el("span",v));list.append(row)});
 const m=data.oos_manifest;
 const rows=[["Source","Real historical inputs; simulated settlement"],["Locations",m.protocol.locations.split(",").join(", ")],["Training cutoff",m.protocol.training_cutoff_exclusive+" (exclusive)"],["Calendar ledger",m.calendar_start+" – "+m.calendar_end],["Stress mark","Daily USDC/USD low"],["Protocol",m.protocol.protocol_id],["Prior ledger end",m.prior_ledger_end],["New source prefix",m.input_cache.prefix_preserved?"Preserved":"Not verified"]];
 const scope=$("scope");rows.forEach(([k,v])=>scope.append(el("dt",k),el("dd",v)));
 const files=$("fileList");data.files.forEach(f=>{const r=el("div",null,"file-row"),a=el("a",f.name+" ↓");a.href="evidence-data/"+f.name;a.download=f.name;const code=el("code","SHA-256 "+f.sha256.slice(0,16)+"…");code.title=f.sha256;r.append(a,code);files.append(r)});
}
async function init(){
 try{
  const r=await fetch("evidence-data/snapshot.json",{cache:"no-store"});if(!r.ok)throw new Error("Snapshot unavailable ("+r.status+")");
  data=await r.json();if(data.schema_version!==1||data.oos_manifest.source!=="real"||!data.oos_manifest.complete)throw new Error("Invalid evidence snapshot");
  showOverview();initFilters();renderScenario();renderFive();renderFrontier();renderAudit();
  $("loading").hidden=true;$("dashboard").hidden=false;$("details").hidden=false;
 }catch(e){$("loading").hidden=true;$("error").textContent="Could not load the verified evidence. Start the local server in the project directory. "+e.message;$("error").hidden=false}
}
document.querySelectorAll(".nav-link").forEach(a=>a.addEventListener("click",()=>{document.querySelectorAll(".nav-link").forEach(x=>x.classList.toggle("active",x===a))}));
init();
