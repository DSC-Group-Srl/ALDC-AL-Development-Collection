# ALDC Core Changelog
## [11.7.2] - 2026-12-29

### Fixed

- A work note Business Central refuses because a permission is missing stays on the PC and is offered again, instead of being set aside for good.

## [11.7.1] - 2026-12-29

### Fixed

- **Two sessions can no longer use the same test environment at once**: only the session that holds the lane lock releases it, and a lock in use never looks abandoned.
- **`cleanup_merged.sh` keeps a branch just created**: with no commits of its own yet, it was taken for merged and deleted.
- **`sync_main_test.sh --fix`** leaves the branch as it was when a later merge conflicts, as its message says.
- **BCQuality updates again after an interrupted download**: the lock left behind expires.
- **Accented paths and Windows line endings**: answers, spec checks, large-file reads and telemetry work under a path such as `C:\Users\Nicolò`, and specs with CRLF line endings are checked.
- **Release guard**: `2>&1` and the other redirections no longer make a single `gh workflow run` look like several commands, nor hide the workflow name.
- **Generic agents**: research, reports and tasks that forbid touching `.al` files are no longer launched as `al-developer`.
- **A second Issue in the same session**: `BC Issue: <number>` in a new brief, or a spec named in it, moves the session to that Issue; before, telemetry and notes stayed on the first.
- **The Issue is read more carefully**: a passing mention or a reference such as `2026-118` is not an answer, two specs of the same branch with different Issues are asked about, and a session started as an agent is asked too. The answer is also found where Git Bash's HOME is not the Windows user folder.
- **Telemetry**: al-lint really runs at hand-off (it always reported 0 on Windows; now the fields are absent when it cannot run), the reasons in the `Rework:` line are the ones the parser knows, a conductor run is credited to its own session, a failed version report is sent again, and `report.py` no longer stops on a Windows console.

## [11.7.0] - 2026-12-29

### Added

- **The Issue is asked before `al-developer` too**: a session not linked to an Issue is asked once, before the first launch. "No Issue" stays a valid answer. A launch from a subagent is not asked.
- **A generic agent asked to change AL is launched as `al-developer`**: `general-purpose`, `claude` or no type, same prompt and options. Research and reviews are left alone. Kill switch `ALDC_AGENT_ROUTE_DISABLE=1`.
- **A generic agent can no longer edit `.al` files**: it is told to hand the change to `al-developer`. Text typos still pass, 3 per agent.
- **BCQuality evidence of `al-developer` in the telemetry**: rules applied, prescribed and deviations declared. A resumed agent's report is counted once.

### Fixed

- **Hooks and MCP servers start when the plugin folder has a space in its path** (for example a Windows user name with a space). Before, every guard was silently off there.

## [11.6.3] - 2026-12-29

### Fixed

- **Work notes on the Issue are asked for again**: the Stop hook kept silent whenever anything ran in the background, so a command that checks something every 10 minutes silenced it for the whole session. Now only a working agent keeps it silent, not a background command or monitor.

### Added

- **Telemetry of the work notes**: every step is an `AldcHook` event with `hook=issue-note` (asked, saved, sent, refused, and the same for the two questions to the developer). No text, customer or project of the note is sent.

## [11.6.2] - 2026-12-29

### Fixed

- **Self-tests no longer send telemetry**: `tools/git/test_git.sh` and the `conductor-guard` and `main-thread-guard` self-tests turn Application Insights off. They had sent 1,729 `AldcHook` events that looked like real guard decisions; those rows were deleted.

## [11.6.1] - 2026-12-28

### Changed

- **AL-Go signing**: `skill-al-go-workflows` and `skill-al-go-backport` describe Azure Artifact Signing, which signs AppSource apps automatically in the CI/CD Build job. The local signing job, its runner and its secrets are gone from the instructions. New failure rows for repos still on the old workflow, and a check for backports cut from an older tag.

## [11.6.0] - 2026-12-27

### Added

