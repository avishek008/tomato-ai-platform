"use strict";
const el=id=>document.getElementById(id);
let token="",version=0;
const node=(tag,text)=>{const n=document.createElement(tag);n.textContent=text;return n};
async function api(path,body,priv=true){
 const headers={};
 if(priv && token)headers.Authorization="Bearer "+token;
 if(body)headers["Content-Type"]="application/json";
 const r=await fetch(path,{headers,method:body?"POST":"GET",body:body?JSON.stringify(body):undefined,redirect:"error",cache:"no-store"});
 if(!r.ok)throw Error("HTTP "+r.status+" · Check access and input.");
 return r.json();
}
function action(fn){return async e=>{e?.preventDefault();el("notice").textContent="";try{await fn()}catch(err){el("notice").textContent=err.message}}}
function card(arm,a,weight){
 const box=node("article","");
 box.append(node("h2",arm+" · "+(arm==="A"?"Groq":"OpenRouter")+" · "+weight+"%"),node("p",a.model));
 const dl=node("dl","");
 const fmt=(n,unit)=>n==null?"—":n+unit;
 const fields=[["Assigned",a.requests],["Completed",a.completed],["Success rate",fmt(a.success_pct,"%")],["P50 latency",fmt(a.p50_ms," ms")],["P95 latency",fmt(a.p95_ms," ms")],["Fallbacks",a.fallbacks],["Served by Groq",a.served_by.groq],["Served by OpenRouter",a.served_by.openrouter],["Settled tokens",a.settled_tokens],["Settled cost","₹"+a.settled_inr],["Unresolved attempts",a.unresolved_attempts],["Unfinished requests",a.unfinished],["Successes without ledger",a.missing_ledger]];
 for(const [label,value] of fields){const row=node("div","");row.append(node("dt",label),node("dd",value));dl.append(row)}
 box.append(dl);return box;
}
async function load(){
 const v=++version,id=el("choice").value;
 const d=id&&token?await api("/lab/trials/"+id):await api("/lab/demo",null,false);
 if(v!==version)return;
 const split=d.trial?.b_percent??50;
 el("caption").textContent=d.trial?d.trial.name+" · "+(d.trial.active?"Active":"Stopped"):"Read-only · Synthetic traffic · 50/50 split";
 el("arms").replaceChildren(card("A",d.arms.A,100-split),card("B",d.arms.B,split));
 el("stop").disabled=!d.trial?.active;
 el("path").textContent=d.trial?"POST /lab/trials/"+id+"/v1/chat/completions · Team Bearer key + X-Tomato-Cohort":"";
 el("note").textContent=d.arms.A.requests+d.arms.B.requests?"Updated "+new Date().toLocaleTimeString()+" · Refresh for new results.":"No requests recorded yet.";
}
async function list(target){
 const rows=await api("/lab/trials");
 el("choice").replaceChildren(new Option("Public demo",""),...rows.map(r=>new Option(r.name+" · "+r.id.slice(0,8),r.id)));
 el("choice").value=target||"";
 await load();
}
el("ab").onclick=()=>switchTab(false);
el("mcp").onclick=()=>switchTab(true);
function switchTab(tools){el("results").hidden=tools;el("tools").hidden=!tools;el("ab").setAttribute("aria-pressed",String(!tools));el("mcp").setAttribute("aria-pressed",String(tools))}
el("auth").onclick=()=>{if(token){location.reload();return}el("login").hidden=!el("login").hidden;el("token").focus()};
el("login").onsubmit=action(async()=>{
 token=el("token").value.trim();el("token").value="";
 try{
 const teams=[];let cursor;
 do{const page=await api("/api/admin/teams?limit=100"+(cursor?"&cursor="+encodeURIComponent(cursor):""));
 teams.push(...page.items);cursor=page.next_cursor}while(cursor);
 el("team").replaceChildren(...teams.filter(t=>t.is_active).map(t=>new Option(t.name+" · "+t.id.slice(0,8),t.id)));
 await list();el("auth").textContent="Sign out";el("login").hidden=true;el("manage").hidden=false;switchTab(false)
 }catch(e){token="";throw e}
});
el("create").onsubmit=action(async()=>{
 const r=await api("/lab/trials",{team:el("team").value,name:el("name").value,b_percent:Number(el("weight").value)});
 await list(r.id);
});
el("stop").onclick=action(async()=>{const id=el("choice").value;if(id&&confirm("Stop routing new requests to this experiment?")){await api("/lab/trials/"+id+"/stop",{});await load()}});
el("choice").onchange=el("refresh").onclick=action(load);
for(const [id,url] of [["demo","/lab/demo"],["discover","/api/eval/providers"]]){
 el(id).onclick=action(async()=>{el("output").textContent=JSON.stringify(await api(url,null,false),null,2)});
}
action(load)();
