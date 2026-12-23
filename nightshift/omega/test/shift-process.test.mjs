import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { test } from 'node:test'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const originalSrc = resolve(dirname(fileURLToPath(import.meta.url)), '../src')
const pause = ms => new Promise(r => setTimeout(r, ms))
function exited(child) { return new Promise(resolve => child.once('exit', (code,signal) => resolve({code,signal}))) }
async function until(path, child) {
  const deadline = Date.now() + 10000
  while (!existsSync(path)) {
    if (child.exitCode !== null || Date.now() > deadline) throw Error('Scheduler fixture did not reach checkpoint')
    await pause(25)
  }
}

test('PRODUCTION SCHEDULER PROCESS with explicitly labelled Omega fixture survives SIGKILL and does not repeat checkpointed collection', async () => {
  const tmp = mkdtempSync(join(tmpdir(),'cortex-scheduler-process-fixture-'))
  try {
    const src = join(tmp,'src'), source = join(tmp,'source'), root = join(tmp,'shift')
    mkdirSync(src); mkdirSync(source)
    for (const f of ['shift.mjs','shift-state.mjs']) copyFileSync(join(originalSrc,f),join(src,f))
    writeFileSync(join(source,'package.json'),JSON.stringify({scripts:{test:'node --test'}}))
    writeFileSync(join(source,'README.md'),'Run npm run bad.\n')
    // This fixture exercises the real scheduler executable and its actual
    // persistence/restart paths. It is NOT a live Omega/Tirion execution.
    writeFileSync(join(src,'docs-workflow.ts'), `
import { existsSync,mkdirSync,writeFileSync,appendFileSync,readFileSync } from 'node:fs'
import { join } from 'node:path'
import {createHash} from 'node:crypto'
export async function tickDocs(root,source,slot,interval) {
  const dir=join(root,'slot-'+slot);mkdirSync(dir,{recursive:true})
  if(!existsSync(join(dir,'checkpoint.json'))){
    appendFileSync(join(dir,'events.jsonl'),JSON.stringify({kind:'collect.completed',scripts:['test'],documented:['bad'],fingerprint:createHash('sha256').update(JSON.stringify([readFileSync(join(source,'package.json'),'utf8'),readFileSync(join(source,'README.md'),'utf8')])).digest('hex')})+'\\n')
    writeFileSync(join(dir,'checkpoint.json'),JSON.stringify({workflowRunId:'FIXTURE-WORKFLOW',checkpoint:{phase:'running',superstep:1,completedNodeIds:['collect']}}))
    writeFileSync(join(root,'READY'),'checkpoint persisted')
    await new Promise(()=>{setInterval(()=>{},1000)})
  }
  appendFileSync(join(dir,'events.jsonl'),JSON.stringify({kind:'compare.completed',unknown:['bad']})+'\\n')
  writeFileSync(join(dir,'result.json'),JSON.stringify({status:'succeeded',steps:[]}))
  writeFileSync(join(root,'schedule.json'),JSON.stringify({lastCompletedSlot:slot,intervalMs:interval,sourceDir:source}))
  return {status:'completed',slot}
}
`)
    const first=spawn(process.execPath,['--experimental-strip-types',join(src,'shift.mjs'),source,root],{stdio:['ignore','pipe','pipe']})
    let firstErr=''
    first.stderr.on('data',data=>firstErr+=data)
    const firstExit=exited(first)
    await until(join(root,'READY'),first).catch(error=>{throw Error(error.message+' '+firstErr)})
    first.kill('SIGKILL')
    const stopped=await firstExit
    assert.equal(stopped.signal,'SIGKILL')
    const before=JSON.parse(readFileSync(join(root,'shift-state.json'),'utf8'))
    assert.ok(before.pendingSlot !== null)
    const second=spawn(process.execPath,['--experimental-strip-types',join(src,'shift.mjs'),source,root,'--resume','--once'],{stdio:['ignore','pipe','pipe']})
    let output=''
    second.stdout.on('data',data=>output+=data)
    second.stderr.on('data',data=>output+=data)
    const result=await exited(second)
    assert.equal(result.code,0,output)
    const after=JSON.parse(readFileSync(join(root,'shift-state.json'),'utf8'))
    assert.equal(after.startedAt,before.startedAt)
    assert.equal(after.history.length,1)
    assert.equal(after.recoveries.length,1)
    assert.equal(after.pendingSlot,null)
    assert.equal(after.history[0].workflowRunId,'FIXTURE-WORKFLOW')
    const eventLines=readFileSync(join(root,`slot-${before.pendingSlot}`,'events.jsonl'),'utf8').trim().split('\n').map(JSON.parse)
    assert.equal(eventLines.filter(e=>e.kind==='collect.completed').length,1)
    assert.equal(eventLines.filter(e=>e.kind==='compare.completed').length,1)
    assert.equal(existsSync(join(root,'audits',`slot-${before.pendingSlot}.json`)),true)
    const report=readFileSync(join(root,'MORNING_REPORT.md'),'utf8')
    assert.match(report,/Total audits \| 1/)
    assert.match(report,/Recovery events \| 1/)
  } finally { rmSync(tmp,{recursive:true,force:true}) }
})

