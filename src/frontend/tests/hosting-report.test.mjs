import test from "node:test";
import assert from "node:assert/strict";
import {parseHostingReport,groupArchiveParts,MAX_REPORT} from "../src/hosting-report.js";
const report = {schema:"hs-jd-report-v1",captured_at:"2026-12-05T17:00:00+00:00",
  linkgrabber_truncated:false,downloads_truncated:false,linkgrabber:[],downloads:[]};
test("sanitizes and projects only report fields",()=>{
  const data = parseHostingReport(JSON.stringify({...report,token:"secret",linkgrabber:[
    {name:"/private/demo.rar",host:"example.org",availability:"ONLINE",total:20,url:"private-url"}],
    downloads:[{name:"demo.zip",host:"example.org",loaded:10,total:20,speed:5,state:"running"}]}));
  assert.deepEqual(data.linkgrabber,[{name:"demo.rar",host:"example.org",availability:"ONLINE",total:20}]);
  assert.equal(data.downloads[0].loaded,10);
  assert.ok(!JSON.stringify(data).includes("secret"));
  assert.ok(!JSON.stringify(data).includes("private"));
});
test("rejects malformed or oversized reports",()=>{
  for (const input of ["{}", "null", "{", "a".repeat(MAX_REPORT+1),JSON.stringify({...report,captured_at:"invalid"}),
    JSON.stringify({...report,downloads:Array(51).fill({})})]) assert.throws(()=>parseHostingReport(input));
});
test("groups observed archive parts without mixing domains or formats",()=>{
  const row = (name,host="example.org")=>({name,host});
  const groups = groupArchiveParts([row("demo.part03.rar"),row("demo.part01.rar"),row("demo.part01.rar"),
    row("demo.part02.rar","example.net"),row("demo.zip.001"),row("demo.zip.002"),row("normal.rar"),row("demo.part00.rar")]);
  assert.equal(groups.length,3);
  assert.deepEqual(groups[0].parts,[1,3]);
  assert.deepEqual(groups[0].gaps,[[2,2]]);
  assert.deepEqual(groups[1].parts,[2]);
  assert.deepEqual(groups[2].parts,[1,2]);
});
