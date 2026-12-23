import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { atomicJson, initialShift } from '../src/shift-state.mjs'
import { seedFixture } from '../src/docs-workflow.ts'

const src = resolve(dirname(fileURLToPath(import.meta.url)),'../src')
const pause = (ms:number) => new Promise(resolve=>setTimeout(resolve,ms))
const exited = (child: ReturnType<typeof spawn>) => new Promise<{code:number|null,signal:NodeJS.Signals|null}>(resolve=>child.once('exit',(code,signal)=>resolve({code,signal})))

// Unlike shift-process.test.mjs, this exercises the ACTUAL Omega runner and
// native checkpoint recovery. It requires the installed omega-core and tsx.
test('real Omega workflow checkpoint survives SIGKILL and production scheduler resumes it once', async () => {
  const temp = mkdtempSync(join(tmpdir(),'cortex-native-omega-process-test-'))
  let child:ReturnType<typeof spawn>|undefined
  try {
    const source=join(temp,'source'), root=join(temp,'shift')
    seedFixture(source)
    mkdirSync(root)
    const intervalMs=300000
    const slot=Math.floor(Date.now()/intervalMs)*intervalMs
    const runDir=join(root,`slot-${slot}`)
    seedFixture(runDir)
    child=spawn(process.execPath,['--import','tsx',join(src,'docs-workflow.ts'),'--hang',runDir],{stdio:'ignore'})
    const stoppedPromise=exited(child)
    const deadline=Date.now()+60000
    while(!existsSync(join(runDir,'interruption-ready'))) {
      assert.equal(child.exitCode,null,'Omega workflow exited before checkpoint')
      assert.ok(Date.now()<deadline,'Omega workflow did not reach interruption checkpoint')
      await pause(30)
    }
    child.kill('SIGKILL')
    const stopped=await stoppedPromise
    assert.equal(stopped.signal,'SIGKILL')
    const checkpoint=JSON.parse(readFileSync(join(runDir,'checkpoint.json'),'utf8'))
    assert.ok(checkpoint.workflowRunId)
    assert.ok(checkpoint.checkpoint.completedNodeIds.includes('collect'))
    const state=initialShift({source,intervalMs,durationMs:23400000})
    state.pendingSlot=slot
    atomicJson(join(root,'shift-state.json'),state)
    atomicJson(join(root,'schedule.json'),{pendingSlot:slot,intervalMs,sourceDir:resolve(source)})
    const resume=spawn(process.execPath,['--import','tsx',join(src,'shift.mjs'),source,root,'--resume','--once'],{stdio:['ignore','pipe','pipe']})
    let stderr=''
    resume.stderr.on('data',data=>stderr+=String(data))
    const done=await exited(resume)
    assert.equal(done.code,0,stderr)
    const events=readFileSync(join(runDir,'events.jsonl'),'utf8').trim().split('\n').map(s=>JSON.parse(s))
    assert.equal(events.filter(e=>e.kind==='collect.completed').length,1)
    assert.equal(events.filter(e=>e.kind==='compare.completed').length,1)
    const final=JSON.parse(readFileSync(join(root,'shift-state.json'),'utf8'))
    assert.equal(final.startedAt,state.startedAt)
    assert.deepEqual(final.completedSlots,[slot])
    assert.equal(final.history.length,1)
    assert.equal(final.history[0].workflowRunId,checkpoint.workflowRunId)
    assert.equal(final.recoveries.length,1)
  } finally {
    if(child && child.exitCode===null) child.kill('SIGKILL')
    rmSync(temp,{recursive:true,force:true})
  }
})
