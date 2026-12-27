import Evaluations from "./Evaluations"
import {useEffect, useRef, useState} from "react"
import {X, Plus} from "lucide-react"
import {Button} from "./components/ui/button"
import type {Team} from "./lib/api"
import {draft, release} from "./lib/prompts.mjs"
import "./prompts.css"

type Prompt = {id:string; slug:string; latest_version:number; active_version:number|null}
type Version = {version:number; system_template:string; user_template:string; variables:string[]; created_at:string}
type Page = {items:Prompt[]; next_cursor:string|null}
type Message = {role:string; content:string}
type Props = {team:Team; token:string; close:()=>void; expire:()=>void}
class Notice extends Error {}

export default function PromptRegistry({team,token,close,expire}:Props) {
  const [evaluating, evaluate] = useState(false)
  const [pending, lock] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const [items,list] = useState<Prompt[]>([])
  const [cursor,next] = useState<string|null>(null)
  const [current,choose] = useState<Prompt>()
  const [version,show] = useState<Version>()
  const [editing,edit] = useState(false)
  const [slug,name] = useState("")
  const [system,setSystem] = useState("")
  const [user,setUser] = useState("")
  const [values,fill] = useState<Record<string,string>>({})
  const [messages,preview] = useState<Message[]>([])
  const [error,fail] = useState("")
  const [busy,wait] = useState(true)
  const [confirm,ask] = useState(false)
  const [notice,notify] = useState("")
  const base = (token==="workspace"?"/workspace/teams/":"/api/admin/teams/")+team.id+"/prompts"

  async function request(path:string, body?:unknown, method=body?"POST":"GET", signal?:AbortSignal) {
    const timeout=AbortSignal.timeout(15000)
    const response=await fetch(base+path,{
      method,signal:signal?AbortSignal.any([timeout,signal]):timeout,
      headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},
      body:body?JSON.stringify(body):undefined, cache:"no-store",redirect:"error"
    })
    if(response.status===401){expire();throw new Notice("Session expired.")}
    if(response.status===409)throw new Notice(path?"Another change was saved. Reopen this prompt before retrying.":"This slug already exists for the team.")
    if(response.status===422)throw new Notice("Check template syntax, length and variable values.")
    if(!response.ok)throw Error()
    return response.json()
  }

  async function run(work:()=>Promise<void>, signal?:AbortSignal){
    wait(true); fail(""); notify("")
    try {await work()}
    catch(e){if(!signal?.aborted)fail(e instanceof Notice?e.message:"Could not confirm the result. Refresh the registry before retrying.")}
    finally {if(!signal?.aborted)wait(false)}
  }

  async function load(after:string|null=null, signal?:AbortSignal){
    const data:Page=await request("?limit=25"+(after?"&cursor="+encodeURIComponent(after):""),undefined,"GET",signal)
    if(signal?.aborted)return
    list(old=>after?[...old,...data.items]:data.items)
    next(data.next_cursor); choose(undefined); show(undefined); ask(false)
  }
  useEffect(()=>{
    const el=modal.current!
    el.showModal()
    const controller=new AbortController()
    void run(()=>load(null,controller.signal),controller.signal)
    return ()=>{controller.abort();el.close()}
  },[])

  function display(p:Prompt,v:Version){
    choose(p);show(v);edit(false);ask(false);fill({});preview([])
  }
  async function open(id:string,n?:number){
    const path="/"+encodeURIComponent(id)
    const p:Prompt=await request(path)
    const v:Version=await request(path+"/versions/"+(n??p.latest_version))
    display(p,v)
  }
  function start(){
    name(current?.slug??"");setSystem(version?.system_template??"");setUser(version?.user_template??"")
    edit(true);ask(false);fail("");notify("")
  }
  async function save(){
    let data
    try {data=draft(slug.trim(),system,user,current?.latest_version??null)}
    catch(e){throw new Notice((e as Error).message)}
    if(current){
      const v:Version=await request("/"+current.id+"/versions",data)
      display({...current,latest_version:v.version},v)
    }else{
      const p:Prompt & {draft:Version}=await request("",data)
      display(p,p.draft)
    }
    notify("Version saved. Active release unchanged.")
  }
  async function render(){
    if(!current||!version)return
    const inputs=Object.fromEntries(version.variables.map(k=>[k,Object.hasOwn(values,k)?values[k]:""]))
    const result=await request("/"+current.id+"/versions/"+version.version+"/preview",{values:inputs})
    preview(result.messages)
  }
  async function publish(){
    if(!current||!version)return
    ask(false)
    const result=await request("/"+current.id+"/release",release(version.version,current.active_version),"PUT")
    choose({...current,active_version:result.active_version})
    notify("Active release updated.")
  }
  function dismiss(){
    if(!busy&&!pending&&(!editing||window.confirm("Discard unsaved template changes?")))close()
  }
  const rollback=version&&current?.active_version&&version.version<current.active_version
  return <dialog ref={modal} className="manager registry" aria-labelledby="reg-title"
    onCancel={e=>{e.preventDefault();dismiss()}}>
    <div className="row"><h2 id="reg-title">Prompt registry</h2>
      <Button size="icon" variant="ghost" aria-label="Close" disabled={busy||pending} onClick={dismiss}><X size={18}/></Button>
    </div>
    <small>{team.name} · {team.id}</small>
    <fieldset disabled={busy}>
      {editing?<form onSubmit={e=>{e.preventDefault();void run(save)}}>
        <h3>{current?"New version of "+current.slug:"Create prompt"}</h3>
        {!current&&<label>Prompt slug<input placeholder="refund-resolution" maxLength={64} value={slug} onChange={e=>name(e.target.value)}/></label>}
        <label>System template (optional)<textarea rows={3} value={system} onChange={e=>setSystem(e.target.value)}/></label>
        <label>User template<textarea rows={4} placeholder="Check order {{order_id}}" value={user} onChange={e=>setUser(e.target.value)}/></label>
        <small>Use double braces for variables, e.g. {"{{order_id}}"}. Saving creates an immutable version.</small>
        <div className="actions">
          <Button type="submit">Save version</Button>
          <Button type="button" variant="outline" onClick={()=>{edit(false);fail("")}}>Cancel</Button>
        </div>
      </form>:current&&version&&evaluating?
        <Evaluations team={team} prompt={current} token={token} expire={expire} lock={lock} back={()=>evaluate(false)}/>
        :current&&version?<>
        <div className="actions">
          <Button variant="outline" size="sm" onClick={()=>run(()=>load())}>All prompts</Button>
          <Button size="sm" onClick={start}><Plus size={15}/>New version</Button>
          <Button size="sm" variant="outline" onClick={()=>{evaluate(true);notify("");fail("");ask(false)}}>Evaluations</Button>
        </div>
        <h3>{current.slug}</h3>
        <small>Latest v{current.latest_version} · {current.active_version?"Active v"+current.active_version:"Unpublished"}</small>
        <div className="actions">
          <Button variant="outline" size="sm" disabled={version.version<=1} onClick={()=>run(()=>open(current.id,version.version-1))}>Older</Button>
          <b>v{version.version}</b>
          <Button variant="outline" size="sm" disabled={version.version>=current.latest_version} onClick={()=>run(()=>open(current.id,version.version+1))}>Newer</Button>
          <small>{new Date(version.created_at).toLocaleString()}</small>
        </div>
        {version.system_template&&<><h4>System</h4><pre>{version.system_template}</pre></>}
        <h4>User</h4><pre>{version.user_template}</pre>
        {version.version===current.active_version?<p role="status">This version is active.</p>:confirm?
          <div className="release">
            <b>Make v{version.version} active for {team.name}?</b>
            <div className="actions"><Button onClick={()=>run(publish)}>Confirm release</Button>
              <Button variant="outline" onClick={()=>ask(false)}>Cancel</Button></div>
          </div>:<Button onClick={()=>ask(true)}>{rollback?"Roll back to":"Activate"} v{version.version}</Button>}
        <h3>Preview</h3><small>Render with sample values. No provider call.</small>
        {version.variables.map(k=><label key={k}>{k}<input maxLength={8192}
          value={Object.hasOwn(values,k)?values[k]:""} onChange={e=>{fill({...values,[k]:e.target.value});preview([])}}/></label>)}
        <Button className="mt-3" variant="outline" onClick={()=>run(render)}>Render preview</Button>
        {messages.map(m=><div key={m.role}><h4>{m.role}</h4><pre>{m.content}</pre></div>)}
      </>:<>
        <div className="actions"><Button onClick={start}><Plus size={15}/>Create prompt</Button>
          <Button variant="outline" onClick={()=>run(()=>load())}>Refresh</Button></div>
        {!items.length&&!busy&&!error&&<p>No prompts for this team yet.</p>}
        {items.map(p=><button key={p.id} className="entry" onClick={()=>run(()=>open(p.id))}>
          <strong>{p.slug}</strong><small>Latest v{p.latest_version} · {p.active_version?"Active v"+p.active_version:"Unpublished"}</small>
        </button>)}
        {cursor&&<Button className="mt-3" variant="outline" onClick={()=>run(()=>load(cursor))}>Show more</Button>}
      </>}
    </fieldset>
    {busy&&<p role="status">Working…</p>}
    {error&&<p role="alert">{error}</p>}
    {notice&&<p role="status">{notice}</p>}
  </dialog>
}
