import {useEffect, useRef, useState} from "react"
import {Activity, KeyRound, Search, X} from "lucide-react"
import {Button} from "./components/ui/button"
import {filters, pagePath, traceError, tracePath} from "./lib/traces.mjs"
import "./traces.css"

type Trace = {
  route?: {attempt:number;provider:string;model:string;status:string}[]
  settled_tokens?:number|null; settled_inr?:string|null; accounting?:string
  request_id:string; ended_at:string; outcome:string; http_status:number|null
  duration_ms:number; provider:string|null; cache:string|null
  streaming:boolean; fallback:boolean; attempts:number
}
type Stats = {total:number; successes:number; p95_ms:number|null; fallbacks:number; cache_hits:number}
type Page = {items:Trace[]; next_cursor:string|null}
const choices:Record<string,string[]> = {
  provider:["mock-primary","mock-secondary","groq","gemini","openrouter"],
  outcome:["success","rejected","error","cancelled"],
  cache:["HIT","MISS","BYPASS"], streaming:["true","false"], fallback:["true","false"]
}
const ms=(n:number|null)=>n==null?"—":Number(n.toFixed(2))+" ms"
class Notice extends Error {}

export default function TraceExplorer(){
  const input=useRef<HTMLInputElement>(null)
  const key=useRef("")
  const task=useRef<AbortController|null>(null)
  const [connected,connect]=useState(false)
  const [busy,wait]=useState(false)
  const [error,fail]=useState("")
  const [query,setQuery]=useState("")
  const [id,setId]=useState("")
  const [detail,show]=useState<Trace>()
  const [page,setPage]=useState<Page>()
  const [stats,setStats]=useState<Stats>()
  useEffect(()=>()=>{task.current?.abort();key.current=""},[])

  function clear(){
    task.current?.abort();key.current=""
    connect(false);wait(false);fail("");setQuery("");setPage(undefined)
    setStats(undefined);show(undefined);setId("")
    if(input.current)input.current.value=""
  }
  async function run(kind:"list"|"more"|"detail", path:string){
    task.current?.abort()
    const controller=new AbortController()
    task.current=controller
    const signal=AbortSignal.any([controller.signal,AbortSignal.timeout(15000)])
    wait(true);fail("");show(undefined)
    async function read(url:string){
      const r=await fetch(url,{signal,headers:{Authorization:"Bearer "+key.current},
        redirect:"error",cache:"no-store",credentials:"omit"})
      if(!r.ok){
        if([401,403].includes(r.status)&&!controller.signal.aborted){
          clear();fail(traceError(r.status))
        }
        throw new Notice(traceError(r.status))
      }
      if(!r.headers.get("content-type")?.includes("application/json"))throw Error()
      return r.json()
    }
    try{
      if(kind==="detail"){
        const data=await read(path)
        if(!controller.signal.aborted)show(data)
      }else if(kind==="more"&&page){
        const data:Page=await read(pagePath(query,page.next_cursor))
        if(!controller.signal.aborted)setPage({...data,items:[...page.items,...data.items]})
      }else{
        setStats(undefined);setPage(undefined)
        const data:Page=await read(pagePath(path,null))
        if(controller.signal.aborted)return
        connect(true);setPage(data);setQuery(path)
        const summary=await read("/v1/traces/summary?"+path)
        if(!controller.signal.aborted)setStats(summary)
      }
    }catch(e){
      if(!controller.signal.aborted)fail(e instanceof Notice?e.message:traceError(0))
    }finally{
      if(!controller.signal.aborted)wait(false)
    }
  }
  function lookup(value:string){
    try{void run("detail",tracePath(value))}
    catch{show(undefined);fail("Enter a request UUID from Case results.")}
  }
  return <section className="explorer">
    <div className="headline">
      <div><h1>Request traces</h1><p>Gateway activity for one API key. Times are local.</p></div>
      {connected&&<Button variant="outline" onClick={clear}>Disconnect key</Button>}
    </div>
    {!connected?<form className="card access" onSubmit={e=>{
      e.preventDefault()
      const value=input.current!.value.trim()
      if(!value.startsWith("tm_")||/\s/.test(value)){fail("Enter the team API key used for the requests.");return}
      key.current=value
      void run("list",filters({days:1}))
    }}>
      <KeyRound size={21}/><h2>Connect a team key</h2>
      <p>Use the same key the evaluation worker used. Leaving Traces clears the key. Each search uses the gateway rate limit.</p>
      <label>Team API key<input ref={input} required type="password" autoComplete="off" placeholder="tm_…" disabled={busy}/></label>
      <Button disabled={busy}><Activity size={16}/>View traces</Button>
    </form>:<>
      <form className="card traceFilters" onSubmit={e=>{
        e.preventDefault()
        const data=Object.fromEntries(new FormData(e.currentTarget))
        void run("list",filters(data))
      }} onChange={()=>{setStats(undefined);setPage(undefined);show(undefined);fail("")}}>
        <label>Period<select name="days" disabled={busy}><option value="1">Last 24 hours</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option></select></label>
        {Object.entries(choices).map(([k,options])=><label key={k}>{k}
          <select name={k} disabled={busy}><option value="">All</option>
            {options.map(s=><option key={s} value={s}>{s==="true"?"Yes":s==="false"?"No":s}</option>)}
          </select></label>)}
        <Button disabled={busy}>Search</Button>
      </form>
      {stats&&<div className="kpis">{[
        ["Requests",stats.total],["Successful",stats.successes],["P95 latency",ms(stats.p95_ms)],
        ["Cache hits",stats.cache_hits],["Fallbacks",stats.fallbacks]
      ].map(([title,v])=><div key={title} className="card kpi"><div>{title}</div><strong>{v}</strong></div>)}</div>}
      <form className="findTrace" onSubmit={e=>{e.preventDefault();lookup(id)}}>
        <input aria-label="Request ID" value={id} onChange={e=>{setId(e.target.value);show(undefined);fail("")}}
          placeholder="Request ID from Case results · ignores filters" disabled={busy}/>
        <Button disabled={busy} variant="outline"><Search size={15}/>Find trace</Button>
      </form>
    </>}
    {error&&<p role="alert">{error}</p>}
    {busy&&<p role="status">Loading traces…</p>}
    {detail&&<article className="card traceDetail">
      <Button variant="ghost" size="icon" aria-label="Close details" onClick={()=>show(undefined)}><X size={16}/></Button>
      <h2>Request details</h2><p>{detail.request_id}</p>
      <dl>{[["Ended",new Date(detail.ended_at).toLocaleString()],["Outcome",detail.outcome],["HTTP status",detail.http_status],
        ["Provider",detail.provider],["Duration",ms(detail.duration_ms)],["Attempts",detail.attempts],["Cache",detail.cache],
        ["Streaming",detail.streaming?"Yes":"No"],["Fallback",detail.fallback?"Yes":"No"]].map(([k,v])=>
        <div key={k}><dt>{k}</dt><dd>{v??"—"}</dd></div>)}</dl>
      <section style={{borderTop:"1px solid #e5e7eb",marginTop:18,paddingTop:16,overflowWrap:"anywhere"}}>
        <h3>Provider route</h3>
        {detail.route?.length ? <ol style={{padding:0,listStyle:"none"}}>{detail.route.map(a=>
          <li key={a.attempt} style={{padding:"6px 0"}}><strong>{a.attempt} · {a.provider}</strong> · {a.model} · {a.status.replaceAll("_"," ")}</li>
        )}</ol> : <p>{detail.cache==="HIT"?"Cache hit":"No recorded provider route"}</p>}
        <dl>
          <div><dt>Settled tokens</dt><dd>{detail.settled_tokens==null?"—":detail.settled_tokens.toLocaleString("en-IN")}</dd></div>
          <div><dt>Settled cost</dt><dd>{detail.settled_inr==null?"—":"₹"+detail.settled_inr.replace(/(\.\d*?)0+$/,"$1").replace(/\.$/,"")}</dd></div>
        </dl>
        {detail.accounting==="partial"&&<p role="status">Incomplete accounting. Only settled usage is shown.</p>}
        {(!detail.accounting||detail.accounting==="unavailable")&&<p>Usage unavailable. A missing record does not imply zero cost.</p>}
      </section>
    </article>}
    {page&&<div className="card scroll">
      {!page.items.length?<p className="empty">No matching requests for this key and period.</p>:
      <table><thead><tr>{["Request ID","Ended","Provider","Outcome","HTTP","Duration","Cache","Attempts"].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{page.items.map(t=><tr key={t.request_id}>
        <td><button disabled={busy} title={t.request_id} onClick={()=>{setId(t.request_id);lookup(t.request_id);window.scrollTo(0,0)}}>{t.request_id.slice(0,12)}…</button></td>
        <td>{new Date(t.ended_at).toLocaleString()}</td><td>{t.provider??"—"}</td>
        <td><span className={t.outcome==="success"?"badge":"badge off"}>{t.outcome}</span></td>
        <td>{t.http_status??"—"}</td><td>{ms(t.duration_ms)}</td><td>{t.cache??"—"}</td><td>{t.attempts}</td>
      </tr>)}</tbody></table>}
      {page.next_cursor&&<Button className="m-3" disabled={busy} variant="outline" onClick={()=>run("more","")}>Show more</Button>}
    </div>}
  </section>
}
