import { createHash, randomUUID } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { closeSync, existsSync, fsyncSync, linkSync, mkdirSync, openSync, readFileSync, readdirSync, renameSync, unlinkSync, writeFileSync, writeSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'

export const SHIFT_FORMAT = 1

export function repositoryIdentity(source) {
  const explicit = process.env.CORTEX_REPOSITORY_ID?.trim()
  if (explicit) return explicit
  try {
    const remote = execFileSync('git', ['-C', resolve(source), 'config', '--get', 'remote.origin.url'],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'], timeout: 1500 }).trim()
    const normalized = remote.match(/^git@([^:]+):(.+)$/)
      ? `https://${remote.match(/^git@([^:]+):(.+)$/)[1]}/${remote.match(/^git@([^:]+):(.+)$/)[2]}` : remote
    const parsed = new URL(normalized)
    if ((parsed.protocol === 'https:' || parsed.protocol === 'ssh:') && parsed.hostname && parsed.pathname) {
      return `${parsed.hostname.toLowerCase()}/${parsed.pathname.replace(/^\/+|\/+$/g, '').replace(/\.git$/, '')}`
    }
  } catch { /* Fixtures and non-Git inputs use their canonical local source path. */ }
  return resolve(source)
}

export function readJson(path) { return JSON.parse(readFileSync(path, 'utf8')) }

export function atomicJson(path, value) {
  mkdirSync(dirname(path), { recursive: true })
  const temporary = `${path}.tmp-${process.pid}-${randomUUID()}`
  const fd = openSync(temporary, 'wx', 0o600)
  try { writeSync(fd, JSON.stringify(value, null, 2) + '\n'); fsyncSync(fd) }
  finally { closeSync(fd) }
  renameSync(temporary, path)
}

// Hard-link installation is atomic and exclusive: an audit record is immutable.
// A crash before the link leaves only a disposable temporary file.
export function immutableJson(path, value) {
  mkdirSync(dirname(path), { recursive: true })
  if (existsSync(path)) {
    if (JSON.stringify(readJson(path)) !== JSON.stringify(value)) throw Error(`Conflicting immutable evidence: ${path}`)
    return false
  }
  const temporary = `${path}.tmp-${process.pid}-${randomUUID()}`
  const fd = openSync(temporary, 'wx', 0o600)
  try { writeSync(fd, JSON.stringify(value, null, 2) + '\n'); fsyncSync(fd) }
  finally { closeSync(fd) }
  try { linkSync(temporary, path) }
  catch (error) {
    if (error.code !== 'EEXIST' || JSON.stringify(readJson(path)) !== JSON.stringify(value)) throw error
    return false
  } finally { unlinkSync(temporary) }
  return true
}

export function initialShift({ source, model, worker, intervalMs, durationMs, startedAt = new Date().toISOString() }) {
  return {
    format: SHIFT_FORMAT, startedAt, source: resolve(source), repositoryId: repositoryIdentity(source), model: model ?? null,
    worker: worker ?? null, intervalMs, durationMs, pendingSlot: null, completedSlots: [],
    history: [], issues: {}, recoveries: [], errors: [], status: 'running'
  }
}

export function validateShift(state, { source, model, worker, intervalMs }) {
  if (state.format !== SHIFT_FORMAT || !Date.parse(state.startedAt) || !Array.isArray(state.history) ||
      !Array.isArray(state.completedSlots) || typeof state.issues !== 'object' || !Array.isArray(state.errors)) {
    throw Error('Unsupported or corrupt shift state; refusing destructive recovery')
  }
  if (state.source !== resolve(source) || state.repositoryId !== repositoryIdentity(source) || state.model !== (model ?? null) ||
      JSON.stringify(state.worker) !== JSON.stringify(worker ?? null) || state.intervalMs !== intervalMs) {
    throw Error('Resume configuration differs from original shift')
  }
}

export function findingKey(repository, command, lines, availableScripts) {
  if (!repository || !command) throw Error('Missing repository or finding identity')
  // Only the relevant command and its occurrences affect the fingerprint. An
  // unrelated README edit or package script should not create a new issue.
  const occurrence = [...lines].filter(line => new RegExp(`\\bnpm[ \\t]+run(?:-script)?[ \\t]+${command.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\w:@/.-])`).test(line)).map(s => s.trim())
  const present = availableScripts.includes(command)
  const fingerprint = createHash('sha256').update(JSON.stringify({ occurrence, present })).digest('hex')
  return createHash('sha256').update(JSON.stringify([repository, 'missing-npm-script', command, fingerprint])).digest('hex')
}

export function applyAudit(state, audit) {
  if (state.completedSlots.includes(audit.slot)) return false
  if (state.completedSlots.length && audit.slot <= Math.max(...state.completedSlots)) {
    throw Error('Out-of-order audit history; investigate before proceeding')
  }
  state.completedSlots.push(audit.slot)
  state.history.push(audit)
  for (const finding of audit.findings) {
    const current = state.issues[finding.key]
    if (current) { current.occurrences++; current.lastSlot = audit.slot }
    else state.issues[finding.key] = {
      command: finding.command, repository: state.repositoryId, firstSlot: audit.slot,
      lastSlot: audit.slot, occurrences: 1, fingerprint: finding.key
    }
  }
  state.pendingSlot = null
  state.status = 'running'
  return true
}

export function replayAudits(state, root) {
  const directory = join(root, 'audits')
  if (!existsSync(directory)) return 0
  const records = readdirSync(directory).filter(name => /^slot-\d+\.json$/.test(name))
    .map(name => readJson(join(directory, name))).sort((a,b) => a.slot-b.slot)
  let recovered = 0
  for (const audit of records) if (applyAudit(state, audit)) recovered++
  return recovered
}

export function totals(state) {
  const h = state.history
  return {
    totalAudits: h.length, uniqueIssues: Object.keys(state.issues).length,
    repeatedFindings: Object.values(state.issues).reduce((n,i) => n + i.occurrences - 1, 0),
    proposedFixes: h.filter(a => a.proposal?.status === 'verified').length,
    verifiedFixes: h.filter(a => a.verification?.diffGuard === true && a.verification?.tests === true &&
      a.verification?.sonarQualityGate === true && a.verification?.candidateRevision === a.verification?.sonarAnalysisRevision).length,
    blockedActions: h.filter(a => a.decision === 'HOLD' || (a.proposal && a.proposal.status !== 'verified' && a.proposal.status !== 'skipped')).length,
    recoveryEvents: state.recoveries.length, humanDecisions: Object.keys(state.issues).length
  }
}

export function renderReport(state) {
  const t = totals(state)
  const lines = [
    '# CORTEX Night Shift — morning handover', '',
    `Original start: ${state.startedAt}`, `Status: ${state.status}`, '',
    '| Measure | Count |', '|---|---:|',
    `| Total audits | ${t.totalAudits} |`, `| Unique issues | ${t.uniqueIssues} |`,
    `| Repeated findings | ${t.repeatedFindings} |`, `| Tirion-proposed, scoped-guard-accepted fixes | ${t.proposedFixes} |`,
    `| Fully verified fixes (tests, diff guard, candidate SonarQube analysis) | ${t.verifiedFixes} |`,
    `| Blocked actions | ${t.blockedActions} |`, `| Recovery events | ${t.recoveryEvents} |`,
    `| Issues for human decision | ${t.humanDecisions} |`, '',
    'A Tirion-proposed documentation patch is **not** counted as fully verified unless candidate-specific SonarQube analysis and required tests are recorded.',
    'No changes are automatically merged. Check the linked proposal files, source revision and quality gate before approving.', '',
    '## Findings', ''
  ]
  for (const [key, issue] of Object.entries(state.issues)) {
    lines.push(`- **${issue.command.replace(/[\r\n|]/g,' ')}** — ${issue.occurrences} observation(s); first slot ${issue.firstSlot}, last slot ${issue.lastSlot}; identity \`${key.slice(0,16)}\`.`)
  }
  if (!t.uniqueIssues) lines.push('No missing documented commands recorded.')
  lines.push('', '## Recovery', '')
  for (const event of state.recoveries) lines.push(`- ${event.at} — ${event.kind}; recovered audit records: ${event.replayedAudits ?? 0}.`)
  if (!state.recoveries.length) lines.push('No scheduler restart recorded.')
  lines.push('', '## Evidence', '', 'Each completed slot has an immutable `audits/slot-*.json` and the native Omega checkpoint, result and events in its `slot-*` directory. Historical evidence is not modified.')
  return lines.join('\n') + '\n'
}
