# CORTEX Night Shift Crew

> **Development repository:** [jayvee2010/cortex-nightshift-crew](https://github.com/jayvee2010/cortex-nightshift-crew). This repository is a copy of [GaneshNair007/cortex-nightshift-crew](https://github.com/GaneshNair007/cortex-nightshift-crew); original project contributions, Tirion sessions and historical evidence remain credited to their actual authors. The new recovery and remediation safety work is documented in [draft PR #1](https://github.com/jayvee2010/cortex-nightshift-crew/pull/1) and [engineering status](docs/competition/DEC23_ENGINEERING_STATUS.md) and was written with GPT-6, **not Tirion**.
>
> **Verification boundary:** The SonarQube project and historical gate shown below belong to the GaneshNair007 project. They do **not** establish that this copy's new commits or `main` have been scanned and passed. Configure and validate a SonarQube project for this repository before claiming an independent qualifying gate. New draft PR changes are unmerged and live Omega/Tirion integration tests have not been independently completed.


A standalone, **WeMakeDevs Night Shift** (Dec 17–23, 2026) autonomous overnight SRE agent crew using **Future AGI Omega**, an optional **Sonar Tirion** worker, and **SonarQube Cloud**.

- **Target repository maintained overnight:** [`GaneshNair007/CORTEX-CLOUD-AUTOPILOT-`](https://github.com/GaneshNair007/CORTEX-CLOUD-AUTOPILOT-) (frozen pre-event workload; no code copied into this repo)
- **Live target dashboard (phone & desktop):** [`cortex-cloud-autopilot.vercel.app`](https://cortex-cloud-autopilot.vercel.app)
- **SonarQube Cloud Quality Gate (this repo):** [Live status — GaneshNair007_cortex-nightshift-crew](https://sonarcloud.io/project/overview?id=GaneshNair007_cortex-nightshift-crew) (`GATE=OK`, **`78.7%` coverage** imported via CI, `0` bugs/vulns/smells/hotspots)
- **6.5-hour Night Shift evidence:** [`runs/night-1/MORNING_REPORT.md`](runs/night-1/MORNING_REPORT.md) | [`runs/night-1/report.html`](runs/night-1/report.html) | [`runs/night-1/run_log.jsonl`](runs/night-1/run_log.jsonl)
- **Scope:** Created inside the Dec 17–23, 2026 hackathon window. Only `@future-agi/omega-*` packages are used (never `@omega/*`).

## Architecture

| Component | Path | Purpose |
| --- | --- | --- |
| **TypeScript Omega 5-role crew** | [`src/workflow/nightshiftCrew.ts`](src/workflow/nightshiftCrew.ts) | 5-role SRE society (`scout`, `triager`, `fixer`, `verifier`, `scribe`) on **`@future-agi/omega-core@^1.7.0`** (`runSocietyTree`) with deterministic `verifyCrewArtifact` gate. |
| **Deterministic diff guard** | [`src/safety/diffGuard.ts`](src/safety/diffGuard.ts) | Blocks protected paths, `.env*` secret files, lockfiles outside dependency lane, `NOSONAR`, `# nosec`, `eslint-disable`, test skips, and secret tokens. |
| **SonarQube Cloud adapter** | [`src/adapters/sonar.ts`](src/adapters/sonar.ts) | Reads live quality gate status and open issues from SonarQube Cloud. |
| **Morning report HTML CLI** | [`src/cli.ts`](src/cli.ts), [`src/report/morning.ts`](src/report/morning.ts) | Generates mobile-friendly light/dark `runs/night-1/report.html` from real run logs + live SonarQube Cloud API. |
| **Log verifier** | [`scripts/verify-log.mjs`](scripts/verify-log.mjs) | Verifies JSONL integrity, monotonic timestamps, `>= 6h` duration, inter-cycle gap ceiling, and Omega completion counts. |
| **Pull-the-plug test** | [`scripts/pull-the-plug.mjs`](scripts/pull-the-plug.mjs) | Simulates mid-cycle crash after step 2/5 and verifies atomic checkpoint resume (`resumed_from_checkpoint: true`). |
| **Python Omega bridge & runner** | [`backend/nightshift/omega_bridge.py`](backend/nightshift/omega_bridge.py), [`backend/nightshift/runner.py`](backend/nightshift/runner.py) | Connects to `omega serve` or local `omega agents run --model ollama:llama3.1:latest` with atomic checkpoints and 6+ hour unattended scheduling. |
| **Sonar Tirion worker & rules** | [`nightshift/tirion/rules.md`](nightshift/tirion/rules.md), [`backend/nightshift/tirion_worker.py`](backend/nightshift/tirion_worker.py) | Overnight guardrails + sanitized headless `tirion --prompt` execution (`shell=False`). |
| **Closed-loop auto-PR** | [`backend/nightshift/remediation_loop.py`](backend/nightshift/remediation_loop.py) | `SonarQube open issue` → isolated `nightshift/fix-*` branch → `tirion --prompt` → `pytest` + secret scan → draft PR only if checks pass. |
| **OTel-compatible tracing** | [`backend/nightshift/telemetry.py`](backend/nightshift/telemetry.py) | Structured GenAI spans (`trace_id`, `span_id`, `duration_ms`, `gen_ai.agent.name`). |
| **Read-only MCP server** | [`nightshift/mcp/cortex_mcp_server.py`](nightshift/mcp/cortex_mcp_server.py) | Stdio JSON-RPC MCP server exposing `get_nightshift_status`, `get_morning_report`, and `get_sonarqube_status`. |

## Quickstart & Verification

```powershell
# TypeScript crew
npm install
npm run typecheck
npm run build
npm run test:coverage
npm run verify:log
npm run pull-the-plug
npm run report:html

# Python runner & tests
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m pytest backend/tests/test_nightshift.py backend/tests/test_issue_memory_durability.py backend/tests/test_remediation_safety.py -v
```

### Run a 6+ hour unattended shift

```powershell
$env:OMEGA_CLI_MODEL = "ollama:llama3.1:latest"
python -m backend.nightshift.runner --duration-minutes 360 --interval-minutes 30
```

Add `--enable-tirion` when `tirion` CLI is installed on `PATH`. Stop mid-cycle (`Ctrl+C`) and re-run without `--reset` to resume from `runs/checkpoint.json`.

## Verified Night 1 Run (`runs/night-1/`)

- **Window:** `2026-12-20T05:24:51Z` → `2026-12-20T11:54:38Z` (**6h 29m 47s**, maximum observed gap 30.51 minutes)
- **Cycles:** **14/14** `ok` (**13/14** live Omega + Ollama `llama3.1:latest` completed; Cycle 1 cold-start `omega=error` honestly logged)
- **Verify locally:** `npm run verify:log`

## Integrated maintenance workflow

The [live preflight](nightshift/omega/evidence/live-preflight.jsonl) ran against Cloud Autopilot frontend documentation with two actual Omega agent steps and a local Ollama provider. The classifier selected lint for review when lint:console was missing. A policy tool checked that lint exists. The independent comparison found the same missing command and verified the writer. This is a single audit, not a six-hour certificate. Tirion was disabled. The [Sonar snapshot](nightshift/omega/evidence/sonar-summary.json) contains aggregate counts only. All six target findings were held for owner review.

From the repository root use Node 24, Git and Python 3.12. Run npm ci --ignore-scripts at the root and in nightshift/omega. Build the root package before the ledger tests. For a read-only current issue review run node nightshift/omega/src/sonar-review.mjs. An inaccessible or incomplete issue list raises an error.

For a fresh shift in PowerShell with a running local Ollama server and an existing model, replace the source path below with the trusted frontend checkout. Keep the process running on a host that stays awake.

~~~powershell
$env:DOCS_OMEGA_MODEL = "ollama:llama3.1:latest"
New-Item -ItemType Directory -Force runs | Out-Null
node nightshift/omega/src/shift.mjs ../CORTEX-CLOUD-AUTOPILOT-/frontend runs/overnight
~~~

In a second terminal run node monitor.mjs runs/overnight. After completion run node verify-shift.mjs runs/overnight --require-live. This compares monotonic duration, unique workflow and agent IDs, trace IDs, decisions, checkpoints and report checks. The monitor never restarts the job. Publish only reviewed, redacted evidence. Independent review of authorship and human intervention is still necessary.

The CI verification job builds the packages and retains coverage artifacts. The separate scanner job is opt-in via SONAR_CI_ENABLED=true after an owner-approved transition from Automatic Analysis and provision of SONAR_TOKEN. A skipped scanner is not proof of coverage import. Never weaken the project gate. No target changes or automatic merges are made.

## Reproduce the documentation audit

Open [Shift Desk](index.html) locally and compare the original and patched audits. [SHIFT.md](SHIFT.md) documents the real Cloud Autopilot case and the distinction between an isolated recovery test and an overnight shift.

Run from the repository root with Node 24, Git and a trusted checkout. These commands leave the target repository unchanged.

```powershell
npm ci --prefix nightshift/omega --ignore-scripts
node --test nightshift/omega/test/docs-workflow.test.ts nightshift/omega/test/tirion-docs-worker.test.ts
node nightshift/omega/src/docs-workflow.ts --demo runs/recovery-check
node nightshift/omega/src/shift.mjs ../CORTEX-CLOUD-AUTOPILOT-/frontend runs/preflight --once
```

For live execution configure DOCS_OMEGA_MODEL, DOCS_ENABLE_TIRION=1, TIRION_BIN, TIRION_PROFILE and TIRION_MODEL before the preflight. Use fresh output directories. Inspect the actual session and the proposal before enabling recurring work. A configured model may incur charges. See [Tirion local model setup](https://www.tirioncode.com/docs/local-models/).

A changed file must pass the command comparison and preserve unrelated lines. The worker checks structured CLI results for a completed session and successful tools. Stand-in executables in the tests are labelled testHarness. Inspect README.patch under the slot's tirion-proposal directory. From the target checkout root, check the patch with `git apply --check --directory=frontend PATH_TO_PATCH`. Review manually before opening a PR. No automatic merge occurs.

For a full shift omit --once and use runs/overnight. In another terminal run `node monitor.mjs runs/overnight`. The monitor observes progress every 30 seconds and runs the evidence verifier on completion. It stops on stalled runs. The default writer is scripted. Neither a successful timing check nor a successful test proves Tirion authorship.

## Honest Known Limitations

- **Tirion headless model constraints:** Local 8B `llama3.1:latest` emits plain-text JSON without native tool calls (`sess_efbba65d629d9b77`), and Groq free tier hits 7k–8k TPM caps vs Tirion's ~11k–12k default Turn-1 prompt (`413`). **Mitigated** via compact mode (`nightshift/tirion/compact_instructions.md`, `--no-subagents`, `--allow-tool`), which cut Turn-1 to ~3.9k–5.7k tokens and enabled native `read_slice` and `write_file` tool calls on `openai/gpt-oss-120b`.
- **SonarQube coverage import:** **Active** via CI (`SONAR_TOKEN` + `SONAR_CI_ENABLED=true`): **`78.7%` coverage**, `GATE=OK`, `0` bugs/vulns/smells/hotspots, `0.0%` duplications.
- **Night 1 vs Omega Shift 2:**
  - `runs/night-1/` executed on the Python runner (`backend/nightshift/runner.py`) with live Ollama + Omega CLI (**6h 29m 47s**, 14/14 healthy, 13/14 live Omega).
  - `runs/omega-shift-2/` executed on the TypeScript Omega 1.7.0 scheduler (`nightshift/omega/src/shift.mjs`) against `CORTEX-CLOUD-AUTOPILOT-/frontend`: **`2026-12-20T17:09:36.669Z` → `2026-12-20T23:39:36.162Z` (6.50h, 79/79 audits, 0 errors, `writerVerified: true` on `ollama:llama3.1:latest`)**, verified with `node verify-shift.mjs runs/omega-shift-2 --require-live`. Consistently caught real `lint:console` drift at `frontend/README.md:54`.
- **Local vs phone access:** `http://localhost:3100` is only reachable on the dev laptop; use [`https://cortex-cloud-autopilot.vercel.app`](https://cortex-cloud-autopilot.vercel.app) on a phone.

## Verified Tirion PRs & Pull Requests

- [PR #1](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/1) (`merged`) — TypeScript Node 22 + Vitest + `@future-agi/omega-*@1.7.0` bootstrap
- [PR #2](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/2) (`merged`) — Hash-chained ledgers, `verify-log`, secret scanner, and CI workflow
- [PR #3](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/3) (`closed`) — Superseded by PR #4
- [PR #4](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/4) (`merged`, `b1ade2e`) — Live Omega triage, Shift Desk, checkpoint recovery, coverage CI
- [PR #5](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/5) (`merged`, `bd39805`, **`Built-with: Tirion`**) — `test/diffGuardLimit.test.ts` (`sess_3bc48ec21778e653`; `diffGuard.ts` **100%** coverage)
- [PR #6](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/6) (`merged`, `409b0ed`, **`Built-with: Tirion`**) — `test/sonarEdges.test.ts` (`sess_4462970ce960fcd4`; `sonar.ts` **100%** coverage)
- [PR #7](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/7) (`merged`, `5969529`) — Live shift integrity verification
- [PR #8](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/8) (`merged`, `4c960ff`) — Distinguish missing vs zero SonarQube counts
- [PR #9](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/9) (`merged`, `f45e085`) — All 79 live Omega audit receipts verifiable from a fresh checkout
- [PR #10](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/10) (`merged`, `63a411a`) — Runtime coverage & regression tests (`78.7%` SonarCloud coverage)

## AI Coding Tools Disclosure

- **Sonar Tirion (`0.5.0.983`)** — authored unit test PRs [#5](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/5) and [#6](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/6) via live headless native tool calls (`read_slice`, `write_file`), logged verbatim with 1-line glue fixes in [`docs/BUILD_LOG.md`](docs/BUILD_LOG.md) and [`docs/FEEDBACK_NOTES.md`](docs/FEEDBACK_NOTES.md).
- **OpenAI Codex** — implemented the durable documentation workflow, scheduler, Shift Desk dashboard, recovery tests, and coverage CI integration (PR #4).
- **Google Antigravity** — project lead, terminal operator, compact-mode workaround, verification scripts, and scaffolding/testing glue.

## License

[MIT License](LICENSE)
