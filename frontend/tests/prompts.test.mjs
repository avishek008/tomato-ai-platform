import test from "node:test"
import assert from "node:assert/strict"
import {draft,release} from "../src/lib/prompts.mjs"

test("creation preserves template spacing",()=>assert.deepEqual(draft("help-1",""," {{ id }} "),{slug:"help-1",system_template:"",user_template:" {{ id }} "}))
test("invalid slugs",()=>{for(const id of ["","Help","a/b","a".repeat(65)])assert.throws(()=>draft(id,"","Hi"))})
test("empty user",()=>assert.throws(()=>draft("help",""," ")))
test("reject expressions",()=>{for(const v of ["{{x.y}}","{{ x","{% x %}","{{1}}"])assert.throws(()=>draft("help",v,"ok"))})
test("variable bound",()=>assert.throws(()=>draft("help","",Array.from({length:33},(_,i)=>"{{v"+i+"}}").join(" "))))
test("version checks latest and omits slug",()=>assert.deepEqual(draft("help","","ok",4),{system_template:"",user_template:"ok",expected_latest:4}))
test("initial activation",()=>assert.deepEqual(release(2,null),{version:2,expected_active:null}))
test("rollback checks current release",()=>assert.deepEqual(release(1,2),{version:1,expected_active:2}))
test("no duplicate release",()=>assert.throws(()=>release(1,1)))