- **Two questions to the developer** (`skill-bc-issue` §6, `tools/issue/questions.txt`; to turn them off see the README, *Questions to the developer*). *Is the estimate enough?* is asked once per Issue, at half of the estimate, at 80% when it is over 8 hours, and the answer goes in the note on the Issue. *What is the work for?* is asked when a session without an Issue has changed at least 20 lines of a customer's app, once a week per app; the developer is told at once that the answer goes to the project manager and approves it before it goes out. When Business Central refuses it, the answer stays on the PC. With the setting off nothing changes.

## [11.5.0] - 2026-12-27

### Added

- **Work note on the Issue**: when the developer has committed something on work linked to a Business Central Issue, bc-dev writes a short note on the Issue by itself at the end of the turn, at most every 4 hours: what is done, what is missing, which problems came up (`skill-bc-issue` §5, `tools/issue/note.py`, new `Stop` hook). The note is kept on the PC until Business Central confirms it: with no connection, no credits or the page not published yet it goes out the next time, and a note sent twice is written once. Nothing waits for it. Kill switch `ALDC_ISSUE_NOTE_DISABLE=1`.

### Changed

- **bc-guard lets that one write through**: `Create_IssueNoteRequest_PAG75123` with the parameters of a note saved on the PC, and nothing else in the call. On the Issue the session is linked to it goes out by itself; on any other Issue, or from a session without one, the guard asks the developer first, showing the Issue and the first words of the note. Every other write is denied or confirmed as before.

## [11.4.8] - 2026-12-27

### Fixed

- **Business Central reads were blocked**: the Business Central MCP server now has `bc_actions_read` and `bc_actions_write` in place of `bc_actions_invoke`, and bc-guard denied both as unknown tools, so no Issue could be found or linked. `bc_actions_read` runs `List_` actions only; `bc_actions_write` takes only the object ID range claim, which still asks the user; everything else stays denied. `bc_actions_invoke` works as before on servers not yet updated.

## [11.4.7] - 2026-12-23

### Fixed

- **Spec check without the full path**: a spec named only by file name or partial path is searched in the whole repository. Equal matches are settled by the folders written, then by the `**Branch:**` line; the check asks only when nothing or more than one match is left. `spec_guard.py check` also takes a name.

## [11.4.6] - 2026-12-22

### Fixed

- **Token totals counted several times**: a background agent stops many times and every stop sent its whole total again (94.9B tokens reported against about 27.6B used, September to December). Each `AldcPhase` now covers its own stop, with `agentRun`, `agentStop` and `cumTokensTotal`; `/bc-dev:al-metrics`, E1 and X1 also read the older rows correctly.
- **Waiting on its own agents counted as human wait**: al-conductor stopping with background tasks still running no longer opens the human wait, so `activeSeconds` includes that time.

## [11.4.0] - 2026-12-15

### Changed

- **One docfx site per guide, with a language switcher**: each guide (`guides/functional`, `guides/customer`, `guides/developer`) is one site with a `docfx.json`, `locales.json` and `index.html` at the guide root and its languages in `it-IT/` and `en-US/`; the reader switches language in the site (docfx 2.82 locale selector). The language folders do not move, so Code Reader, bc-tutorial-kit and the parity and leak checks keep working. docfx 2.82 or later is required (.NET 10).
- **One shared theme per repo**: `guides/theme/` (master copy in `skill-guides-common/references/theme/`) replaces the per-site copies; repo colours go in `app.css`. Search shows only the current language's pages. AL code blocks are highlighted in every guide.
- **Partner guide**: aldoc builds the reference into every language folder (each needs `aldoc.json`), so the Italian site has the reference and links it like the English one. No links between language folders. The aldoc lookup prefers the `net10.0` build.
- **Publishing**: the customer and partner guides of AppSource apps are published to `https://dsc-group.net/docs/<App>/{customer,developer}/<lang>/` by the al-appsource `PublishGuides.yaml` workflow when their state is `final`; the internal guide is never published.

## [11.3.0] - 2026-12-15

### Changed

