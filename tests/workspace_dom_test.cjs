// Minimal deterministic DOM port for browser-independent UI behavior testing.
// Not a rendering, browser or accessibility audit.
const fs=require("fs"),vm=require("vm"),assert=require("assert"),path=require("path");
const root=path.resolve(__dirname,".."),html=fs.readFileSync(path.join(root,"web/index.html"),"utf8");
class Element{
 constructor(tag="div"){this.tag=tag;this.children=[];this.attrs={};this.style={};this.events={};this.className="";this.value="";this.hidden=true;this._text="";this.classList={toggle:()=>{}}}
 set textContent(v){this._text=String(v);this.children=[]}get textContent(){return this._text+this.children.map(x=>x.textContent).join("")}
 append(...args){this.children.push(...args)}replaceChildren(...args){this.children=args;this._text=""}
 setAttribute(k,v){this.attrs[k]=String(v)}addEventListener(k,fn){this.events[k]=fn}
 querySelectorAll(tag){return this.children.flatMap(c=>[...(c.tag===tag?[c]:[]),...c.querySelectorAll(tag)])}
 focus(){}scrollIntoView(){}
 click(){if(this.events.click)this.events.click()}
}
const by={};for(const [,id] of html.matchAll(/\bid="([^"]+)"/g))by[id]=new Element();
const snapshot=JSON.parse(fs.readFileSync(path.join(root,"web/evidence-data/snapshot.json"),"utf8"));
const document={getElementById:id=>{assert(by[id],id+" missing");return by[id]},createElement:tag=>new Element(tag),querySelectorAll:()=>[]};
const sandbox={document,fetch:async()=>({ok:true,json:async()=>snapshot}),Intl,console};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(root,"web/workspace.js"),"utf8"),sandbox);
setImmediate(()=>{
 assert.strictEqual(by.dashboard.hidden,false,by.error.textContent);
 assert.strictEqual(by.kPass.textContent,"12/32");
 assert.strictEqual(by.scenarioPass.textContent,"3/4");
 assert.strictEqual(by.matchedReduction.textContent,"78.76%");
 assert.strictEqual(by.scenarioRows.children.length,4);
 assert.strictEqual(by.frontier.querySelectorAll("button").length,75);
 assert.strictEqual(by.ablationRows.children.length,5);
 by.credit.value="3750";by.credit.events.change();assert.strictEqual(by.scenarioPass.textContent,"0/4");
 by.viewFive.click();assert.strictEqual(by.credit.value,"5125");assert.strictEqual(by.condition.value,"5|10");
 assert(by.scenarioRows.textContent.includes("£176.35"));
 const s4=by.scenarioRows.querySelectorAll("button").find(x=>x.textContent==="S4 · Rolling routing");s4.click();
 assert.strictEqual(by.policyDetailTitle.textContent,"S4 · Valuation detail");
 assert(by.valuationRows.textContent.includes("£181.55"));
 const cell=by.frontier.querySelectorAll("button").find(x=>x.title==="S5 £3,625: pass");cell.click();
 assert(by.frontierDetail.textContent.includes("£3,625"));
 assert.strictEqual(by.fileList.children.length,6);
 console.log("Workspace DOM logic passed: data binding, filters, policy & frontier selections, source file links");
});
