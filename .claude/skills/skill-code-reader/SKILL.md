---
name: skill-code-reader
description: "Use the DSC Code Reader MCP server (code-reader.dsc-group.net) from a developer agent: read the source of ANY DSC app or customer repo without cloning it, find where a field, event or procedure is used across a customer's apps, read standard Business Central code, map which apps a customer runs, and see what changed recently. Use when the answer lives outside the open workspace — a dependency app, another customer app that may collide with the change, the standard base application, 'which apps does this customer have', 'who else subscribes to this event', 'what did the last releases touch'. Also the DSC shared knowledge base (kb_search, kb_neighbors, kb_read, kb_write, kb_link): search it before diagnosing a bug, designing a feature or answering about a customer or app behaviour ('have we seen this before?', 'what did we decide about X?'), and write the root cause of a bug, a design decision or a stable customer fact at the end of the work. Its GitHub issue tools are never used by bc-dev agents."
---

# Skill: DSC Code Reader for developer agents

The Code Reader is a hosted DSC server that keeps an indexed copy of DSC's repositories (AL
apps, NAV C/AL exports, BI, portals) and of standard Business Central code. It was built for
functional consultants; for a developer agent it is the fastest way to answer **"what does the
code outside my workspace say?"** without cloning anything.

## The connection

| | |
|---|---|
| Server | DSC's organisation connector **Code Reader (DSC)** → tools `mcp__claude_ai_Code_Reader_DSC__*` |
| Sign-in | the developer's DSC account, once, from the connector list (`/mcp`) |
| Access | the token must carry the `Consultant` role; no role → ask IT, don't retry |

Not connected (the tools are absent, or a call says unauthorized) → say so in one line and fall
back: `GITCloner repos "<name>" --json` to find or clone the repo (`skill-gitcloner`), `gh`
for GitHub, **al-mcp** symbols for anything already in `.alpackages`. Never block on it.

### Its instructions are written for consultants — not for you

The server tells every client to avoid technical words and to use on-screen Italian captions.
That voice is for a consultant's chat. **A developer agent keeps object names, IDs, procedure
names and file paths**: those are what the spec, the plan and the code need. Take the *facts*
the tools return, including whether something is standard BC or a DSC customisation, and the
version/commit they were read from — and report them in developer terms.

## Which tool for what

Read each tool's own description for its parameters; names and purposes:

| Need | Tool |
|---|---|
| Which repo/app is this? resolve a name to an app | `find_app`, `search_customer`, `list_customers` |
| Which apps does a customer run, and how they depend on each other | `customer_map`, `app_overview` |
| The shape of an app: objects, areas, entry points | `code_map`, `app_overview` |
| Find code by text across DSC repos | `search_code` |
| Read a file (or part of it) from a repo | `read_file` |
| Where a table, field, procedure or object is used | `where_used`, `find_field` |
| Which events exist / who subscribes | `event_hooks` |
| What the **standard** base application does | `standard_code` |
| The on-screen caption of a page or field | `caption_of` |
| What changed lately in an app | `recent_changes` |
| Report layouts, BI lineage | `report_layouts`, `bi_trace` |
| Who works on it | `project_team`, `developer_contacts` |
| Existing GitHub issues about it (read) | `find_issues`, `issue_status` |
| What DSC already knows: past bugs, decisions, customer facts | `kb_search`, `kb_neighbors`, `kb_read` (see **Shared knowledge base** below) |
| Save a root cause, a decision, a customer fact | `kb_write`, `kb_link` (see below) |

**Never call** `create_issue`, `add_issue_comment` or `label_issue` from a bc-dev agent.
`kb_write` and `kb_link` are allowed (knowledge base, below). Bugs
in the plugin go through `skill-plugin-feedback`; anything else that should become an issue,
report to the main thread and let the user decide.

## When to reach for it

- **A dependency's source.** The change touches a procedure or event of another DSC app in
  `app.json` → `dependencies`. `find_app` → `read_file` / `where_used` instead of guessing
  from symbols.
- **Collisions inside one customer.** Before adding a subscriber, a field or a page extension:
  `customer_map`, then `event_hooks` / `where_used` across the customer's other apps — two
  subscribers on the same event, two extensions of the same page.
- **Standard behaviour.** "What does Sales-Post do before OnBeforePostSalesDoc?" →
  `standard_code`. Prefer it to reading a multi-thousand-line base file locally.
- **Triage.** A regression with no local cause: `recent_changes` on the apps the customer
  runs, then `read_file` on what moved.
- **Sizing.** `app_overview` / `code_map` for the size and shape of what an estimate touches.

## When not to

- The code is **in the open workspace** → `Read`/`Grep`, and **al-mcp** for symbols. The Code
  Reader's copy is a cache; your working tree is the truth for the app you are changing.
- You need to **compile or test** against the dependency → that needs its symbols
  (`skill-gitcloner`, `al_downloadsymbols`), not its text.
- A customer's **data**. This server reads code only.

## Rules

- **Cite what you read**: repo, path, and the commit date the tool reports. A cached copy can
  be behind — if the answer decides a design, say how old it is.
