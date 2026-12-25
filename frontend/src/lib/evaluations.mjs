export function plan(versions, models, max, cases, latest) {
  const ids = versions.split(",").map(s => s.trim())
  if (ids.some(s=>!/^\d+$/.test(s)||+s<1||+s>latest)) throw Error("Choose saved version numbers.")
  const numbers = ids.map(Number)
  const names = models.split(",").map(s=>s.trim())
  if(names.some(s=>!/^[-a-zA-Z0-9_./:~]{1,256}$/.test(s)||["auto","openrouter/free"].includes(s)))
    throw Error("Specify fixed model names.")
  for(const group of [numbers,names])
    if(group.length>5||new Set(group).size!==group.length) throw Error("Use up to five unique versions and five unique models.")
  if(!/^\d+$/.test(max)||+max<1||+max>2048) throw Error("Choose 1 to 2048 output tokens.")
  if(!cases.length||cases.length*numbers.length*names.length>100) throw Error("Use 1 to 100 planned calls.")
  if(cases.some(c=>!c.expected.trim()||[...c.expected].length>4096)) throw Error("Each case needs an expected answer of up to 4096 characters.")
  return {versions:numbers,models:names,max_tokens:Number(max),cases:cases.map(({values,expected},i)=>({key:"case_"+(i+1),values,expected}))}
}

export function mockAnswer(messages){
  const last=messages.at(-1)
  if(last?.role!=="user"||!last.content.trim())throw Error("Missing user message.")
  return "Mock response: "+last.content
}
