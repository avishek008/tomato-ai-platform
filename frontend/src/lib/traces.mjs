export function tracePath(raw) {
  const id = raw.trim()
  if (!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(id))
    throw Error("Enter a request UUID from Case results.")
  return "/v1/traces/" + id.toLowerCase()
}
export function filters(values, now = Date.now()) {
  const days = Number(values.days)
  if (![1,7,30].includes(days)) throw Error("Invalid period.")
  const q = new URLSearchParams({
    start:new Date(now - days * 86400000).toISOString(),
    end:new Date(now).toISOString(),
  })
  for (const k of ["provider","outcome","cache","streaming","fallback"])
    if (values[k] !== "" && values[k] != null) q.set(k,String(values[k]))
  return q.toString()
}
export function pagePath(query,cursor) {
  const q = new URLSearchParams(query)
  q.set("limit","20")
  if (cursor) q.set("cursor",cursor)
  return "/v1/traces?"+q
}
export function traceError(status) {
  if ([401,403].includes(status)) return "Gateway access denied. Check the team key and team status."
  if (status===404) return "Trace unavailable for this key. Check the request ID and try again after the writer flushes."
  if (status===429) return "Rate limit reached. Wait before retrying."
  if (status===422) return "Invalid filters or cursor. Run a new search."
  return "Trace service unavailable. Check the gateway on port 8000."
}
