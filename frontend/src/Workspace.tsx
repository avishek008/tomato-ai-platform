import {Answer,Comparison,type Result,type Trial} from "./Comparison"
import {useEffect,useState,type FormEvent,type ReactNode} from "react"
import {teams,type Team} from "./lib/api"
import "./workspace.css"

async function request(path:string,body?:object){
 const r=await fetch("/workspace/"+path,{method:body?"POST":"GET",body:body?JSON.stringify(body):undefined,
 headers:{Authorization:"Bearer workspace","Content-Type":"application/json"},cache:"no-store",redirect:"error",signal:AbortSignal.timeout(25000)})
 if(!r.ok)throw Error(({401:"Check your credentials or sign in again.",409:"Account or resource already exists.",422:"Check your input and workspace limits.",429:"Limit reached or worker busy. Try later."} as Record<number,string>)[r.status]||"Workspace unavailable. Try again.")
 return r.json()
}
function message(e:unknown){return e instanceof Error?e.message:"Request failed."}
export function Account({dashboard}:{dashboard:(rows:Team[],leave:()=>void)=>ReactNode}){
 const [rows,set]=useState<Team[]>(),[signup,mode]=useState(true),[busy,wait]=useState(true),[error,fail]=useState("")
 async function load(){set(await teams("workspace",AbortSignal.timeout(15000)))}
 useEffect(()=>{request("me").then(load).catch(e=>{if(!message(e).includes("credentials"))fail(message(e))}).finally(()=>wait(false))},[])
 async function submit(e:FormEvent<HTMLFormElement>){
  e.preventDefault();wait(true);fail("")
  try{await request(signup?"signup":"login",Object.fromEntries(new FormData(e.currentTarget)));await load()}
  catch(e){fail(message(e))}finally{wait(false)}
 }
 async function leave(){try{await request("logout",{});location.replace("/")}catch{alert("Sign out could not be confirmed. Retry before leaving this device.")}}
 if(rows)return dashboard(rows,leave)
 return <main className="wsentry ws">
  <section><div className="brand"><img src="/tomato.svg" alt=""/>Tomato <span>AI</span></div>
  <h1>One workspace for<br/>your AI gateway.</h1>
  <p>Issue a team key, set a spending limit and send a live request. Follow the trace from model selection to response.</p>
  <div className="wslinks"><a href="/refunds/">Try a simulated refund ↗</a><a href="/lab/">Explore A/B &amp; MCP ↗</a></div></section>
  <form onSubmit={submit}><h2>{signup?"Create your workspace":"Welcome back"}</h2>
  <p>{signup?"Your first team is included. Use synthetic test data.":"Sign in to manage your teams."}</p>
  {signup&&<label>Name<input name="name" autoComplete="name" required maxLength={64}/></label>}
  <label>Email<input type="email" name="email" required maxLength={254} autoComplete="email"/></label>
  <label>Password<input type="password" name="password" required minLength={12} maxLength={128} autoComplete={signup?"new-password":"current-password"} placeholder="At least 12 characters"/></label>
  {error&&<p role="alert">{error}</p>}
  <button disabled={busy}>{busy?"Connecting…":signup?"Create account →":"Sign in →"}</button>
  <button className="alt" disabled={busy} type="button" onClick={()=>{mode(!signup);fail("")}}>{signup?"Already registered? Sign in":"Create a new account"}</button>
  <a href="/#admin" onClick={e=>{e.preventDefault();location.hash="admin";location.reload()}}>Admin sign in</a>
  </form></main>
}
function answerText(content:unknown):string{
 if(typeof content==="string")return content
 if(!Array.isArray(content))return ""
 return content.map(part=>part?.type==="text"&&typeof part.text==="string"?part.text:"").join("")
}
async function stream(r:Response,append:(s:string)=>void,metadata:(row:{choices?:{finish_reason?:string}[],usage?:{total_tokens?:number}})=>void){
 if(!r.body)throw Error("No response body")
 const reader=r.body.pipeThrough(new TextDecoderStream()).getReader()
 let rest=""
 try{while(true){
  const {done,value}=await reader.read()
  rest+=value||""
  const lines=rest.split(/\r?\n/);rest=done?"":lines.pop()!
  for(const line of lines){
   if(!line.startsWith("data:"))continue
   const data=line.slice(5).trim()
   if(data==="[DONE]")return
   if(!data)continue
   const event=JSON.parse(data)
   if(event.error)throw Error("Stream interrupted. Check the trace.")
   metadata(event)
   const text=answerText(event.choices?.[0]?.delta?.content)
   if(text)append(text)
  }
  if(done)throw Error("Stream closed before completion.")
 }}finally{await reader.cancel()}
}
export function Tools({rows,leave}:{rows:Team[],leave:()=>void}){
 const [team,select]=useState(rows[0]?.id||""),[key,save]=useState(""),[reply,write]=useState(""),[status,note]=useState(""),[busy,wait]=useState(false)
 const [model,pick]=useState("auto"),[sse,toggle]=useState(false),[chaos,setFail]=useState(""),[rid,trace]=useState("")
 const [trial,choose]=useState(""),[ids,list]=useState<string[]>([]),[stats,show]=useState<Result>(),[names,label]=useState<Record<string,Trial>>({}),[secret,reveal]=useState("")
 const [err,fail]=useState("")
 const [warning,warn]=useState(""),[info,describe]=useState("")
 async function task(fn:()=>Promise<void>){wait(true);fail("");try{await fn()}catch(e){fail(message(e))}finally{wait(false)}}
 async function trials(){const all=await request("trials");list(all.filter((x:{team:string})=>x.team===team).map((x:{id:string})=>x.id))}
 useEffect(()=>{choose("");show(undefined);list([]);label({});reveal("");save("");trace("");write("");note("");warn("");describe("");void task(trials)},[team])
 useEffect(()=>{
  let live=true
  async function lookup(){
   for(const id of ids){
    if(!live)return
    try{
     const r:Result=await request("trials/"+id)
     if(live&&r.trial.team===team&&r.trial.id===id)label(prev=>({...prev,[id]:r.trial}))
    }catch{ /* Keep the ID selectable if a report is unavailable. */ }
    await new Promise(resolve=>setTimeout(resolve,300))
   }
  }
  void lookup()
  return ()=>{live=false}
 },[ids,team])
 const [receiving,receive]=useState(false)
 async function chat(form:FormData){
  if(!key.startsWith("tm_"))throw Error("Paste the team key issued under Teams.")
  if(!String(form.get("text")??"").trim())throw Error("Enter a message first.")
  receive(true);write("");note("Sending…");trace("");warn("");describe("")
  try{
  const headers:Record<string,string>={Authorization:"Bearer "+key,"Content-Type":"application/json"}
  if(chaos)headers["X-Tomato-Chaos"]="fail-provider="+chaos
  if(trial)headers["X-Tomato-Cohort"]=String(form.get("cohort"))
  const r=await fetch((trial?"/lab/trials/"+trial:"")+"/v1/chat/completions",{method:"POST",headers,credentials:"omit",redirect:"error",signal:AbortSignal.timeout(130000),
   body:JSON.stringify({model:trial?"auto":model,stream:!trial&&sse,temperature:0,max_tokens:512,messages:[{role:"user",content:form.get("text")}]})})
  const id=r.headers.get("X-Tomato-Request-ID")||""
  if(/^[a-f0-9-]{36}$/i.test(id))trace(id)
  note(["HTTP "+r.status,r.headers.get("X-Tomato-Provider"),trial?"Arm "+r.headers.get("X-Tomato-Arm"):"",r.headers.get("X-Tomato-Fallback")==="true"?"Fallback":""].filter(Boolean).join(" · "))
  if(!r.ok)throw Error(({401:"Check your API key.",403:"Review team access and blocked topics.",429:"Rate or budget limit reached.",503:"Provider unavailable."} as Record<number,string>)[r.status]||"Request failed.")
  let text="",finish="",tokens:number|undefined
  function metadata(row:{choices?:{finish_reason?:string}[],usage?:{total_tokens?:number}}){
   const reason=row?.choices?.[0]?.finish_reason
   if(reason&&["stop","length","tool_calls","content_filter","function_call"].includes(reason))finish=reason
   if(typeof row?.usage?.total_tokens==="number")tokens=row.usage.total_tokens
  }
  if(!trial&&sse)await stream(r,t=>{text+=t;write(text)},metadata)
  else{
   const row=await r.json()
   if(row?.error)throw Error("The gateway returned an error. Check the trace.")
   metadata(row)
   text=answerText(row?.choices?.[0]?.message?.content)
   write(text)
  }
  describe([finish&&"Finish reason: "+finish,tokens!=null?tokens+" total tokens":""].filter(Boolean).join(" · "))
  if(!text.trim()){
   write("")
   warn(finish==="length"?"The token limit was reached before a visible answer arrived. Try a shorter question.":"No visible answer was returned. Check the trace before sending another request.")
  }else if(finish==="length")warn("The answer reached the token limit and may be incomplete.")
  }catch(e){
   note(previous=>previous==="Sending…"?"Request interrupted":previous)
   warn(e instanceof SyntaxError?"The response could not be read. Check the trace.":message(e))
  }finally{receive(false)}
 }
 async function report(id=trial){
  const data:Result=await request("trials/"+id)
  if(data.trial.team!==team||data.trial.id!==id)throw Error("Check the selected experiment.")
  show(data);label(prev=>({...prev,[id]:data.trial}))
 }
 function jump(){
  const el=document.getElementById("experiments") as HTMLDetailsElement
  el.open=true;el.scrollIntoView({block:"start"})
 }
 const stopped=!!trial&&(stats?.trial.id===trial?!stats.trial.active:names[trial]?.active===0)
 const badge=!status?"":status==="Sending…"?"Sending":!status.startsWith("HTTP 200")?"Failed":
  receiving?"Receiving":warning?"Review answer":status.includes("Fallback")?"Fallback":"Success"

 return <div className="ws"><h1>Playground</h1>
 <p>Issue a key under Teams → Team &amp; keys, then paste it below. Live calls consume shared quota. Use synthetic data only.</p>
 {err&&<p role="alert">{err}</p>}
 <fieldset disabled={busy}><label>Team for experiments and MCP<select value={team} onChange={e=>select(e.target.value)}>{rows.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
 <button type="button" className="alt cmp-jump" onClick={jump}>A/B experiments ↓</button><div className="wsgrid"><form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void task(async()=>{await chat(f);if(trial)await report()})}}>
 <h2>Live request</h2>
 <label>Team key · determines billing<input type="password" autoComplete="off" placeholder="tm_…" value={key} onChange={e=>save(e.target.value.trim())} required/></label>
 <label>Experiment<select value={trial} onChange={e=>{const id=e.target.value;choose(id);show(undefined);write("");warn("");note("");trace("");describe("");if(id)void task(()=>report(id))}}><option value="">Standard gateway</option>{ids.map(id=><option key={id} value={id}>{names[id]?names[id].name+" · "+id.slice(0,6)+(names[id].active?"":" · Stopped"):id}</option>)}</select></label>
 {trial?<label>Stable cohort ID<input required name="cohort" defaultValue="sample-01" maxLength={96}/></label>:<label>Model<select value={model} onChange={e=>pick(e.target.value)}>{["auto","openai/gpt-oss-20b","liquid/lfm-3-1.7b:free"].map(x=><option key={x}>{x}</option>)}</select></label>}
 <label>Simulate outage<select value={chaos} onChange={e=>setFail(e.target.value)}><option value="">None</option><option value="openrouter">OpenRouter</option><option value="groq">Groq</option></select></label>
 {!trial&&<label><input type="checkbox" checked={sse} onChange={e=>toggle(e.target.checked)}/> Stream response</label>}
 <label>Message<textarea name="text" rows={3} required maxLength={4000} placeholder="Explain a circuit breaker in one sentence."/></label>
 <button disabled={stopped}>{stopped?"Experiment stopped":busy?"Working…":"Send request →"}</button></form>
 <section className="panel"><div className="cmp-head"><h2>Response</h2>{badge&&<span className={badge==="Success"?"ok":badge==="Fallback"?"fallback":badge==="Sending"||badge==="Receiving"?"":"bad"}>{badge}</span>}</div><p>{status||"Responses will appear here."}</p>{info&&<small>{info}</small>}{warning&&<p role="alert">{warning}</p>}<Answer text={reply}/>{trial&&<button className="alt" onClick={jump}>View comparison ↓</button>}
 {rid&&<><strong>Request ID</strong><pre>{rid}</pre><p>Open Traces with the same team key to inspect this request.</p></>}
 </section></div>
 <details id="experiments"><summary>A/B experiments</summary>
 {trial?<><button onClick={()=>task(()=>report())}>Refresh report</button> {!stopped&&<button className="alt" onClick={()=>task(async()=>{if(window.confirm("Stop this experiment? You can still view its report.")){await request("trials/"+trial+"/stop",{});await report()}})}>Stop experiment</button>}
 {stats&&<Comparison result={stats}/>}</>:<p>Choose an experiment in Live request or create one below.</p>}
 <details open={!trial}><summary>New experiment</summary>
 <form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void task(async()=>{const t=await request("trials",{team,name:f.get("name"),b_percent:Number(f.get("weight"))});choose(t.id);show(undefined);write("");warn("");note("");trace("");describe("");await trials();await report(t.id)})}}>
 <label>Name<input name="name" required pattern="[a-zA-Z0-9 ._\\-]+" maxLength={48} defaultValue="Model comparison"/></label>
 <label>Traffic to OpenRouter (%)<input type="number" min="0" max="100" name="weight" defaultValue="50" required/></label>
 <button>Create experiment</button></form>
 </details></details>
 <details><summary>Read-only MCP access</summary><p>Generate a 24-hour report key for the selected team. Replaces your previous report key. Save it in your MCP client as TOMATO_WORKSPACE_KEY.</p>
 <button onClick={()=>task(async()=>reveal((await request("report-key",{team})).key))}>Generate report key</button> <button className="alt" onClick={()=>task(async()=>{await request("report-key",{revoke:true});reveal("")})}>Revoke</button>
 {secret&&<input aria-label="Report key" readOnly value={secret} onFocus={e=>e.target.select()}/>}</details>
 <details><summary>Change password</summary><form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void task(async()=>{await request("password",Object.fromEntries(f));leave()})}}>
 <label>Current password<input type="password" autoComplete="current-password" name="current" required/></label>
 <label>New password<input type="password" autoComplete="new-password" name="password" minLength={12} maxLength={128} required/></label><button>Save and sign out</button></form></details>
 </fieldset></div>
}
