import type {ReactNode} from "react"
import "./comparison.css"

export type Trial = {id:string; name:string; active:number; b_percent:number;team:string}
type Arm = {
 model:string; requests:number; completed:number; unfinished:number; successes:number
 success_pct:number|null; p50_ms:number|null; p95_ms:number|null; fallbacks:number
 served_by:{groq:number;openrouter:number}; on_target:number; settled_tokens:number
 settled_inr:string; unresolved_attempts:number; missing_ledger:number
}
export type Result = {trial:Trial;arms:Record<"A"|"B",Arm>}
const duration=(ms:number|null)=>ms===null?"—":ms.toLocaleString("en-IN")+" ms"
const cost=(s:string)=>"₹"+(s.includes(".")?s.replace(/0+$/,"").replace(/\.$/,""):s)
export function Comparison({result}:{result:Result}){
 const {trial,arms}=result
 const max=Math.max(1,arms.A.p95_ms??0,arms.B.p95_ms??0,arms.A.p50_ms??0,arms.B.p50_ms??0)
 return <section className="compare">
  <div className="cmp-title"><h3>{trial.name}</h3><span>{trial.active?"Active":"Stopped"}</span></div>
  <div className="wsgrid">{(["A","B"] as const).map(k=>{
   const a=arms[k], share=k==="A"?100-trial.b_percent:trial.b_percent
   const metrics=[
    ["On target",a.on_target+" / "+a.requests],["Fallbacks",a.fallbacks],
    ["Served by Groq",a.served_by.groq],["Served by OpenRouter",a.served_by.openrouter],
    ["Settled tokens",a.settled_tokens.toLocaleString("en-IN")],["Settled cost",cost(a.settled_inr)]
   ]
   return <article key={k} className={"cmp-arm arm"+k}>
    <div className="cmp-title"><h4>Arm {k} · {k==="A"?"Groq":"OpenRouter"}</h4><span>{share}% allocation</span></div>
    <p>{a.model}</p>
    <div className="cmp-rate"><strong>{a.success_pct===null?"—":a.success_pct+"%"}</strong> success
     <span>{a.successes} of {a.completed} completed</span></div>
    {a.unfinished>0&&<p>{a.unfinished} unfinished</p>}
    {([["P50",a.p50_ms],["P95",a.p95_ms]] as const).map(([label,ms])=>
     <div className="cmp-bar" key={label}><span>{label}</span><div><i style={{width:(ms??0)*100/max+"%"}}/></div><b>{duration(ms)}</b></div>)}
    <dl>{metrics.map(([label,n])=><div key={label}><dt>{label}</dt><dd>{n}</dd></div>)}</dl>
    {(a.missing_ledger>0||a.unresolved_attempts>0)&&<p className="cmp-issue">Incomplete accounting · {a.unresolved_attempts} pending · {a.missing_ledger} missing</p>}
   </article>
  })}</div>
  <p>Latency includes retries and provider time. Both arms use the same scale.{Math.min(arms.A.completed,arms.B.completed)<2?" Too few responses to compare performance.":""}</p>
  <details><summary>Raw JSON</summary><pre>{JSON.stringify(result,null,2)}</pre></details>
 </section>
}

// Only render a small Markdown subset with React text nodes. No HTML or active links.
function inline(s:string){
 return s.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g).map((v,i)=>i%2===0?v:v.startsWith("`")?
  <code key={i}>{v.slice(1,-1)}</code>:<strong key={i}>{v.slice(2,-2)}</strong>)
}
export function Answer({text}:{text:string}){
 const blocks:ReactNode[]=[]
 const lines=text.split(/\r?\n/)
 for(let i=0;i<lines.length;){
  const start=i,line=lines[i++]
  if(!line.trim())continue
  if(line.startsWith("```")){
   const code=[]
   while(i<lines.length&&!lines[i].startsWith("```"))code.push(lines[i++])
   i++
   blocks.push(<pre key={start}><code>{code.join("\n")}</code></pre>)
   continue
  }
  const bullet=/^\s*[-*+]\s+/, numbered=/^\s*\d+[.)]\s+/
  if(bullet.test(line)||numbered.test(line)){
   const tag=bullet.test(line), pattern=tag?bullet:numbered
   const List=tag?"ul":"ol"
   const items=[line]
   while(i<lines.length&&pattern.test(lines[i]))items.push(lines[i++])
   blocks.push(<List key={start}>{items.map((item,j)=><li key={j}>{inline(item.replace(pattern,""))}</li>)}</List>)
  }else if(/^#{1,6} /.test(line))blocks.push(<h4 key={start}>{inline(line.replace(/^#+ /,""))}</h4>)
  else blocks.push(<p key={start}>{inline(line)}</p>)
 }
 return <div className="cmp-answer" aria-live="polite">{blocks}</div>
}