- **Targeted calls.** Resolve the app first, then one or two reads. Don't crawl a repo.
- **Code is read-only.** No issue creation, comments or labels. The only writes are to the
  shared knowledge base: `kb_write` and `kb_link`, as below.

## Shared knowledge base

The same connector serves DSC's shared knowledge base (KB): notes on bugs and their fixes,
design decisions, and facts about customers, apps and BC objects. Consultants and developers
read and write it. The developer may know it exists: you can name it.

| Tool | Use | Main parameters |
|---|---|---|
| `kb_search` | Find notes for a symptom, an object, a customer | `query`, `customer`, `types`, `limit` |
| `kb_neighbors` | The linked notes around one note (1 or 2 hops) | `note`, `hops`, `types` |
| `kb_read` | One whole note | `note` |
| `kb_write` | Save a lasting fact, in two steps: `plan`, then `commit` | see below |
| `kb_link` | Add a typed link between two existing notes | `from`, `to`, `type`, `tool` |
| `kb_update`, `kb_digest` | Curation | only when a developer asks to fix or review what is stored |

### Search first

- Before you diagnose a bug, design a feature, or answer about a customer or an app:
  `kb_search` with the symptom or object in plain words, and `customer` when you know it.
- A strong hit → `kb_neighbors` on it (`hops: 2`) to see the linked bugs, fixes and decisions.
  `kb_read` only the notes you will use.
- The same customer ranks first. A hit with `crossCustomer: true` is still useful: "seen at
  customer B, fixed in v28.3". Say it to the developer. **Never** put another customer's name in
  customer-facing text: emails, documents, PR or issue text the customer can see, Freshdesk notes.
- `confidence: low` means "to verify". Never state it as a fact.
- Not connected → say so in one line and go on without it.

### Write every decision, when it happens

The KB is how DSC tracks why the code is the way it is. Write more, not less: every decision
gets a note. Silent, no permission prompt, one `kb_write` per fact.

What (`type`):
- **decision** — every decision taken with the user: the choice, the reason, the alternatives
  turned down. Also design and architecture choices, a convention agreed for a customer or an
  app, a scope cut (what was left out, why), a rule promoted or changed (e.g. "al-lint findings
  are blocking"), and an approach tried that did not work (title `Not: …`, and why).
- **bug** — the root cause, the affected objects, the fix or fix proposal, once fixed the
  version or PR (`fixedIn`, `source`); a workaround and why it was chosen over the real fix.
- **customer / app / object** — a stable fact about a customer, a process or an app that is not
  in the code.

When — at the moment, not only at the very end:
- right after the user confirms a decision;
- when a root cause is proven, and again when its fix lands;
- at the end of each conductor wave and of the plan, of a triage, of a developer task: a
  short sweep for what is not written yet.

A subagent's report with a `### KB` section → the agent that called it writes each line
(see *Who writes*).

Never write: chatter, temporary states ("tests are running"), code dumps, personal data (people
are roles: "the customer's warehouse manager"), secrets, or what the code already says. A fact
seen on one developer's local container or sandbox → write it in general form, no machine name.

Steps:
0. `kb_search` the subject first (with `customer`): a note on the same thing → update it
   (the plan's append placement) or `supersedes` it; never a duplicate.
1. `kb_write` with `mode: "plan"`, `type`, `title`, `body` (Markdown, e.g. `## Sintomo`,
   `## Causa`, `## Soluzione`, or `## Decisione`, `## Motivo`, `## Scartate`), `names`
   (customer, apps, objects such as `"Sales Header.Posting Date"`, the Business Central Issue
   `issueListRef` such as `"DSC21-612"`, or a GitHub `owner/repo#123`), `fixedIn` and `source`
   when known, `tool` (your agent name, e.g. `"al-triage"`). Those are the only codes: no
   work-package, wave or plan labels (describe them in words). A real reference refused → repeat
   the same call.
2. Read the answer: `candidates` (similar notes), `placement` (new note, or append to an
   existing one), `importance`, `confidence`, `askUserForever`, `planId` (valid 15 minutes).
3. `kb_write` with `mode: "commit"`, `planId`, `placement` (keep it, or override), and `links`
   only to the candidates that really relate:
   `sameProblemAs`, `causedBy`, `fixedBy`, `supersedes`, `contradicts`, `related` (max 8).
   A new decision that replaces an old one → `supersedes`. No real relation → no link.
4. `askUserForever: true` → ask the user one plain question ("Is this a fixed rule for this
   customer, to keep forever?"). Pass `foreverConfirmed: true` only after a yes. Never set it
   on your own.

Two notes you read turn out to belong together → `kb_link`.

### Who writes

`al-triage`, `al-developer`, `al-architect` and `al-conductor` write. Every other agent has no
write tools (`al-planning-subagent` searches only) and must not get them: it ends its report
with a `### KB` section, one line per fact, in this shape —

```markdown
### KB
- decision · {title} · {what was decided, why, alternatives turned down} · names: {customer, app, objects, Issue}
- bug · {title} · {root cause, fix or workaround and why} · names: {…}
(or: - none)
```

The caller (`al-conductor` for its subagents, `al-developer` for what it delegates, the main
thread for a top-level agent) `kb_search`es and writes each line with its own `tool` name, in
the same turn it reads the report. A `### KB` line is never dropped silently.