- **Specs leave nothing for "later"**: everything connected to the requirement is specified or asked. The spec template gets a `**Source:**` line, *In scope* plus an *Excluded by the user* table, a §1b Requirement coverage table (every requirement point → spec section, open question or a user-decided exclusion) and a §12 Open Questions table with answers, required at every tier. `/bc-dev:al-spec-create` asks every open question with AskUserQuestion before handoff and always writes the `**BC Issue:**` line. Size caps never trim scope; al-conductor, al-architect and the planning subagent treat a cut as a question for the user; al-review-subagent blocks on a coverage row with no code (`native:coverage`). Agents deferred hard parts as "fase 2" / "follow-up" in real specs (cross-company scheduling, dead-letter handling, payload limits) without asking anyone.
- **Spec guard** (`tools/spec-guard/`): each answer given through AskUserQuestion is recorded as `A-<n>` in `.dsc/answers.jsonl` (git-ignored, shared with blazor-dev; agent writes to it are denied); a spec, plan or architecture write that adds deferral wording (EN + IT) lands with a warning; launching al-conductor, or a developer with a spec, is denied while the spec has an open question, an exclusion without a recorded answer about that part, or an empty coverage cell (inside `tools/issue/run_guard.sh`). Kill switch `ALDC_SPEC_GUARD_DISABLE=1`.
- **Guards fix the call instead of denying it**, so the agent does not spend another round: the read-guard returns lines 1-350 plus a tree-sitter outline of objects, procedures, triggers, fields and actions with their line ranges (the old guard denied 483 reads in 90 days), only for AL source inside the repo, never logs; a Bash wait loop without a limit is wrapped in `timeout 540` (only the loop, never a background command); the AL-Go guard appends the fixed release inputs and strips added override lines; the Freshdesk guard makes a public note private and asks. Rewrites chain through the PreToolUse dispatcher (`tools/hooks/chain.py`).
- **Fewer wasted output tokens on denied calls**: a UserPromptSubmit reminder says code edits go to al-developer before the model writes them; the routing text starts with that rule; the main-thread deny is one line and asks not to paste code into the brief; the spec guard warns about unanswered questions when the spec is saved, before the conductor brief is written.
- **Guard telemetry**: every guard decision is an `AldcHook` event (`hook`, `decision`, `rule`, `agent`, `inputChars`) via `tools/metrics/hook_event.sh` / `.py`; `AldcRead` gains `agent` and `via`. KQL H1–H4 (decisions, output spent on denied calls, retries, read-guard before/after). The rework hook no longer asks the agent for an extra command: `Rework: <reason>` in the report is parsed at SubagentStop.

### Fixed

