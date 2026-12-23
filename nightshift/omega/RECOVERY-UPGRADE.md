# Proposed scheduler recovery upgrade (GPT-6 authored, not Tirion)

These files are a reviewable patch proposal, not historical execution evidence. They
must not be represented as an actual Night Shift run or a Tirion-authored change.

## Usage

From `nightshift/omega` after `npm ci` (Node >=22.18):

```sh
node --import tsx src/shift.mjs /absolute/source /new/shift-directory --once
node --import tsx src/shift.mjs /absolute/source /existing/shift-directory --resume --once
node --import tsx src/shift.mjs /absolute/source /new/shift-directory
node --import tsx src/shift.mjs /absolute/source /existing/shift-directory --resume
npm test
```

`--resume` refuses missing or mismatched state, and never deletes or truncates
historical logs. The scheduler stores its original start and configuration in
`shift-state.json`; completed audit records are installed immutably under
`audits/`. The lower-level Omega workflow still persists its own native
`checkpoint.json`, `result.json` and `events.jsonl` under `slot-*`.

An interrupted scheduler replays its immutable audit ledger and reconciles
already-successful Omega results before invoking a pending workflow. An
incomplete Omega run passes through the existing `tickDocs` -> `runDocs` ->
`runner.resume` native checkpoint path. A single-instance lock prevents
concurrent schedulers; restart may reclaim a lock only after confirming the
previous same-host PID is no longer present.

Finding identities include the canonical Git remote identity when available
(or `CORTEX_REPOSITORY_ID` when set; otherwise the absolute source path),
missing command and hash of relevant README command lines/command
availability, not unrelated README modifications. Repeated observations increment an existing issue rather
than creating new ones.

The morning report distinguishes audits, unique issues, repeated findings,
Tirion proposals, verified fixes, blocks, recoveries and human decisions.
**Important:** the current Tirion worker verifies its isolated README patch
with the scoped edit guard and manifest checks. It does not run a candidate-
specific SonarQube analysis. The report therefore does not count such a patch
as fully verified. No automatic merges are performed. Required live SonarQube
candidate analysis and repository regression tests remain an open integration
requirement; do not weaken existing quality gates to inflate these counts.

## Tests

`test/shift-state.test.mjs` verifies source-sensitive persistent dedup and
replay of immutable audit evidence. `test/shift-process.test.mjs` launches the
real scheduler process with an explicitly labelled stub Omega module, sends
SIGKILL after a completed fixture checkpoint and restarts the scheduler,
asserting no duplicate collection. `test/shift-omega-process.test.ts` starts
the *actual* Omega workflow process, kills it after a completed checkpoint,
and resumes via the production scheduler, verifying that collection happens
once. The native test requires Omega dependencies and has not been executed
in the preparation environment.

## Safety limitations

No workflow can promise exactly-once execution of an external action after a
crash at an arbitrary instruction unless the external service accepts a stable
idempotency key or provides a way to reconcile action status. The existing
Tirion worker is designed to fail closed when its proposal directory is left
non-empty but lacks a successful result; do not delete that directory and
blindly retry the action. Native Omega checkpoints prevent replay of
*completed checkpointed steps*, not necessarily in-flight external side effects.

If no Git remote or `CORTEX_REPOSITORY_ID` is available, the source directory
is the fallback repository identity. Keep the chosen identity stable across
restarts and migrations; changing it intentionally requires a new state
directory or an explicit issue-ledger migration.