test('PRODUCTION SCHEDULER reconciles a completed workflow result before retrying external work', async () => {
  const tmp=mkdtempSync(join(tmpdir(),'cortex-reconcile-fixture-'))
  try {
    const src=join(tmp,'src'), source=join(tmp,'source'), root=join(tmp,'shift')
    mkdirSync(src);mkdirSync(source);mkdirSync(root)
    for(const f of ['shift.mjs','shift-state.mjs']) copyFileSync(join(originalSrc,f),join(src,f))
    writeFileSync(join(source,'package.json'),JSON.stringify({scripts:{test:'node --test'}}))
    writeFileSync(join(source,'README.md'),'Run npm run bad.\n')
    const {createHash}=await import('node:crypto')
    const sha=createHash('sha256').update(JSON.stringify([readFileSync(join(source,'package.json'),'utf8'),readFileSync(join(source,'README.md'),'utf8')])).digest('hex')
    const slot=Math.floor(Date.now()/300000)*300000, dir=join(root,`slot-${slot}`)
    mkdirSync(dir)
    writeFileSync(join(dir,'events.jsonl'),[
      JSON.stringify({kind:'collect.completed',scripts:['test'],documented:['bad'],fingerprint:sha}),
      JSON.stringify({kind:'compare.completed',unknown:['bad']})
    ].join('\n')+'\n')
    writeFileSync(join(dir,'checkpoint.json'),JSON.stringify({workflowRunId:'FIXTURE-COMPLETE',checkpoint:{phase:'finished',superstep:2,completedNodeIds:['collect','compare']}}))
    writeFileSync(join(dir,'result.json'),JSON.stringify({status:'succeeded',steps:[]}))
    writeFileSync(join(root,'schedule.json'),JSON.stringify({lastCompletedSlot:slot,intervalMs:300000,sourceDir:resolve(source)}))
    const {initialShift,atomicJson}=await import('../src/shift-state.mjs')
    const state=initialShift({source,intervalMs:300000,durationMs:23400000});state.pendingSlot=slot
    atomicJson(join(root,'shift-state.json'),state)
    // If the scheduler calls tickDocs rather than reconciling the completed
    // result, the fixture throws and the test fails.
    writeFileSync(join(src,'docs-workflow.ts'),"export async function tickDocs(){throw Error('Duplicate workflow execution')}\n")
    const child=spawn(process.execPath,['--experimental-strip-types',join(src,'shift.mjs'),source,root,'--resume','--once'],{stdio:['ignore','pipe','pipe']})
    let err=''; child.stderr.on('data',d=>err+=d)
    const outcome=await exited(child)
    assert.equal(outcome.code,0,err)
    const persisted=JSON.parse(readFileSync(join(root,'shift-state.json'),'utf8'))
    assert.equal(persisted.history.length,1)
    assert.equal(persisted.history[0].workflowRunId,'FIXTURE-COMPLETE')
  } finally {rmSync(tmp,{recursive:true,force:true})}
})
