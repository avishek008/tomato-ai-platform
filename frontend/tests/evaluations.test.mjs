import test from "node:test"
import assert from "node:assert/strict"
import {plan,mockAnswer} from "../src/lib/evaluations.mjs"
const c={expected:"ok",values:{id:"7"}}
const build=(v="1,2",m="mock-model",t="128",cases=[c])=>plan(v,m,t,cases,6)
test("plan shape",()=>assert.deepEqual(build(),{versions:[1,2],models:["mock-model"],max_tokens:128,cases:[{...c,key:"case_1"}]}))
test("unique versions",()=>assert.throws(()=>build("1,01")))
test("existing versions",()=>assert.throws(()=>build("7")))
test("fixed models",()=>{for(const m of ["auto","openrouter/free","","a,a"])assert.throws(()=>build("1",m))})
test("token bounds",()=>assert.throws(()=>build("1","a","2049")))
test("call ceiling",()=>assert.throws(()=>build("1,2","a,b","50",Array(26).fill(c))))
test("distinct case IDs",()=>assert.equal(build("1,2","a,b","50",Array(25).fill(c)).cases[24].key,"case_25"))
test("empty expectation",()=>assert.throws(()=>build("1","a","1",[{...c,expected:" "} ])))
test("mock uses last message only",()=>assert.equal(mockAnswer([{role:"system",content:"s"},{role:"user",content:"x"}]),"Mock response: x"))
