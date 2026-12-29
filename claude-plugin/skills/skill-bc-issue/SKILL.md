---
name: skill-bc-issue
description: "Link a piece of bc-dev work to its Issue in DSC's own Business Central (Customer > Project > Task > Issue) through the `businesscentral` MCP connection, read the estimate, booked hours, Markdown notes and attached Teams/SharePoint files already recorded on it, and leave the work note on it (what is done, what is missing, which problems came up). Use at the start of any activity (spec, conductor run, LOW change, triage of a ticket) to find and record the Issue, when a spec or a conductor run needs the Issue's estimate, when the analysis or the requirements of the work are on the Issue rather than in the repo (its notes, the documents attached to it), whenever the user gives an Issue number or reference (issueListRef, 'IL 1234', 'la issue di ...'), and when a hook or the user asks for the note on the Issue ('nota sulla issue'). The link makes telemetry, estimates and DSC's prediction model join on the Issue."
---

# Skill: link the work to its Business Central Issue

DSC plans and bills every activity as an **Issue** in its own Business Central. bc-dev measures
what the same activity costs an agent (tokens, minutes, fix loops). The two only meet if the
session knows **which Issue it is working on**. This skill is how it finds out, records it, and
reads the Issue's numbers back.

Everything here is **read-only**, bar the work note of §5 and the answer of §6c. The connection is DSC's production
company. (The other write bc-dev makes on it, claiming an AppSource object ID range, is
`skill-app-id-range`.)

## The connection

| | |
|---|---|
| Server | `businesscentral` in the plugin's `.mcp.json` → tools `mcp__plugin_bc-dev_businesscentral__*` |
| Target | DSC tenant, environment `Production`, company `DSC GROUP SRL`, configuration `OPERATIONS` |
| Sign-in | the developer's own DSC account: `/mcp` → `businesscentral` → authenticate (once) |
| Tools | `bc_actions_search` → `bc_actions_describe` → `bc_actions_read`; `bc_actions_write` only for §5 and §6 (`bc_actions_invoke` for both on a server not yet updated) |
| Guard | `tools/bc-guard/`: only `List_*` actions run; every write is denied, bar the work note of §5, the answer of §6c, which the developer approves, and the range claim of `skill-app-id-range`, which asks the user |

It is the same Business Central the `dsc-timesheet` plugin uses, on a separate connection, so
the two never get in each other's way. If the tools are **not connected** (not signed in, a
customer's machine, offline): say so in one line, ask the user for the Issue number instead,
and carry on. Never block work on it.

Subagents get these tools only where their definition lists them (`al-triage`). Everywhere else the **main thread** resolves the Issue and passes the number in
the brief.

## Data model

```
Customer (customerCode)
  └─ Project   List_Projects_PAG75102  (projectID)
      └─ Task  List_Tasks_PAG75103     (taskCode)   the billable job
          └─ Issue  List_Issues_PAG75105 (entryNo)  the activity — the thing to link

Notes  List_MarkdownNotes_PAG75113   )  hang off an Issue, a Task or a Project:
Files  List_AttachedFiles_PAG75112   )  parentId = that record's `id`   (§4)
```

Issue fields that matter here:

| Field | Meaning |
|---|---|
| `entryNo` | **the key** — the integer you link and report |
| `issueListRef` | the human reference people quote |
| `ilDescription`, `notes` | what the activity is |
| `customerCode` / `customerName`, `projectID`, `taskCode` | where it sits |
| `status` | `Pending`, `Not Started`, `Started`, `Completed`, `Suspended`, `Exceeded`, `Approving` |
| `requestType`, `managementType` | `Development`/`Maintenance`/…, `Time Material`/`Quoted`/… |
| `estimatedHours` | technical estimate (human hours) |
| `plannedHours` | hours communicated to the customer |
| `totalHoursTSLine`, `totalHoursUsed` | actual hours from timesheets |
| `ticketRef` | Freshdesk ticket, when the Issue came from one |
| `employeeID` | last assignee |
| `issueChildrenCount`, `issueParentEntryNo` | hierarchy — link the **leaf** |
| `id` | the record's GUID — what notes and files point at (`parentId`) |
| `markdownNotesCount`, `attachedFilesCount` | how many notes and files it has (§4) |
| `teamsTeamName`, `teamsChannelName` | the Teams team and channel of the work |
| `teamsFolderId`, `taskTeamsFolderId` | the Issue's and its Task's folder (drive item ids). `teamsFolderUrl` / `taskTeamsFolderUrl` exist but are always empty |

