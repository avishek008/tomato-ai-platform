import test from "node:test"
import assert from "node:assert/strict"
import {tracePath,filters,pagePath,traceError} from "../src/lib/traces.mjs"
const id="11223344-1122-3344-5566-00000000abcd"
test("request detail",()=>assert.equal(tracePath(" "+id.toUpperCase()),"/v1/traces/"+id))
test("reject invalid IDs",()=>{for(const v of ["",id+"/x","../admin",id+"?key=x"])assert.throws(()=>tracePath(v))})
test("fixed rolling range",()=>assert.equal(new URLSearchParams(filters({days:7},7*86400000)).get("start"),new Date(0).toISOString()))
test("period bounds",()=>assert.throws(()=>filters({days:32})))
test("preserve false",()=>assert.match(filters({days:1,streaming:false}),/streaming=false/))
test("filter allowlist",()=>assert.doesNotMatch(filters({days:1,token:"private",cache:""}),/private|cache/))
test("opaque cursor",()=>{const c="a+b|c&d";assert.equal(new URL(pagePath(filters({days:1}),c),"http://localhost").searchParams.get("cursor"),c)})
test("unavailable trace",()=>assert.match(traceError(404),/this key/))
test("rate limit",()=>assert.match(traceError(429),/Wait/))