- **Merge guard asked about the user's own PRs**: 55 of 58 prompts in local transcripts were the user's own PRs (none was a colleague's). It now expands shell variables, loops and `set --`, follows `cd` / `git -C`, ignores heredoc bodies, lists the repo's open PRs when the selector stays unresolved, and caches the login 24 h. A replay of the 56 real commands gives 0 prompts; a colleague's PR still asks.
- **conductor-guard never fired**: it compared `al-conductor` with the prefixed agent type `bc-dev:al-conductor`.
- **False positives**: the `startup_failure` hint fired on any output containing the word (it matched its own file name in `cat hooks.json`); the wait-guard matched words inside quotes, commit messages and paths; the AL-Go guard matched "go-live" in prose and workflow names in descriptions or commit messages.
- **Comment guard**: an edit that only added a comment became a no-op Edit and failed; it now says there is nothing to change. Notice line numbers are file lines. The `Commit()` comment is accepted above blank or attribute lines before the call.
- **One bash process per PostToolUse call**: the wait-guard post hook and the startup_failure hint ran as two parallel processes; `tools/hooks/posttooluse_shell.sh` runs both.

## [11.2.0] - 2026-12-14

### Changed

- **The comment guard cleans up instead of refusing**: an edit that adds a forbidden comment is no longer denied (which cost the agent a second round). The guard removes the comments it adds from the Write/Edit before it lands (`updatedInput`: a whole-line comment takes its line with it, a trailing one takes the blanks before it) and tells the agent what it removed and why (`additionalContext`). It makes no permission decision, so the user's normal permission flow still applies. Comments already in the replaced text are left alone. The PreToolUse dispatcher lets a rewrite win over other non-deny outputs; a deny from any guard still wins over everything.

## [11.1.0] - 2026-12-14

### Fixed

- **AL telemetry only from AL work**: subagent phases and heartbeats are recorded only when an AL app is found at, under or above the folder, and never for another plugin's agents (`blazor-dev:*`). Blazor and other non-AL subagents had sent 2,700 phases and 29 billion tokens into the AL resource, more than all AL sessions together. The Blazor rows already there were copied to the Blazor App Insights (`migratedFrom`, `origTimestamp`).
- **A subagent working below its app finds the app**: `project_hash` / `project_name` also look at the folders above cwd up to the repository root, so a subagent in `app/requirements/in-progress/<req>` keeps its project.
- **`bcqMounted` means what it says**: sent only when the report carried a BCQuality line. Before, every record without one was sent as `false`, and about 97% of phases looked like "BCQuality not mounted". The health check (query 7 and the workbook tile) counts versions from 11.1.0 on.
- **Fix-round reports are read**: the parser accepts the BCQuality and `bcq` lines without the emoji and the release tag as the pin (`BCQuality: … v1.11`, `bcq 0/0 applied`, `bcq n/a`); the implementer is told to keep the exact marker lines in every return.
- **Wave verdicts from one closed set** (`APPROVED` · `APPROVED_WITH_RECOMMENDATIONS` · `NEEDS_REVISION` · `FAILED` · `NOT_REVIEWED` · `OTHER`): over 20 spellings had arrived (`NEEDS_REVISION-fixed`, `approved`, `pending-review`…). A wave approved after fix rounds is `APPROVED`.
- **L1 and L2 queries parse**: `project` and `where` are reserved words in KQL and are now quoted (`customDimensions['project']`).

## [11.0.0] - 2026-12-11

### Changed

- **BCQuality v1.11** (pin `39daa488`): 137 new articles (sales-purchase, warehouse, finance-extensions, projects, manufacturing, inventory, pricing, subscription-billing, Shopify, service, e-documents, xmlport…), 23 changed, 1 removed. `al-lint` rebuilt from dsc-code-reader `37f2b31` with the full re-triage: 492 articles, 97 tier A, 217 tier B, 178 tier C.
- **al-lint is blocking** (breaking): findings on changed lines must be fixed before `al-developer`, a conductor work package or a wave is done; `al-review-subagent` answers NEEDS_REVISION on unfixed findings; al-lint not running is a failed gate the user acknowledges. `stable` and `experimental` rules are enforced, `info` stays advisory. A confirmed false positive is reported as `lint-fp:<slug>` and filed as plugin feedback.
- **Every decision goes to the shared knowledge base** as it happens (choice, reason, alternatives turned down, conventions, scope cuts, workarounds, failed attempts, each `lint-fp`); agents without KB write tools end their report with a `### KB` section that the caller writes.

## [10.18.0] - 2026-12-11

### Fixed

- **Given/When/Then step lines in test codeunits** (`// [FEATURE]`, `[SCENARIO]`, `[GIVEN]`, `[WHEN]`, `[THEN]`; one per step, tag in brackets, short text) are an explicit exception to the no-comments rule in `Subtype = Test` codeunits. The guard accepts exactly this format there and denies it elsewhere; `al-comment-cleanup`, dredd Check J, `skill-testing`, the implement and review subagents and the rules now agree (dscgroup-bc-nav-agentic-dev#129).

## [10.17.0] - 2026-12-11

### Fixed

- **AldcCatch kept the catch, lost the machine**: its `where` (same-session / later-session) overwrote the identity `where` (local / cloud) on every catch. Now `catchWhere`; W2 reads older rows from `where`.
- **Work-ledger events carry `schema`** (`4`) on AldcWork, AldcCatch and AldcChurn.
- **Issue on ledger and rework events**: AldcWork, AldcCatch and AldcChurn carry `issueNo` + `issueSource` from the session's link, its conductor run's spec, its branch's spec, or another session on the same repo and branch; AldcRework carries the current session's Issue.
- **W1 no longer returns Infinity/NaN** for a mode with no AI lines (mode `none`); W3 and W6 guard the same division.
- **Rework reasons no longer vanish**: a reason outside the list (`misunderstanding`, `Bug`, …) was dropped and the row arrived empty. Synonyms are mapped, anything else is `unknown` with `reasonFallback=true`; the detection starts after the hook has asked.

### Added

- **AldcRework `aiWritten`** (`true` · `false` · `unknown`, plus `aiLines`) from the work ledger's hashes of AI-written lines.
- **Handoff on every closed work session**: measured by `ledger.py` when it closes without a SessionEnd (`handoffAt=close`).
- **AldcTask estimate**: `modelP50Min` / `modelP80Min` from the stima-sviluppo model (`eta_model.json`), and `testCodeunits`.
- **Closing step** in `al-developer` and `al-conductor`: uncommitted AL files are listed and the user is asked once to commit, open a PR or discard.

### Changed

- **Only corrections are a quality signal**: W1, W2, W3, T1 and the README show `correctionsPer100`; follow-up requests and later edits are labelled not quality.

## [4.2.0] - 2026-06-12

### Fixed

- **Fase 0 conformidad** (PR #74): contadores contradictorios en CLAUDE.md, 3 enlaces rotos en README, primitivos sin declarar en aldc.yaml (al-triage, skill-manifest, skill-contribution-assistant, al-agent.build-instructions), y fichero `packages/foundation/skills/skill-manifest/SKILL.md` truncado (afectaba al empaquetado del VSIX).
- Contadores del banner de `install.js` alineados con la realidad (10 agentes / 16 skills / 11 workflows / 9 instructions).

### Added

- `ARCHITECTURE.md` — mapa fuente ↔ generado ↔ canal de distribución.
- `scripts/check-conformance.js` — verificador de conformidad, integrado en CI.
- `scripts/sync-foundation.js` — sincronización raíz → packages/foundation (fuente del VSIX), con modo `--check` en CI.
- Nota de contexto del ecosistema (CIRCE → Copilot Studio, DELFOS → Power BI) en skill-manifest.

### Removed

- `packages/foundation/skills/skill-manifest/samples/` (duplicado de `examples/`, sin referencias).

## [4.1.1 – 4.1.8]

- Releases solo de la extensión VS Code en el Marketplace (sin cambios de framework en este repositorio).
## [4.1.0] - 2026-06-05

### Changed

- **Trimmed always-on entrypoint (~31% lighter)** — consuming projects receive the leaner Copilot entrypoint on install; less context injected on every request.
- **Narrow instruction globs** (`applyTo` by object type) — only rules for the file being edited are loaded.
- **Conductor context passing** — passes curated context excerpts to subagents instead of whole files.
- **Condensed primitives** (agents, instructions, skills) — behavior and orchestration preserved.
- **BCQuality task-context built once and passed inline** — no re-derivation per call.

### Added

- **BCQuality** — optional external, citable BC knowledge layer for reviews & audits: a pinned fork consumed externally (multi-root), `external.bcquality` configuration, install scripts (`tools/bcquality/`), a multi-root `aldc.code-workspace`, evidence validation (pin coherence + citation resolvability) wired into CI, and a full guide (`docs/bcquality.md`). Graceful native A–G fallback when absent — never blocks.
- **`@AL Triage`** — reactive diagnosis agent (read-only on code).
- **`@Dredd`** — independent static auditor (read-only on code; BCQuality-cited advisory verdict).
- **`skill-contribution-assistant`** — guided contribution workflow.
- Restored **full `architecture` and `spec` templates** with section-complete authoring guidance.

## [4.0.0] - 2026-05-30

### Token Efficiency & Foundation Restructure

**Breaking Changes:**

- Primitives reorganized into a `packages/foundation/` structure (agents, instructions, prompts, skills) alongside the existing root layout
- Agent, instruction, and skill content condensed to reduce token consumption — wording and structure changed, behavior preserved

**Added:**

- `packages/foundation/` package layout for framework primitives
- Architecture Decision Records (`docs/decisions/`): ADR-0001 (Phase 1 restructure), ADR-0002 (distribution lifecycle), ADR-0003 (package structure)
- `al-agent.build-instructions` prompt
- `skill-manifest` SKILL entry and `skill-agent-task-patterns` usage examples

**Changed:**

- Agents, instructions, and skills optimized for lower token footprint while preserving behavior and orchestration
- Documentation templates (spec, architecture, delivery, technical-spec, test-plan) condensed for token efficiency
- Prompts revised for conciseness and clearer GitHub Copilot alignment
- All instruction files and templates translated to English

## [3.2.3] - 2026-04-24

### Updated
- Agents updated with improved model references and refined LLM prompting strategies
- Prompts revised for clarity and better GitHub Copilot alignment
- Tools and workflows enhanced with latest framework improvements
- New `skill-manifest` skill: Extension Manifest Generator for BC extensions
- Claude plugin updated: commands, rules, and skills aligned with framework v3.2.3

## [3.2.0] - 2026-03-06

### Fixed

- Corrected `user-invocable` frontmatter across all agents
- Internal subagents now declare `disable-model-invocation: true`
- Skill paths aligned to `skills/` convention in all config and documentation
- Counters and version references aligned across the framework

## [3.1.0] - 2026-03-05

### BC Agent Builder

Optional agent and skills for Business Central Agent development with the AI Development Toolkit and Agent SDK.

- **@AL Agent Builder** agent — Designer (no-code) and SDK (pro-code) paths, 7-phase workflow with HITL gates
- **skill-agent-instructions** — Responsibilities-Guidelines-Instructions authoring framework
- **skill-agent-task-patterns** — 8 integration patterns (Public API, Page Action, Business Event, Attachment, Multi-Turn, Lifecycle, Session Detection, Session Event Binding)
- **skill-agent-toolkit** — Agent SDK reference (core interfaces, setup, troubleshooting, quality checklist)
- Workflows: al-agent.create, al-agent.task, al-agent.instructions, al-agent.test
- Tools: scaffold_agent.py (project scaffolder), validate_agent_config.sh (SDK validator)

## [1.1.0] - 2026-03-01

### Added

- **Skills system** — 11 composable knowledge modules loaded on demand by agents
  - 7 required: api, copilot, debug, performance, events, permissions, testing
  - 4 recommended: migrate, pages, translate, estimation
- **Per-requirement contracts** — `{req_name}.spec.md`, `.architecture.md`, `.test-plan.md` in `.github/plans/`
- **Global memory** — cross-session `memory.md` for project-wide decisions and context
- **Skill template** — 7th immutable template for creating new skills

### Changed

- **Agent model**: 11 agents → 4 public + 3 internal subagents
  - Public: al-architect, al-conductor, al-developer, al-presales
  - Internal: AL Planning Subagent, AL Implementation Subagent, AL Code Review Subagent
- **Workflow model**: 18 prompts → 6 workflows (spec.create, build, pr-prepare, memory.create, context.create, initialize)
- Specialized agent capabilities (debug, events, API, etc.) absorbed into composable skills

### Removed

- Public agents: al-debugger, al-tester, al-api, al-copilot (capabilities preserved as skills)
- 12 single-purpose prompts (replaced by skill system)

## [1.0.0] - 2026-02-22

- Initial release — ALDC Core backbone
- 4 canonical contracts, 5 agents, 5 workflows, 9 instructions, 6 templates
- JSON schema, validator, CI action
- Governance model (founder-led, RFC process)