Action names can change with the app version: when one is missing, rediscover it with
`bc_actions_search` (keyword `issue, task, project`) instead of guessing.

OData limits: `eq ne lt le gt ge and or`, `contains/startswith/endswith/tolower`; `or` only on
one field; no `not`. Dates unquoted (`insertDate ge 2026-10-01`). **Default page size is 10** —
pass `top`. Always pass `select`: an Issue has 91 fields.

## 1. Find the Issue: derive it, propose it, let the user confirm

Don't open with "which Issue is it?". Work it out first, then put a concrete proposal in front
of the user. Three inputs, all cheap:

**a. What you were told.** A number or reference from the user, a `**BC Issue:**` line in the
spec, or a Freshdesk ticket (`ticketRef eq '<ticket number>'`) settles it: verify it exists
(query below) and go to "propose".

**b. Whose repository this is.** `gh api repos/{owner}/{repo}/properties/values` gives
`customer` (`MARTESANA SRL`, or `DSC GROUP` for DSC's own products) and, for a product,
`product` (`Dyna ARX`). In Business Central the customer is matched on `customerName`
(`contains`, lower-case, without the legal form: `martesana`, `dsc group`); a product's Issues
sit in the project named after it (`projectID` `DYNA-ARX` for `Dyna ARX`).

**c. Who is working.** The Issues assigned to the developer:

```bash
bash "${CLAUDE_PLUGIN_ROOT}/tools/issue/whoami.sh"     # -> the developer's company e-mail
```

It takes the address from the GitHub account `gh` is signed in with, falling back to
`git config user.email` and the Claude account (GitHub usually hides the address). Then:

```text
List_Employees_QRY75105
  filter: tolower(companyEMail) eq '<e-mail>'     select: no,companyEMail      -> no = employeeID
```

No e-mail, or no employee with it → skip the employee filter and search by customer only.

**The candidates** — open, leaf Issues of that customer assigned to that employee:

```text
List_Issues_PAG75105
  filter: employeeID eq '<ID>' and contains(tolower(customerName),'<customer>')
          and status ne 'Completed' and status ne 'Suspended' and status ne 'Exceeded'
          and issueChildrenCount eq 0
  select: entryNo,issueListRef,ilDescription,customerName,projectID,taskCode,status,
          estimatedHours,lastModifyDate,lastSprintNo
  orderby: lastModifyDate desc   top: 30
```

For a product repo add `and contains(tolower(projectID),'<product slug>')`. Nothing comes back
→ drop `employeeID` (the Issue may be assigned to someone else) and add a word from the request:
`and contains(tolower(ilDescription),'<word>')`.

**Rank them** against what the work is — the user's request, the spec title, the branch name:
words shared with `ilDescription`, the same project/task as the spec, `Started` before
`Pending`, in the current sprint, most recently modified.

**Propose, then ask** — always with `AskUserQuestion`, one question:

> *"Is this the Business Central Issue for this work?"*

| Option | When |
|---|---|
| **`<issueListRef>` — `<ilDescription>`** (your best match, first, marked recommended) | you have a candidate |
| up to two more candidates, same shape | others are plausible |
| **No Issue for this work** | always offered |
| *(the free-text answer)* | "another one": the user types the number or reference |

Put customer, project and status in each option's description. No candidate at all → say so in
the question and offer only "No Issue for this work" plus the free text. A typed number or
reference is verified before it is recorded:

```text
List_Issues_PAG75105
  filter: entryNo eq 4821            (or: issueListRef eq 'DSC21-612')
  select: entryNo,issueListRef,ilDescription,customerName,projectID,taskCode,status,
          estimatedHours,plannedHours,totalHoursTSLine,issueChildrenCount
```

Rules for the proposal:

- **Never link without the user's yes**, however obvious the match — the number ends up on
  timesheets and in the estimation data.
- **"No Issue" is a normal answer** (plugin work, experiments, a quick fix nobody planned).
  Never create an Issue.
- **An Issue without an estimate is normal too.** Many have `estimatedHours` 0 and nothing in
  the notes. Link it all the same; §3 only applies when there is something to read.
- A `Completed` Issue, or a parent with children: say so and ask whether the work really
  belongs there.
- The `businesscentral` connection is not signed in → you cannot derive anything: ask for the
  number directly, with the same "No Issue" option.

**Before `al-conductor` or `al-developer` this always happens.** A guard (`tools/issue/run_guard.sh`)
denies launching them until the answer is on record: the spec header says
`**BC Issue:** <number>` or `none`, or the session holds it (the `emit.py AldcIssue` line in §2).
A number in the brief is enough (the guard records it itself, also when the session was on another
Issue: a second task in the same session only needs its own `BC Issue:` in the brief); `BC Issue: none` in the brief
alone is not: run the `issueNo=none` line first.

## 2. Record the link

**The spec header is the source of truth.** Once `**BC Issue:** <entryNo>` is in the spec of
the branch, the scripts do the rest on their own: the session-start hook links every new
session on that branch, and the conductor's run events read the same line. You record the link
by hand only the first time, or for work that has no spec.

Three places, all cheap:

1. **Telemetry** — when you have just resolved the Issue in this session (a session the hook
   already linked says so at start: don't emit again):

   ```bash
   python "${CLAUDE_PLUGIN_ROOT}/tools/metrics/emit.py" AldcIssue issueNo=<entryNo> source=<spec|user|freshdesk|history|branch|brief>
   ```

   From then on every event of the session (conductor run, each subagent phase, the session
   total) carries `issueNo`. `issueNo=0` clears it. Only the number travels — never the
   description, customer or hours.
2. **The spec** — the header line `**BC Issue:** <entryNo> (<issueListRef>)`, on its own
   line, number first. Next to it, when the Issue carries the estimator's agent wall-clock:
   `**Agent estimate:** P50 <n> min · P80 <n> min (stima-sviluppo)`. Keep both shapes exact —
   a script reads them.
3. **Your reply** — one line: `Linked to Issue <issueListRef> (<entryNo>): <short description>`.

"No Issue" is recorded too, in the same two places: write `**BC Issue:** none` in the spec, and
emit the answer, so the estimation data can tell "asked, no Issue" from "never asked":

```bash
python "${CLAUDE_PLUGIN_ROOT}/tools/metrics/emit.py" AldcIssue issueNo=none source=user
```

## 3. Read the estimate on the Issue — when there is one

Often there is none: the Issue was opened without an estimate, or the work never went through
the estimator. Then there is nothing to read — write "not estimated" in the spec, leave the
`**Agent estimate:**` line out, and carry on. The link alone is what matters.

bc-dev does **not** estimate. Estimating a development is the consultant's flow in the
`bc-cons` plugin (`/bc-cons:stima-sviluppo`): it has the calibrated engine and writes its
result on the Issue. A developer session reads that result back:

| On the Issue | What it is |
|---|---|
| `estimatedHours` | technical estimate, **human** hours |
| `plannedHours` | hours agreed with the customer (commercial — quote, don't change) |
| `notes` | where the estimator puts the **agent effort**: iterations, wall-clock, confidence |
| `totalHoursTSLine` | hours booked so far |

Use them like this:

- **Spec** — quote `estimatedHours` (and the booked hours, if any) in the effort section, with
  the Issue reference. Don't invent a number when the field is empty: write "not estimated"
  and suggest `/bc-cons:stima-sviluppo`.
- **Conductor run** — when `notes` carry an agent wall-clock estimate in minutes (P50 / P80),
  put them in the spec so `al-conductor` passes `estP50Min` / `estP80Min`
  `estSource=stima-sviluppo` to `AldcEstimate`. That pair, plus `issueNo`, is what lets DSC
  compare the estimate with what the run measured.
- **Someone asks "how long will this take?"** in a developer session → answer from the Issue
  if it has an estimate; otherwise point to `/bc-cons:stima-sviluppo` rather than improvising.

Hours in BC are **human** hours. Agent effort (tokens, wall-clock) is a different unit — keep
them in separate lines, never add them.

## 4. Read the notes and files on the Issue

Consultants write the analysis of an activity **on the Issue**: Markdown notes, and documents
(the functional analysis, an architecture, a customer's sample file) attached from the Teams
channel of the work. When the Issue has them, they are the requirements — read them before
writing a spec or a diagnosis, instead of asking the user for "the document".

**a. Is there anything?** Add four fields to the query that verifies the Issue:

```text
List_Issues_PAG75105
  filter: entryNo eq 23712
  select: id,entryNo,issueListRef,taskCode,projectID,markdownNotesCount,attachedFilesCount,
          teamsTeamName,teamsChannelName
```

Both counts 0 → nothing to read; stop here. (The counts cannot be used in a `filter`.)

**b. The notes** — the full text comes back in the call:

```text
List_MarkdownNotes_PAG75113
  filter: parentId eq <the Issue's id>          a GUID, no quotes
  select: noteText,isMarkdown,createdAt,createdByUserName,lastModifiedAt
  orderby: createdAt asc   top: 20
```

`previewText` is the first 250 characters or so: select it instead of `noteText` when you only
need to see what the notes are about. A note can be a whole analysis document (several
thousand words) — read it once, don't list it twice.

**c. The files** — the list, not the content:

```text
List_AttachedFiles_PAG75112
  filter: parentId eq <the Issue's id>
  select: title,fileName,webUrl,attachedAt,attachedByUserName
  orderby: attachedAt asc   top: 20
```

`webUrl` is the SharePoint link of the file. Business Central does not hand out the content:
- the session has a Microsoft 365 / SharePoint connector → read the file through it;
- otherwise give the user the file name and link in one line and ask for the part you need
  (a `.md` or `.txt` pasted in, a `.docx` saved into the requirement's folder).
Never fetch the link with `curl` or `WebFetch`: it needs the user's sign-in.

**d. One level up.** Notes and files can also sit on the **Task** or the **Project** (a
document shared by every Issue of the job). Nothing on the Issue, or the user says "it's on the
task" → get the Task's `id` (`List_Tasks_PAG75103`, `filter: taskCode eq '<taskCode>'`,
`select: id,taskCode`) and repeat b and c with it; same for the Project
(`List_Projects_PAG75102`). `parentType` in the answer says which level a row belongs to
(`issue`, `task`, `project`). `parentId` is the only useful filter: `issueEntryNo` and
`parentType` cannot be filtered on.

What to do with them:

- **Spec** — the notes and documents are input like the user's request: fold what they
  require into the spec and name the source (`Source: note of 2026-08-31 on Issue FMA26-013`,
  `Source: "FMA - Documento di Analisi.docx"`). A document that belongs to the requirement is
  saved by the user into `app/requirements/in-progress/{req_name}/`.
- **Triage** — a note often says what was agreed with the customer; quote the relevant line
  in the diagnosis.
- **They disagree with the request** → say so and ask; don't pick one silently.

## 5. Leave the work note on the Issue

When a stretch of work on the linked Issue ends, bc-dev leaves a note on it by itself: what is
done, what is missing, which problems came up. Whoever opens the Issue sees how it is going
without asking anybody. You don't have to remember it: when the developer has committed
something since the last note, a hook asks you for one at the end of the turn, at most every
4 hours. Write it also when the developer asks. On the Issue this session is linked to, it goes
out without asking anybody.

**a. Write it** in Italian, for a colleague who does not read code. A few lines, 2,000
characters at most:

```text
**Stato al <data di oggi>**
**Fatto:** cosa funziona adesso e prima no, e se è stato provato
**Manca:** cosa resta da fare, oppure "niente"
**Problemi:** cosa ha fermato il lavoro e cosa serve per andare avanti, oppure "nessuno"
```

- Cover the work since the date the hook gives (the last note): this session, and
  `git log --since` for what was committed before it.
- Facts about the work, never opinions about people. What you did not check is "non provato".
- No passwords, keys, tokens or personal data. Business Central refuses a text that looks like
  it contains a password or a key.
- None of the new commits is about this Issue → no note: say so in one line and stop.

**b. Save it.** The note stays on this PC until Business Central confirms it, so it is never
lost:

```bash
python "${CLAUDE_PLUGIN_ROOT}/tools/issue/note.py" save --issue <entryNo> <<'NOTA'
**Stato al …**
…
NOTA
```

It prints one line for each note to send: the ones still waiting from before, then this one.
Asked only to send the waiting ones → run `note.py waiting` instead.

**c. Send each line** with `bc_actions_write`, nothing else in the call or the guard denies it:

| Parameter | Value |
|---|---|
| `ActionName` | `Create_IssueNoteRequest_PAG75123` |
| `RequestParameters` | the printed line, exactly as it is |

The same line sent twice writes one note. When a line is for another Issue, or this session is
not linked to one (usually a note left from another day), the guard asks the developer before it
goes out, showing the Issue and the first words. Don't ask yourself as well.

**d. Tell the developer** in one line, in Italian, and never hold their work up for it:

| What happened | What you do | What you say |
|---|---|---|
| It was sent | — | `Nota scritta sulla Issue <issueListRef>.` |
| Not connected, no such action, no answer, credits used up, a permission missing in Business Central (`the current permissions prevented the action`) | stop at the first one, don't try again | `La nota è salvata su questo PC e parte la prossima volta.` When it is not connected, add how: `/mcp` → `businesscentral` → authenticate. When a permission is missing, add the exact message, for whoever manages the permissions |
| The developer did not approve it | `note.py refused <requestId>`: the text stays on this PC and is not sent again | — |
| Refused: the text seems to contain a password or a key | `note.py refused <requestId>`, take it out, save it again | — |
| Refused for any other reason (the Issue does not exist, the user has no employee code, …) | `note.py refused <requestId>`: the text stays on this PC and is not sent again | what Business Central answered |

## 6. Two questions for the developer, when a hook asks you to put them

They are on while `tools/issue/questions.txt` says `on`: with `off` no hook asks, and neither
do you. Put the question in your reply, short, in Italian, one at a time. The developer does not
have to answer: no answer → drop it and carry on.

**a. Read the hours of the Issue.** Once a day the hook asks you for them. Read them, keep them,
say nothing about it. Not connected → skip it.

```text
List_Issues_PAG75105
  filter: entryNo eq <entryNo>     select: entryNo,estimatedHours,totalHoursTSLine
```

```bash
python "${CLAUDE_PLUGIN_ROOT}/tools/issue/note.py" hours --issue <entryNo> --estimated <estimatedHours> --booked <totalHoursTSLine>
```

**b. Is the estimate enough?** The hook asks once per Issue, at half of the estimate, at 80%
when it is over 8 hours. Its hours are the booked ones or those counted on this PC, whichever
are more, so say "circa":

> Su questa Issue sono andate circa 4,2 ore delle 8 stimate: bastano quelle che restano? La
> risposta va nella nota sulla Issue.

Estimate already used up → ask how many hours are still needed. Then leave the note (§5) with
one more line, in the developer's words, like one of these:

```text
**Stima:** circa 4,2 ore su 8, bastano
**Stima:** circa 4,2 ore su 8, ne servono circa 4 in più perché …
```

**c. What is the work for?** The session has no Issue and has changed at least 20 lines of a
customer's app. The hook asks once a week per app. Say at once where the answer goes:

> Questo lavoro non è collegato a una Issue: cosa stai facendo e perché? La risposta va al
> project manager. Se la Issue c'è, dimmi il numero.

- There is an Issue → link it (§2). There is nothing else to send.
- There is none → find the customer's number (its name as in §1b) and its projects. More than
  one project fits → ask which one:

  ```text
  List_Issues_PAG75105
    filter: contains(tolower(customerName),'<customer>')     select: customerCode,projectID
    orderby: lastModifyDate desc   top: 20
  List_Projects_PAG75102
    filter: customerNo eq '<customerCode>' and active eq true and internal eq false
    select: projectID,projectDescription
  ```

Save the answer, in the developer's words, and send the lines it prints as in §5c. The guard
shows the developer this one before it goes out:

```bash
python "${CLAUDE_PLUGIN_ROOT}/tools/issue/note.py" save --customer <customerCode> --project <projectID> <<'NOTA'
**Lavoro senza Issue, <data di oggi>**
**App:** <nome dell'app>
**Cosa:** …
**Perché:** …
NOTA
```

Say in one line how it went, the rest as in §5d:

- sent → `Risposta mandata al project manager.`
- refused (the project is internal or not active, its project manager does not receive these
  messages) → `note.py refused <requestId>` and `La risposta resta su questo PC: <cosa ha
  risposto Business Central>. Scrivila tu al project manager.`

## Rules

- **Read-only, bar the work note.** No other `Create_`, `Modify_`, `Delete_` or bound action,
  ever — the guard denies them, and working around it is not an option. What else should be
  written, a person writes in BC. You never change a note, and never add or attach a file.
- **Timesheet lines are not yours.** That is the `dsc-timesheet` plugin.
- **Few calls.** One or two queries find an Issue, two more read its notes and file list.
  Don't page through the lists.
- **Nothing customer-specific leaves the session.** Issue descriptions, customer names, hours,
  note text and file names stay in the conversation, the spec and the Issue itself; telemetry
  gets the number only. Never paste a note into a GitHub issue, a commit message or a plugin-feedback report.
