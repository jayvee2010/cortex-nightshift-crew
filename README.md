<div align="center">

<img src="docs/assets/cortex-nightshift-hero.svg" alt="CORTEX Night Shift Crew: Your code has a night shift. A midnight engineering control room with five AI roles." width="100%" />

<br/>

# CORTEX <sub>Night Shift Crew</sub>

**You write the code. The crew takes the night shift.**

An autonomous, checkpoint-aware engineering crew that investigates repository problems, prepares safe fixes, and tells you what happened by morning.

[![Node.js](https://img.shields.io/badge/Node.js-22.18%2B-76E4C8?style=for-the-badge&labelColor=10182C)](package.json)
[![Omega](https://img.shields.io/badge/Future_AGI-Omega_1.7.0-7AB6FF?style=for-the-badge&labelColor=10182C)](nightshift/omega/package.json)
[![Tirion](https://img.shields.io/badge/Sonar-Tirion-C7A8FF?style=for-the-badge&labelColor=10182C)](backend/nightshift/tirion_worker.py)
[![License](https://img.shields.io/badge/License-MIT-F5C77B?style=for-the-badge&labelColor=10182C)](LICENSE)

**[▶ Explore the Shift Desk](index.html)** · **[☀ Read a real morning report](runs/omega-shift-2/MORNING_REPORT.md)** · **[⚡ Try the recovery test](#-pull-the-plug)** · **[🧾 Inspect the evidence](#-receipts-not-hype)**

<sub>Built for the [WeMakeDevs Night Shift Hackathon](https://www.wemakedevs.org/hackathons/nightshift) · December 17–23, 2026</sub>

</div>

---

## 🌙 Picture this

~~~text
11:48 PM   You close your laptop. A documented command has gone stale.
11:49 PM   Scout spots it. Triager decides whether it's safe to act.
12:02 AM   The workflow checkpoints its progress.
02:17 AM   Something crashes. The completed work is still on disk.
07:30 AM   You open a handover: evidence, proposals, blockers, next decisions.
~~~

**That's the vision:** *a repository maintenance team that works while humans are offline.* CORTEX doesn't need another chat window. It needs an issue to investigate, a clear safety policy, and a durable way to pick up where it left off.

> [!IMPORTANT]
> **What is real today?** The repo includes a five-role Omega architecture, tested checkpoint/recovery paths, a real Tirion worker integration, SonarQube adapters, isolated remediation proposals, and historical long-running Omega audit evidence. **The historical 6.5-hour Omega documentation shift did not run Tirion or produce autonomous fixes.** A fully verified unattended Omega → Tirion → candidate SonarQube → PR cycle is **not yet demonstrated**. See [the transparent status](docs/competition/DEC23_ENGINEERING_STATUS.md).

## 🕹️ Pick your path

| 👀 **I'm a judge** | 🧑‍💻 **I'm a developer** | 🛠️ **I want the internals** |
|:---|:---|:---|
| [See the evidence](#-receipts-not-hype) | [Run CORTEX](#-boot-the-crew) | [Inspect the architecture](#-under-the-hood) |
| [See the real bug](#-the-case-of-the-ghost-command) | [Pull the plug](#-pull-the-plug) | [Understand safety](#-the-safety-contract) |
| [Review the handover](#-your-morning-handover) | [Resume a shift](#-start-pause-resume) | [Read limitations](#-what-isnt-finished) |

## 👾 Meet the crew

*Five distinct responsibilities. One auditable engineering chain.*

| | Crew member | What they do | The question they answer |
|:---:|:---|:---|:---|
| 🔭 | **SCOUT** · The lookout | Reads repository health and collects findings. | *What changed? What's broken?* |
| 🧠 | **TRIAGER** · The strategist | Prioritises findings and applies risk boundaries. | *Should we touch this?* |
| 🛠️ | **FIXER** · The builder | Hands approved work to Tirion in an isolated workspace. | *What's the smallest safe patch?* |
| 🛡️ | **VERIFIER** · The skeptic | Checks diffs, tests, secrets and quality-gate evidence. | *Can we prove it's safe?* |
| ☀️ | **SCRIBE** · The storyteller | Produces a readable, evidence-linked handover. | *What does the human need to know?* |

<details>
<summary><b>🎭 Open the crew's shift notes</b> — how the roles hand off work</summary>
<br/>

**🔭 Scout → 🧠 Triager.** A finding includes source, rule, repository identity and context. Repeated observations are tracked instead of treated as brand-new work.

**🧠 Triager → 🛠️ Fixer.** Low-risk changes may be proposed; high-risk changes demand approval and critical actions are blocked. The policy is implemented in the Python risk classifier and reinforced by the TypeScript diff guard.

**🛠️ Fixer → 🛡️ Verifier.** The Tirion adapter can edit an isolated workspace. Local verification is distinct from SonarQube analysis of an exact commit. A successful model response is not automatically a safe fix.

**🛡️ Verifier → ☀️ Scribe.** The report must distinguish *proposed*, *locally tested*, *quality-gate verified*, and *awaiting human approval*. A draft PR is not a merge.

**Reality check:** the full five-role chain is represented across the architecture and code paths; the recorded documentation shift specifically shows live **classifier and reporter** Omega agents, not five agents independently remediating code all night.

</details>

## ⚡ How the night shift works

~~~mermaid
flowchart TD
    A["🌙 Start shift"] --> B["🔭 Scout: inspect repository"]
    B --> C["🧠 Triager: classify + deduplicate"]
    C --> D{"Safe to propose?"}
    D -->|"No"| E["🚧 Hold for human review"]
    D -->|"Yes"| F["🛠️ Tirion: isolated proposal"]
    F --> G["🛡️ Diff guard + relevant tests + secret scan"]
    G --> H{"Checks pass?"}
    H -->|"No"| I["🧾 Record failure / bounded correction"]
    I --> F
    H -->|"Locally tested"| J["🔎 Candidate-specific SonarQube gate"]
    J --> K{"Gate confirmed?"}
    K -->|"Not yet / failed"| E
    K -->|"Yes"| L["📬 Approval-ready draft PR"]
    E --> M["☀️ Scribe: morning handover"]
    L --> M
    B -.-> N[("💾 Omega checkpoints")]
    C -.-> N
    F -.-> N
    G -.-> N
    N -.-> O["↻ Resume after interruption"]
~~~

<sub>**Target architecture / development roadmap.** The repository implements parts of this sequence; the candidate-specific SonarQube verification and fully integrated live overnight remediation loop remain unverified. The diagram is not a claim of a completed end-to-end run.</sub>

## 🕵️ The case of the ghost command

A real documented drift in the target workload illustrates what CORTEX can discover.

<table>
<tr><th>BEFORE 🔴</th><th>DETECTED 🔍</th><th>PROPOSED ✅</th></tr>
<tr>
<td><code>npm run lint:console</code><br/>appears in the frontend README</td>
<td>The package manifest provides <code>lint</code>, not <code>lint:console</code></td>
<td>Correct the documentation in an <b>isolated review copy</b></td>
</tr>
</table>

**What actually happened:** the recorded Omega audit flagged the missing command and reported it for review. A separate Codex-authored patch was checked against a copy; **the unattended run did not fix or merge the target repo**.

<details>
<summary><b>🔎 Inspect the real case and evidence</b></summary>
<br/>

- [Original issue and reproduction instructions](SHIFT.md)
- [79-audit Omega run summary](runs/omega-shift-2/README.md)
- [Timestamped audit events](runs/omega-shift-2/shift.jsonl)
- [Proposed patch, separate from the unattended run](frontend.patch)
- [Checkpoint and writer validation mechanics](nightshift/omega/src/docs-workflow.ts)

**Why it matters:** a broken setup command is small, but it exposes the exact problem this crew is built to manage—repeatable maintenance work that should be found, prioritised, and handed over reliably.

</details>

## 📡 Receipts, not hype

<div align="center">

| ⏱️ **6h 30m** | 🔁 **79 audits** | 🧩 **158 agent runs** | 💾 **711 checkpoints** |
|:---:|:---:|:---:|:---:|
| Recorded Omega docs shift | One recurring documentation finding | Classifier + reporter roles | Reported checkpoint events |

</div>

**Historical evidence:** December 20–21, 2026, from the original project's documented execution. The source and scripts remained unchanged during the 79 audits. Tirion was **disabled** during that run; these are **not** 79 unique fixes.

| 📁 Evidence | What you can verify |
|:---|:---|
| [Full shift log](runs/omega-shift-2/shift.jsonl) | Timestamped audit activity |
| [Run explanation and receipts](runs/omega-shift-2/README.md) | Duration, agent identities, caveats and reproduction |
| [Receipt archive](runs/omega-shift-2/receipts.zip) | Per-audit checkpoint/result extracts |
| [Independent verifier source](verify-shift.mjs) | Checks duration, events, checkpoints and run consistency |
| [Night 1 report](runs/night-1/MORNING_REPORT.md) | Separate Python/Omega bridge run; includes a cold-start error |
| [Crash-recovery documentation](nightshift/omega/RECOVERY-UPGRADE.md) | What checkpointing saves, and what retries can still repeat |
| [Engineering status](docs/competition/DEC23_ENGINEERING_STATUS.md) | Current changes and unverified integrations |

<details>
<summary><b>🧪 Reproduce the archived timing and consistency checks</b></summary>
<br/>

From the repository root (Node.js 22.18+; Node 24 recommended):

~~~bash
python -m zipfile -e runs/omega-shift-2/receipts.zip runs/omega-shift-2
node verify-shift.mjs runs/omega-shift-2 --require-live
~~~

This verifies recorded evidence consistency. **It cannot independently prove that no human touched the original system.** Run the command on a clean checkout or disposable copy; extraction writes receipt files into the chosen directory.

</details>

## ☀️ Your morning handover

Instead of a wall of agent chatter, CORTEX aims to answer four questions:

| | Morning question | Evidence |
|:---:|:---|:---|
| ✅ | **What finished?** | Completed audits, outputs and verified steps |
| 🛠️ | **What changed?** | Proposed diffs and related test results |
| 🛑 | **What was refused?** | Holds, failures and actions awaiting approval |
| ↻ | **What survived a crash?** | Resumed checkpoint and preserved work |

**[Read the archived morning handover](runs/omega-shift-2/MORNING_REPORT.md)** · **[Explore the Shift Desk viewer](index.html)** · **[See the HTML report](runs/night-1/report.html)**

> [!NOTE]
> The Shift Desk is an evidence viewer, not proof of a connected live remediation console. Some demos use recorded or fixture data and are labelled accordingly.

## 🚀 Boot the crew

**Prerequisites:** Node.js **22.18+** (24 recommended), Python **3.12**, Git. For live modes, configure a supported Omega provider and the actual Tirion CLI. External services can incur charges.

<details open>
<summary><b>🟢 Mode 1: Run tests and inspect the product</b> (no live AI model required)</summary>
<br/>

~~~bash
git clone https://github.com/jayvee2010/cortex-nightshift-crew.git
cd cortex-nightshift-crew
# The recovery/safety improvements are currently under review, not on main.
git switch fix/omega-durable-resume

npm ci --ignore-scripts
npm run typecheck
npm run build
npm run test:coverage
npm run pull-the-plug

python -m pip install -r requirements.txt
python -m pytest backend/tests/test_nightshift.py backend/tests/test_issue_memory_durability.py backend/tests/test_remediation_safety.py -v
~~~

Open [index.html](index.html) in your browser for the read-only Shift Desk. The recovery improvements are on the [draft development branch](https://github.com/jayvee2010/cortex-nightshift-crew/tree/fix/omega-durable-resume), not yet merged into main.

</details>

<details>
<summary><b>🔵 Mode 2: Run one real Omega documentation workflow</b> (safe preflight)</summary>
<br/>

From \`nightshift/omega\`, after installing its dependencies:

~~~bash
cd nightshift/omega
npm ci --ignore-scripts

# Replace both absolute paths with your own trusted source and NEW state directory.
node --import tsx src/shift.mjs /absolute/path/to/target/frontend /absolute/path/to/new/shift-state --once
~~~

By default, the documentation workflow uses a scripted writer. Set \`DOCS_OMEGA_MODEL\` to a configured model to enable live model-backed agents. Set \`DOCS_ENABLE_TIRION=1\` and \`TIRION_BIN\`, \`TIRION_PROFILE\`, \`TIRION_MODEL\` only when the real worker is installed and configured.

</details>

<details>
<summary><b>🟣 Mode 3: Continue an interrupted shift</b> (development branch)</summary>
<br/>

Use the exact original source and state directory, preserving the original shift start and checkpoint:

~~~bash
cd nightshift/omega

node --import tsx src/shift.mjs /absolute/path/to/target/frontend /absolute/path/to/existing/shift-state --resume
~~~

For the one-cycle recovery path, add \`--once\`. **Never pass an archived evidence directory as an output location.** The scheduler refuses incompatible state rather than truncating evidence.

Details: [Recovery upgrade](nightshift/omega/RECOVERY-UPGRADE.md).

</details>

## 🔌 Pull the plug

*The computer crashes. The crew should remember what it already finished.*

~~~mermaid
sequenceDiagram
    participant A as Omega workflow
    participant D as Durable checkpoint
    participant X as New process
    A->>D: Save completed collect step
    Note over A: Process terminates
    X->>D: Load checkpoint
    D-->>X: Completed step + pending step
    X->>X: Resume pending work
    Note over X: Do not repeat checkpointed collect
~~~

~~~bash
# Existing project-level recovery demo
npm run pull-the-plug

# Additional Omega scheduler recovery tests (development branch)
cd nightshift/omega
npm run test:recovery
~~~

The fixture scheduler test and native Omega process integration test are separate. **The fixture is not a live Tirion or six-hour run.** Checkpoints avoid replay of completed *checkpointed* nodes; in-flight external side effects need idempotency or manual reconciliation.

## 🧬 Under the hood

| Layer | Technology | Real responsibility |
|:---|:---|:---|
| Orchestration | **Future AGI Omega 1.7.0** | Agent steps, handoffs, workflow checkpoints and resume |
| Coding worker | **Sonar Tirion** | Optional real headless coding worker; isolated proposals |
| Code intelligence | **SonarQube Cloud** | Quality-gate and issue data; candidate validation still pending |
| Safety | **Python + TypeScript guards** | Risk classification, diff constraints and secret scanning |
| Persistence | **On-disk state + issue ledgers** | Durable audits, deduplication, transitions and recovery context |
| Experience | **Shift Desk + morning reports** | Inspect findings, checkpoints, handover and historical receipts |
| CI | **GitHub Actions** | Build, tests, coverage and conditionally enabled Sonar scan |

<details>
<summary><b>🗂️ Expand the code map</b></summary>
<br/>

| Start here | Why |
|:---|:---|
| [\`nightshift/omega/src/shift.mjs\`](nightshift/omega/src/shift.mjs) | Durable overnight scheduler and \`--resume\` |
| [\`nightshift/omega/src/docs-workflow.ts\`](nightshift/omega/src/docs-workflow.ts) | Omega workflow and native checkpoint recovery |
| [\`nightshift/omega/src/tirion-docs-worker.ts\`](nightshift/omega/src/tirion-docs-worker.ts) | Real CLI handoff and isolated documentation patch |
| [\`backend/nightshift/remediation_loop.py\`](backend/nightshift/remediation_loop.py) | Risk-gated Git worktree proposals and draft PR path |
| [\`backend/nightshift/issue_memory.py\`](backend/nightshift/issue_memory.py) | Persistent issue identity and fail-closed ledger |
| [\`src/safety/diffGuard.ts\`](src/safety/diffGuard.ts) | Source change safety constraints |
| [\`src/adapters/sonar.ts\`](src/adapters/sonar.ts) | SonarQube integration |
| [\`nightshift/mcp/cortex_mcp_server.py\`](nightshift/mcp/cortex_mcp_server.py) | Read-only MCP access |
| [\`docs/competition/DEC23_ENGINEERING_STATUS.md\`](docs/competition/DEC23_ENGINEERING_STATUS.md) | What works, what is unverified, and what's next |

</details>

## 🛡️ The safety contract

> **Autonomous doesn't mean unaccountable.**

- **LOW** · Small documentation and narrowly scoped maintenance → eligible for a proposal.
- **MEDIUM** · Nontrivial code-quality changes → reviewable draft PR after local checks.
- **HIGH** · Authentication, CI, dependencies, infrastructure → human approval required.
- **CRITICAL** · Secrets, payments, destructive changes, core policy → block and escalate.

The project must **not** auto-merge unverified changes, rewrite historical logs, treat an unavailable SonarQube scan as passed, or claim that a successful CLI exit proves native Tirion coding work.

## 🧭 What isn't finished

The most important unfinished proof is **one actual end-to-end issue** flowing from an Omega finding through a Tirion-generated patch and candidate-specific SonarQube analysis to an approval-ready PR. The development branch also needs full CI and live integration verification.

**Repository ownership matters:** this is [\`jayvee2010/cortex-nightshift-crew\`](https://github.com/jayvee2010/cortex-nightshift-crew), a copy of the [original GaneshNair007 project](https://github.com/GaneshNair007/cortex-nightshift-crew). The historical [SonarQube project](https://sonarcloud.io/project/overview?id=GaneshNair007_cortex-nightshift-crew) and its reported passing gate belong to the **original**, **not** to an independently verified scan of this copy. The current PR is draft; \`main\` is unchanged.

<details>
<summary><b>📜 AI authorship, original project history, and evidence disclosure</b></summary>
<br/>

- **Sonar Tirion** authored test contributions in the original project's [PR #5](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/5) and [PR #6](https://github.com/GaneshNair007/cortex-nightshift-crew/pull/6), with recorded sessions described in [BUILD_LOG](docs/BUILD_LOG.md).
- **OpenAI Codex** contributed the original documented Omega workflow, scheduler, dashboard and recovery tests.
- **Google Antigravity** contributed project setup, command execution, verification and development glue.
- **OpenAI GPT-6** authored the later recovery, issue-memory and remediation-safety improvements in [this repository's draft PR #1](https://github.com/jayvee2010/cortex-nightshift-crew/pull/1), and this README redesign.
- This copy retains the original historical execution evidence unmodified. Previous runs, reports, timestamps and external quality-gate results are **not** evidence of new work in this copy.

</details>

---

<div align="center">

### ☀️ The best morning starts the night before.

**The point isn't to make AI look busy for six hours.**  
**It's to make the next engineer's morning measurably better.**

[**Read the morning report**](runs/omega-shift-2/MORNING_REPORT.md) · [**Examine the recovery work**](https://github.com/jayvee2010/cortex-nightshift-crew/pull/1) · [**Explore the source**](nightshift/omega/src/)

<sub>Made for WeMakeDevs Night Shift · MIT licensed · No invented agents, no fictional fixes, no fake green checks.</sub>

</div>
