import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mkdtempSync, mkdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { applyAudit, atomicJson, findingKey, immutableJson, initialShift, readJson, renderReport, replayAudits, totals, validateShift } from '../src/shift-state.mjs'

function fixture() { const root = mkdtempSync(join(tmpdir(), 'cortex-state-fixture-')); return {root,cleanup:()=>rmSync(root,{recursive:true,force:true})} }

test('persistent issue identity ignores unrelated file edits but detects changed relevant lines', () => {
  const a = findingKey('/repo', 'bad', ['npm run bad', 'unrelated'], ['test'])
  assert.equal(a, findingKey('/repo', 'bad', ['npm run bad', 'different unrelated'], ['build']))
  assert.notEqual(a, findingKey('/repo', 'bad', ['Please run npm run bad'], ['test']))
  assert.notEqual(a, findingKey('/repo2', 'bad', ['npm run bad'], ['test']))
})

test('replay repairs crash between immutable audit and scheduler state commit without duplicates', () => {
  const {root,cleanup} = fixture()
  try {
    const state = initialShift({source:root,intervalMs:300000,durationMs:23400000})
    const audit = {slot:300000,findings:[{key:'issue-1',command:'bad'}],proposal:{status:'verified'},decision:'HOLD',verification:{diffGuard:true,tests:false,sonarQualityGate:false}}
    immutableJson(join(root,'audits','slot-300000.json'), audit)
    assert.equal(replayAudits(state,root),1)
    assert.equal(replayAudits(state,root),0)
    assert.deepEqual(state.completedSlots,[300000])
    assert.equal(totals(state).totalAudits,1)
    assert.equal(totals(state).uniqueIssues,1)
    assert.equal(totals(state).proposedFixes,1)
    assert.equal(totals(state).verifiedFixes,0)
    assert.equal(totals(state).blockedActions,1)
    assert.throws(()=>immutableJson(join(root,'audits','slot-300000.json'),{...audit,slot:300001}),/Conflicting/)
    const another = {...audit,slot:600000}
    assert.equal(applyAudit(state,another),true)
    assert.equal(applyAudit(state,another),false)
    assert.equal(totals(state).repeatedFindings,1)
    assert.match(renderReport(state),/Repeated findings \| 1/)
    atomicJson(join(root,'state.json'),state)
    validateShift(readJson(join(root,'state.json')),{source:root,intervalMs:300000})
    assert.throws(()=>validateShift(state,{source:'/somewhere-else',intervalMs:300000}),/configuration differs/)
  } finally { cleanup() }
})
