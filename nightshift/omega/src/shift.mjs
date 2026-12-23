import { appendFileSync, existsSync, mkdirSync, readFileSync, rmSync, renameSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { hostname } from 'node:os'
import { join, resolve } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'
import { pathToFileURL } from 'node:url'
import { tickDocs } from './docs-workflow.ts'
import { applyAudit, atomicJson, findingKey, immutableJson, initialShift, readJson, renderReport, replayAudits, totals, validateShift } from './shift-state.mjs'

const INTERVAL_MS = 300000
const DURATION_MS = 6.5 * 3600000

export function options(args) {
  const positional = args.filter(x => !x.startsWith('--'))
  const flags = args.filter(x => x.startsWith('--'))
  if (positional.length !== 2 || flags.some(x => x !== '--once' && x !== '--resume') ||
      new Set(flags).size !== flags.length) {
    throw Error('Usage: node --import tsx src/shift.mjs SOURCE SHIFT_DIRECTORY [--once] [--resume]')
  }
  return { source: resolve(positional[0]), root: resolve(positional[1]), once: flags.includes('--once'), resume: flags.includes('--resume') }
}

function lock(root) {
  const path = join(root, '.scheduler-lock')
  function acquire() {
    mkdirSync(path)
    atomicJson(join(path, 'owner.json'), { pid: process.pid, host: hostname(), startedAt: new Date().toISOString() })
  }
  try { acquire() }
  catch (error) {
    if (error.code !== 'EEXIST') throw error
    const ownerFile = join(path, 'owner.json')
    // Do not guess whether an unfamiliar lock owner is dead.
    if (!existsSync(ownerFile)) throw Error('Uncertain scheduler lock owner; manual inspection required')
    const owner = readJson(ownerFile)
    if (owner.host !== hostname() || !Number.isInteger(owner.pid) || owner.pid <= 0) throw Error('Scheduler lock belongs to another or unknown host')
    try { process.kill(owner.pid, 0); throw Error('Another scheduler process already owns this shift') }
    catch (check) { if (check.code !== 'ESRCH') throw check }
    rmSync(path, { recursive: true })
    acquire()
  }
  return () => {
    // No other process should remove our lock, but do not delete a lock we no longer own.
    if (existsSync(join(path, 'owner.json')) && readJson(join(path, 'owner.json')).pid === process.pid) rmSync(path, { recursive: true })
  }
}

function logEvent(root, event) {
  const path = join(root, 'shift.jsonl')
  // Audit records are authoritative. This event stream is append-only and never truncated.
  const text = existsSync(path) ? readFileSync(path, 'utf8') : ''
  if (event.eventId && text.split('\n').some(line => { try { return JSON.parse(line).eventId === event.eventId } catch { return false } })) return
  appendFileSync(path, (text && !text.endsWith('\n') ? '\n' : '') + JSON.stringify(event) + '\n')
}

function slotAudit(root, source, slot, repositoryId) {
  const directory = join(root, `slot-${slot}`)
  const resultPath = join(directory, 'result.json')
  if (!existsSync(resultPath)) return null
  const workflow = readJson(resultPath)
  if (workflow.status !== 'succeeded') return null
  const checkpointPath = join(directory, 'checkpoint.json')
  const eventsPath = join(directory, 'events.jsonl')
  if (!existsSync(checkpointPath) || !existsSync(eventsPath)) throw Error('Successful workflow is missing checkpoint or events')
  const checkpoint = readJson(checkpointPath)
  const events = readFileSync(eventsPath, 'utf8').split(/\r?\n/).filter(Boolean).map(line => JSON.parse(line))
  const collection = events.find(e => e.kind === 'collect.completed')
  const comparison = events.find(e => e.kind === 'compare.completed')
  if (!collection || !comparison || !Array.isArray(comparison.unknown)) throw Error('Incomplete workflow evidence')
  const readme = readFileSync(join(source, 'README.md'), 'utf8')
  const manifest = readFileSync(join(source, 'package.json'), 'utf8')
  const fingerprint = createHash('sha256').update(JSON.stringify([manifest, readme])).digest('hex')
  if (fingerprint !== collection.fingerprint) throw Error('Source changed after Omega collection; human review required')
  const lines = readme.split(/\r?\n/)
  const findings = comparison.unknown.map(command => ({ command,
    key: findingKey(repositoryId, command, lines, collection.scripts),
    locations: lines.flatMap((line, index) => line.includes(`npm run ${command}`) ? [index + 1] : [])
  }))
  const proposalEvent = events.findLast(e => e.kind === 'tirion.completed')
  const proposalResultPath = join(directory, 'tirion-proposal', 'result.json')
  const proposal = proposalEvent ? { status: proposalEvent.status, sessionId: proposalEvent.sessionId,
    evidencePath: existsSync(proposalResultPath) ? proposalResultPath : null } : null
  const agents = (workflow.steps ?? []).filter(step => step.kind === 'agent').map(step => ({
    role: step.nodeId, run: step.runtimeRunId, trace: step.runtimeTraceId,
    status: step.status, output: step.content ?? step.output ?? null
  }))
  const model = process.env.DOCS_OMEGA_MODEL || undefined
  if (model && !['classify', 'report'].every(role => agents.some(a => a.role === role && a.run && a.trace && a.status === 'succeeded'))) {
    throw Error('Incomplete live Omega agent chain')
  }
  // The existing worker validates a scoped README edit, but does not execute
  // candidate-specific SonarQube analysis. Do NOT infer a passing quality gate.
  return {
    slot, workflowRunId: checkpoint.workflowRunId, checkpointPath,
    checkpoint: { phase: checkpoint.checkpoint?.phase, superstep: checkpoint.checkpoint?.superstep,
      completedNodeIds: checkpoint.checkpoint?.completedNodeIds ?? [] },
    fingerprint: collection.fingerprint, documented: collection.documented, scripts: collection.scripts,
    findings, agents, decision: events.findLast(e => e.kind === 'triage.checked')?.decision ?? null,
    writerVerified: events.some(e => e.kind === 'report.verified'),
    proposal, verification: { diffGuard: proposal?.status === 'verified', tests: false, sonarQualityGate: false },
    checkpoints: events.filter(e => e.kind === 'workflow.checkpointed').length,
    resultPath, eventsPath
  }
}

function refreshReport(root, state) {
  const tmp = join(root, `MORNING_REPORT.md.tmp-${process.pid}`)
  writeFileSync(tmp, renderReport(state))
  // This is a derived report, not immutable run evidence.
  renameSync(tmp, join(root, 'MORNING_REPORT.md'))
}

export async function main(argv = process.argv.slice(2)) {
  const { source, root, once, resume } = options(argv)
  const model = process.env.DOCS_OMEGA_MODEL || undefined
  const worker = process.env.DOCS_ENABLE_TIRION === '1' ? {
    executable: process.env.TIRION_BIN || 'tirion',
    profile: process.env.TIRION_PROFILE, model: process.env.TIRION_MODEL
  } : undefined
  if (worker && (!worker.profile || !worker.model)) throw Error('Missing Tirion profile or model')
  if (resume) {
    if (!existsSync(join(root, 'shift-state.json'))) throw Error('--resume requires an existing shift-state.json; no evidence was changed')
  } else mkdirSync(root) // Exclusive new shift directory; never reuse old evidence.
  const release = lock(root)
  try {
    const stateFile = join(root, 'shift-state.json')
    const state = resume ? readJson(stateFile) : initialShift({ source, model, worker, intervalMs: INTERVAL_MS, durationMs: once ? 0 : DURATION_MS })
    validateShift(state, { source, model, worker, intervalMs: INTERVAL_MS })
    const recovered = replayAudits(state, root)
    if (resume) {
      const recovery = { at: new Date().toISOString(), kind: 'scheduler.resume', replayedAudits: recovered, pendingSlot: state.pendingSlot }
      state.recoveries.push(recovery)
    }
    atomicJson(stateFile, state)
    logEvent(root, { kind: resume ? 'resume' : 'start', at: new Date().toISOString(), originalStart: state.startedAt,
      interval: INTERVAL_MS, duration: state.durationMs, model: model || 'scripted', tirion: Boolean(worker) })
    let consecutiveErrors = 0
    while (true) {
      const now = Date.now()
      const elapsed = now - Date.parse(state.startedAt)
      if (!once && state.pendingSlot == null && elapsed >= state.durationMs) break
      const scheduleFile = join(root, 'schedule.json')
      const schedule = existsSync(scheduleFile) ? readJson(scheduleFile) : null
      const slot = state.pendingSlot ?? schedule?.pendingSlot ?? Math.floor(now / INTERVAL_MS) * INTERVAL_MS
      const auditFile = join(root, 'audits', `slot-${slot}.json`)
      if (state.completedSlots.includes(slot)) {
        if (once) break
        await wait(Math.max(1000, slot + INTERVAL_MS - Date.now()))
        continue
      }
      state.pendingSlot = slot
      atomicJson(stateFile, state) // Durable intent BEFORE touching Omega.
      try {
        let audit = existsSync(auditFile) ? readJson(auditFile) : slotAudit(root, source, slot, state.repositoryId)
        if (!audit) {
          const tick = await tickDocs(root, source, slot, INTERVAL_MS, model, worker)
          if (tick.status === 'not_due') {
            // A completed schedule without a result/audit is ambiguous: never repeat it.
            throw Error(`Slot ${slot} is marked complete but its execution evidence is missing`)
          }
          if (tick.status !== 'completed') throw Error(`Omega workflow ${tick.status}`)
          audit = slotAudit(root, source, slot, state.repositoryId)
        }
        if (!audit) throw Error('Omega reported completion without a successful result')
        immutableJson(auditFile, audit)
        applyAudit(state, audit)
        atomicJson(stateFile, state)
        logEvent(root, { kind: 'audit', eventId: `audit:${slot}`, at: new Date().toISOString(), ...audit })
        refreshReport(root, state)
        consecutiveErrors = 0
      } catch (error) {
        consecutiveErrors++
        const event = { at: new Date().toISOString(), kind: 'error', slot, reason: String(error?.message || error) }
        state.errors.push(event)
        atomicJson(stateFile, state)
        logEvent(root, event)
        console.error(error)
        if (once) process.exitCode = 1
      }
      if (once || consecutiveErrors >= 3) break
      await wait(Math.max(1000, slot + INTERVAL_MS - Date.now()))
    }
    state.status = state.pendingSlot == null ? 'finished' : 'interrupted-or-blocked'
    atomicJson(stateFile, state)
    refreshReport(root, state)
    logEvent(root, { kind: 'end', at: new Date().toISOString(), totals: totals(state), status: state.status })
    console.log(JSON.stringify({ status: state.status, ...totals(state) }))
  } finally { release() }
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  await main()
}
