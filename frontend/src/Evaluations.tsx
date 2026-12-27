import {useEffect,useState} from "react"
import type {Team} from "./lib/api"
import {Button} from "./components/ui/button"
import {plan,mockAnswer} from "./lib/evaluations.mjs"
import "./evaluations.css"

type Props={team:Team;prompt:{id:string;slug:string;latest_version:number};token:string;expire:()=>void;back:()=>void;lock:(b:boolean)=>void}
type Case={values:Record<string,string>;expected:string}
type Row={id:string;status:string;created_at:string}
type Job=Row & {versions:number[];models:string[];planned_calls:number;case_count:number}
type Group={version:number;model:string;accuracy:number;passed:number;total:number;mismatches:number;errors:number}
type Score={version:number;model:string;case_key:string;outcome:string;elapsed_ms:number;request_id:string|null}
type Results={summary:Group[];items:Score[]}
class Notice extends Error {}

export default function Evaluations({team,prompt,token,expire,back,lock}:Props){
  const latest=prompt.latest_version
  const [versions,setVersions]=useState(latest>1?[latest-1,latest].join(", "):String(latest))
  const [models,setModels]=useState("mock-model")
  const [max,setMax]=useState("128")
  const [fields,setFields]=useState<string[]>([])
  const [cases,setCases]=useState<Case[]>([])
  const [rows,setRows]=useState<Row[]>([])
  const [cursor,setCursor]=useState<string|null>(null)
  const [job,setJob]=useState<Job>()
  const [results,setResults]=useState<Results>()
  const [error,fail]=useState("")
  const [busy,wait]=useState(true)
  const [mode,view]=useState("list")
  const path=(token==="workspace"?"/workspace/teams/":"/api/admin/teams/")+team.id
  const jobs="/evaluations"
  const revisions="/prompts/"+prompt.id+"/versions/"

  async function api(url:string,data?:unknown,signal?:AbortSignal){
    const timeout=AbortSignal.timeout(15000)
    const res=await fetch(path+url,{
      method:data?"POST":"GET",body:data?JSON.stringify(data):undefined,
      headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},
      redirect:"error",cache:"no-store",signal:signal?AbortSignal.any([signal,timeout]):timeout
    })
    if(res.status===401){expire();throw new Notice("Session expired.")}
    if(res.status===409)throw new Notice("Team or job status changed. Refresh before retrying.")
    if(res.status===422)throw new Notice("Check variables, expected answers and version compatibility.")
    if(!res.ok)throw Error()
    return res.json()
  }
  async function run(work:()=>Promise<void>,signal?:AbortSignal){
    wait(true);lock(true);fail("")
    try{await work()}
    catch(e){if(!signal?.aborted)fail(e instanceof Notice?e.message:"Result unconfirmed. Check job history before submitting again.")}
    finally{if(!signal?.aborted){wait(false);lock(false)}}
  }
  async function list(after:string|null=null,signal?:AbortSignal){
    const page=await api(jobs+"?prompt_id="+prompt.id+(after?"&cursor="+encodeURIComponent(after):""),undefined,signal)
    if(signal?.aborted)return
    setRows(old=>after?[...old,...page.items]:page.items)
    setCursor(page.next_cursor);view("list")
  }
  useEffect(()=>{
    const c=new AbortController()
    void run(()=>list(null,c.signal),c.signal)
    return ()=>c.abort()
  },[])
  async function detail(id:string){
    const data:Job=await api(jobs+"/"+id)
    setJob(data);setResults(undefined);view("job")
    if(data.status==="completed")setResults(await api(jobs+"/"+id+"/results"))
  }
  function blank(keys:string[]):Case{
    return {values:Object.fromEntries(keys.map(k=>[k,""])),expected:""}
  }
  async function setup(){
    const {variables}=await api(revisions+latest)
    setFields(variables);setCases([blank(variables)]);view("form")
  }
  function update(i:number,c:Case){setCases(old=>old.map((v,n)=>n===i?c:v))}
  async function example(i:number,c:Case){
    const {messages}=await api(revisions+latest+"/preview",{values:c.values})
    const answer=mockAnswer(messages)
    if(answer.length>4096||answer.trim().split(/\s+/).length>Number(max))
      throw new Notice("Shorten the sample or increase the output limit.")
    update(i,{...c,expected:answer})
  }
  async function submit(){
    let p
    try{p=plan(versions,models,max,cases,latest)}
    catch(e){throw new Notice((e as Error).message)}
    const count=p.versions.length*p.models.length*p.cases.length
    if(!window.confirm("Queue "+count+" gateway calls for "+team.name+"? The worker controls live billing. Case data is stored."))return
    const created=await api(jobs,{prompt_id:prompt.id,plan:p})
    setCases([]);setJob(created);setResults(undefined);view("job")
  }
  return <fieldset className="evals" disabled={busy}>
    <div className="actions">
      <Button size="sm" variant="outline" onClick={mode==="list"?back:()=>run(()=>list())}>{mode==="list"?"Back to prompt":"Job history"}</Button>
      {mode!=="form"&&<Button variant="outline" size="sm" onClick={()=>run(()=>mode==="job"&&job?detail(job.id):list())}>Refresh</Button>}
      {mode==="list"&&<Button size="sm" disabled={!team.is_active} onClick={()=>run(setup)}>New evaluation</Button>}
    </div>
    <h3>Evaluations · {prompt.slug}</h3>
    {mode==="list"&&<>
      {!rows.length&&!busy&&!error&&<p>No jobs for this prompt yet.</p>}
      {rows.map(r=><button className="entry" key={r.id} onClick={()=>run(()=>detail(r.id))}>
        <strong>{r.status}</strong> · {new Date(r.created_at).toLocaleString()}<small>{r.id}</small>
      </button>)}
      {cursor&&<Button variant="outline" onClick={()=>run(()=>list(cursor))}>Show more</Button>}
    </>}
    {mode==="form"&&<>
      <p>Use synthetic cases. All selected versions must accept the same variables as v{latest}. Separate entries with commas.</p>
      <label>Versions<input value={versions} onChange={e=>setVersions(e.target.value)}/></label>
      {token==="workspace"&&<p>Mock gateway · 8 calls per job · 512 output tokens maximum · one job at a time</p>}<label>Fixed models<input readOnly={token==="workspace"} value={models} onChange={e=>setModels(e.target.value)}/></label>
      <label>Max output tokens<input inputMode="numeric" value={max} onChange={e=>setMax(e.target.value)}/></label>
      {cases.map((c,i)=><section className="case" key={i}>
        <b>Case {i+1}</b>
        {fields.map(k=><label key={k}>{k}<input maxLength={8192} value={c.values[k]} onChange={e=>update(i,{values:{...c.values,[k]:e.target.value},expected:""})}/></label>)}
        <label>Expected answer<textarea rows={3} maxLength={4096} value={c.expected} onChange={e=>update(i,{...c,expected:e.target.value})}/></label>
        <div className="actions">
          {models.trim()==="mock-model"&&<Button size="sm" variant="outline" onClick={()=>run(()=>example(i,c))}>Use v{latest} mock echo</Button>}
          {cases.length>1&&<Button variant="ghost" size="sm" onClick={()=>setCases(cases.filter((_,j)=>i!==j))}>Remove case</Button>}
        </div>
      </section>)}
      <small>Exact match after trimming. Mock echo checks the workflow only. A live worker can incur charges.</small>
      <div className="actions"><Button variant="outline" disabled={cases.length>=100} onClick={()=>setCases([...cases,blank(fields)])}>Add case</Button>
      <Button onClick={()=>run(submit)}>Queue evaluation</Button></div>
    </>}
    {mode==="job"&&job&&<>
      <h4>{job.status}</h4><small>{job.id}</small>
      <p>v{job.versions.join(", v")} · {job.models.join(", ")} · {job.planned_calls} planned calls</p>
      {["queued","running"].includes(job.status)&&<>
        <p>{"workspace"===token?"The worker runs automatically. Refresh to check progress.":"Run the team worker and refresh to check progress."}</p>
        <Button variant="outline" onClick={()=>{if(window.confirm("Cancel this evaluation?"))void run(async()=>{
          setJob(await api(jobs+"/"+job.id+"/cancel",{}))
        })}}>Cancel job</Button>
      </>}
      {results&&<>
        <h3>Exact match</h3>
        {results.summary.map(g=><section className="case" key={g.version+":"+g.model}>
          <b>v{g.version} · {g.model}</b> — {g.passed}/{g.total} passed ({(100*g.accuracy).toFixed(1)}%)
          <progress value={g.accuracy} max={1} aria-label="Accuracy"/>
          <small>{g.mismatches} mismatches · {g.errors} errors</small>
        </section>)}
        <details><summary>Case results ({results.items.length})</summary>
          {results.items.map((r,i)=><section key={i} className="case">
            <b>{r.case_key} · v{r.version} · {r.model}</b>
            <small>{r.outcome} · {r.elapsed_ms} ms</small><small>{r.request_id??"No request ID"}</small>
          </section>)}
        </details>
      </>}
    </>}
    {busy&&<p role="status">Working…</p>}
    {error&&<p role="alert">{error}</p>}
  </fieldset>
}
