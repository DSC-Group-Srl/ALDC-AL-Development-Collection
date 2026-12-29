#!/usr/bin/env python3
"""The work note bc-dev leaves on a Business Central Issue: what is done, what is missing, which
problems came up. How Claude writes one is in bc-dev:skill-bc-issue §5. Two questions for the
developer, which questions.txt switches on and off, use the same files (below).

Claude runs:

    note.py save --issue <entryNo>   keep the text read from stdin, print the requests to send
    note.py save --customer <no> --project <id>   the same, for work without an Issue
    note.py hours --issue <entryNo> --estimated <h> --booked <h>   keep the hours of the Issue
    note.py waiting                  print the requests still to send
    note.py refused <requestId>      Business Central will not take it: keep the text, stop sending

The scripts run, with the hook's JSON on stdin:

    note.py remind     Stop hook (note_hook.sh): ask Claude for a note when one is due. With
                       --questions, also the two questions below
    note.py confirm    PostToolUse hook (note_hook.sh): delete a note Business Central confirmed
    note.py check      bc-guard: exit 1 for anything but a request that `save` has kept. Prints
                       what the developer has to approve when the note is not for the Issue
                       the session is linked to, or its text is not the saved one. It protects from the wrong Issue, it is not a
                       security boundary

A note is due when the session is linked to an Issue and this developer has committed something
since the last note. Claude is asked for it at most every 4 hours. Nothing is asked while an
agent works in the background; a command or a monitor in the background does not count, because
one that checks something every 10 minutes would keep the session silent for the whole day.

Every step is an AldcHook event with hook=issue-note: decision=ask when Claude is asked
(note-due, notes-waiting, hours-read, estimate-reached, work-reason), allow when it is done
(note-saved, reason-saved, hours-saved, sent), deny when Business Central refuses (refused).
Never a text, a customer or a project of the note.

A note is a file on this PC until Business Central confirms it. No connection, no credits, a
permission missing in Business Central, the action not published yet: it waits, and is offered
again once a day. Its requestId never changes, so sending it twice writes one note.

Two questions for the developer (skill-bc-issue §6), asked only when questions.txt says on:

- is the estimate enough? Once per Issue, at half of the estimate, at 80% when it is over 8
  hours. The hours are those booked in Business Central, which Claude reads once a day, or those
  counted on this PC when they are more, plus the activity of the session since then;
- what is the work for? In a session without an Issue that has changed at least 20 lines of a
  customer's app, once a week per app. The answer goes to the project manager.

Files, in ~/.claude/aldc-plugin-data/issue-notes (ALDC_ISSUE_NOTES_DIR in the tests), deleted
when nothing has touched them for 30 days:

    note-<requestId>.json      a request still to send
    refused-<requestId>.json   a text that stays on this PC
    issue-<entryNo>.json       since: later commits are in no note yet; asked: the last time
                               Claude was asked for a note. For the first question: estimated
                               and spent hours; counted: later activity is not in spent yet;
                               hours_asked, enough_asked: when Claude was asked
    app-<repository>.json      next: when the second question may be asked again
    sending.json               tried: the last time the waiting notes were offered

Self-test: bash tools/issue/test_note.sh
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))

ACTION = "Create_IssueNoteRequest_PAG75123"
CLIENT_NAME = "bc-dev"
MAX_TEXT = 2000
MAX_AT_ONCE = 5
NOTE_EVERY_S = 4 * 3600
RETRY_EVERY_S = 20 * 3600
KEEP_S = 30 * 86400
COMMAND_TASKS = {"shell", "monitor"}
SHOWN = 200
ENOUGH_AT = 0.5
ENOUGH_AT_LONG = 0.8
LONG_H = 8
MIN_LINES = 20
WHY_EVERY_S = 7 * 86400
OWN_PRODUCTS = "DSC GROUP"

RE_CONFIRMED = re.compile(r"createdEntryNo\W+[1-9]|alreadyDone\W+true")

NOTE_DUE = (
    "Nota sulla Issue {issue}: ci sono commit nuovi dal {since}. Scrivila adesso, senza chiedere "
    "conferma: cosa è fatto, cosa manca, problemi trovati. Come si fa: bc-dev:skill-bc-issue §5."
)
NOTES_WAITING = (
    "Note sulle Issue ancora da inviare da questo PC: {count}. Inviale adesso: per quelle di "
    "un'altra Issue compare una richiesta di conferma. Come si fa: bc-dev:skill-bc-issue §5."
)
OTHER_ISSUE = (
    "bc-guard: questa nota va sulla Issue {issue}, ma questa sessione {linked}. Approva solo se "
    "la Issue è quella giusta. La nota comincia così: {start}"
)
OTHER_TEXT = (
    "bc-guard: il testo di questa nota per la Issue {issue} non è quello salvato su questo PC. "
    "Approva solo se va bene così. La nota comincia così: {start}"
)
NO_ISSUE = (
    "bc-guard: questa risposta va al project manager del progetto {project} (cliente {customer}). "
    "Approva per mandarla. Comincia così: {start}"
)
READ_HOURS = (
    "Issue {issue}: leggi la stima e le ore già registrate e salvale, senza chiedere conferma. "
    "Come si fa: bc-dev:skill-bc-issue §6."
)
ENOUGH = (
    "Issue {issue}: circa {spent} ore usate su {estimated} stimate. Chiedi allo sviluppatore se "
    "bastano e metti la risposta nella nota. Come si fa: bc-dev:skill-bc-issue §6."
)
WHY = (
    "Il lavoro su {app} non è collegato a una Issue. Chiedi allo sviluppatore cosa sta facendo e "
    "perché, dicendo subito che la risposta va al project manager. Come si fa: "
    "bc-dev:skill-bc-issue §6."
)


def tell(decision: str, rule: str) -> None:
    """Record one step of the notes in telemetry; see the top of this file."""
    import hook_event

    hook_event.emit_hook("issue-note", decision, rule)


def folder() -> str:
    """Where the notes and the clocks are kept."""
    place = os.environ.get("ALDC_ISSUE_NOTES_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude", "aldc-plugin-data", "issue-notes")
    os.makedirs(place, exist_ok=True)
    return place


def file_path(name: str) -> str:
    """The full path of one file of the folder."""
    return os.path.join(folder(), f"{name}.json")


def read(name: str) -> dict:
    """The content of one file of the folder, empty when it is missing or broken."""
    try:
        with open(file_path(name), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write(name: str, data: dict) -> None:
    """Write one file of the folder."""
    with open(file_path(name), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)


def forget_old_files() -> None:
    """Delete what nothing has touched for 30 days."""
    for entry in os.scandir(folder()):
        if time.time() - entry.stat().st_mtime > KEEP_S:
            os.remove(entry.path)


def waiting() -> list[dict]:
    """The requests Business Central has not confirmed yet, oldest first."""
    notes = [e for e in os.scandir(folder()) if e.name.startswith("note-")]
    notes.sort(key=lambda e: e.stat().st_mtime)
    return [r for r in (read(e.name[:-len(".json")]) for e in notes) if r]


def waiting_note(request_id: object) -> dict:
    """The note still to send that has this requestId, empty when there is none."""
    return next((note for note in waiting() if note.get("requestId") == request_id), {})


def print_waiting() -> None:
    """Print the requests to send, one JSON object per line."""
    write("sending", {"tried": time.time()})
    for request in waiting()[:MAX_AT_ONCE]:
        print(json.dumps(request, ensure_ascii=False))


def save(issue: int, customer: str, project: str, text: str) -> int:
    """Keep a new note and print what has to be sent."""
    text = text.strip()
    size = text_size(text)
    if issue < 1 and not (customer and project):
        print("Nota non salvata: serve il numero di una Issue, oppure il cliente e il progetto.")
        return 1
    if not 0 < size <= MAX_TEXT:
        print(f"Nota non salvata: ha {size} caratteri, devono essere da 1 a {MAX_TEXT}.")
        return 1
    place = {"issueEntryNo": issue} if issue > 0 else \
        {"issueEntryNo": 0, "customerNo": customer, "projectID": project}
    request = {**place, "messageText": text, "clientName": CLIENT_NAME,
               "requestId": str(uuid.uuid4())}
    write(f"note-{request['requestId']}", request)
    if issue > 0:
        now = time.time()
        write(f"issue-{issue}", {**read(f"issue-{issue}"), "since": now, "asked": now})
    print_waiting()
    tell("allow", "note-saved" if issue > 0 else "reason-saved")
    return 0


def hours(issue: int, estimated: float, booked: float) -> None:
    """Keep the estimate and the booked hours Claude has read on the Issue."""
    state = {"since": time.time(), "asked": 0, **read(f"issue-{issue}")}
    write(f"issue-{issue}", {**state, "estimated": estimated,
                             "spent": max(booked, state.get("spent", 0))})
    tell("allow", "hours-saved")


def refused(request_id: str) -> int:
    """Keep the text on this PC and stop sending it."""
    if not waiting_note(request_id):
        print(f"Nessuna nota in attesa con requestId {request_id}.")
        return 1
    os.replace(file_path(f"note-{request_id}"), file_path(f"refused-{request_id}"))
    tell("deny", "refused")
    return 0


def has_new_commits(repo: str, since: float) -> bool:
    """Whether this developer has committed on the current branch after that moment."""
    import ledger

    email = ledger._git(repo, "config", "user.email", timeout=4).strip()
    return bool(email and ledger._git(
        repo, "log", "-1", "--no-merges", "--fixed-strings", "--regexp-ignore-case",
        f"--author=<{email}>", f"--since=@{int(since) + 1}", "--format=%h", timeout=4).strip())


def note_due(event: dict, issue: str, state: dict, now: float) -> str:
    """Ask for a note when there are new commits, at most every 4 hours."""
    if now - state["asked"] < NOTE_EVERY_S or not has_new_commits(event.get("cwd") or ".", state["since"]):
        return ""
    state["asked"] = now
    tell("ask", "note-due")
    since = time.strftime("%d/%m/%Y %H:%M", time.localtime(state["since"]))
    return NOTE_DUE.format(issue=issue, since=since)


def active_hours(event: dict, after: float) -> float:
    """Hours of activity in this session after that moment, measured as the work ledger does."""
    import ledger

    main = str(event.get("transcript_path") or "")
    agents = glob.glob(os.path.join(glob.escape(os.path.splitext(main)[0]), "subagents", "agent-*.jsonl"))
    stamps = [at for path in (main, *agents) for at in ledger.transcript_events(path, "", False)[1]]
    return ledger._active([after, *(at for at in stamps if at > after)]) / 3600


def hours_to_read(issue: str, state: dict, now: float) -> str:
    """Ask Claude to read the hours of the Issue, once a day until they are of no more use."""
    if state.get("enough_asked") or state.get("estimated") == 0 \
            or now - state.get("hours_asked", 0) < RETRY_EVERY_S:
        return ""
    state["hours_asked"] = now
    tell("ask", "hours-read")
    return READ_HOURS.format(issue=issue)


def estimate_reached(event: dict, issue: str, state: dict, now: float) -> str:
    """Ask whether the estimate is enough, once, when enough of it has been used."""
    estimated = state.get("estimated")
    if not estimated or state.get("enough_asked"):
        return ""
    state["spent"] += active_hours(event, state.get("counted", state["since"]))
    state["counted"] = now
    if state["spent"] < estimated * (ENOUGH_AT_LONG if estimated > LONG_H else ENOUGH_AT):
        return ""
    state["enough_asked"] = now
    tell("ask", "estimate-reached")
    spent, estimated = (f"{h:.1f}".replace(".", ",").replace(",0", "") for h in (state["spent"], estimated))
    return ENOUGH.format(issue=issue, spent=spent, estimated=estimated)


def about_issue(event: dict, session: str, issue: str, questions: bool, now: float) -> str:
    """What to ask in a session linked to an Issue."""
    import ident

    linked = os.path.getmtime(os.path.join(ident._live_dir(), f"{session}.issue"))
    state = read(f"issue-{issue}") or {"since": linked, "asked": 0}
    to_read = enough = ""
    if questions:
        to_read = hours_to_read(issue, state, now)
        enough = "" if to_read else estimate_reached(event, issue, state, now)
    text = enough or "\n".join(filter(None, [to_read, note_due(event, issue, state, now)]))
    write(f"issue-{issue}", state)
    return text


def trusted_program(name: str) -> str:
    """The full path of a program found on PATH, empty when it is missing or found only in the
    current folder: a repository could hold a file with that name."""
    path = shutil.which(name) or ""
    beside = os.path.realpath(os.path.dirname(path)) == os.path.realpath(os.getcwd())
    return path if os.path.isabs(path) and not beside else ""


def customer_of(repo: str) -> str:
    """The customer a repository belongs to, from its GitHub property; empty when unknown."""
    import ledger

    url = ledger._git(repo, "config", "--get", "remote.origin.url", timeout=4).strip()
    slug = re.search(r"github\.com[:/]+(.+?)(?:\.git)?/?$", url)
    gh = trusted_program("gh")
    if not slug or not gh:
        return ""
    try:
        answer = subprocess.run([gh, "api", f"repos/{slug[1]}/properties/values"], timeout=8, cwd=HERE,
                                stdin=subprocess.DEVNULL, capture_output=True).stdout
        values = {one["property_name"]: one["value"] for one in json.loads(answer)}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        return ""
    return str(values.get("customer") or "").strip().upper()


def about_app(event: dict, now: float) -> str:
    """What to ask in a session without an Issue that has changed a customer's app."""
    import ledger
    import usage

    written = ledger.analyze(str(event.get("transcript_path") or ""))["lines"]
    lines = {repo: sum(at > now - WHY_EVERY_S for file in files.values() for at, _ in file.values())
             for repo, files in written.items() if repo}
    repo = max(lines, key=lines.get, default="")
    app = f"app-{os.path.basename(repo)}"
    if lines.get(repo, 0) < MIN_LINES or now < read(app).get("next", 0):
        return ""
    customer = customer_of(repo)
    write(app, {"next": now + (WHY_EVERY_S if customer else RETRY_EVERY_S)})
    if customer in ("", OWN_PRODUCTS):
        return ""
    tell("ask", "work-reason")
    return WHY.format(app=usage.project_name(repo))


def agent_running(event: dict) -> bool:
    """Whether the session waits for background work other than a command or a monitor."""
    return any(not isinstance(task, dict) or task.get("type") not in COMMAND_TASKS
               for task in event.get("background_tasks") or [])


def remind(event: dict, questions: bool) -> str:
    """What to ask Claude before it stops, empty when there is nothing to ask."""
    import ident

    if event.get("stop_hook_active") or agent_running(event) \
            or event.get("permission_mode") == "plan":
        return ""
    forget_old_files()
    now = time.time()
    session = str(event.get("session_id") or "")
    issue = ident.issue_no(session)
    text = ""
    if issue:
        text = about_issue(event, session, issue, questions, now)
    elif questions:
        text = about_app(event, now)
    if text:
        return text
    count = len(waiting())
    if count and now - read("sending").get("tried", 0) >= RETRY_EVERY_S:
        write("sending", {"tried": now})
        tell("ask", "notes-waiting")
        return NOTES_WAITING.format(count=count)
    return ""


def no_repeated_key(pairs: list[tuple]) -> dict:
    """Refuse a JSON object that names a key twice: two readers could see two different calls."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("repeated key")
    return dict(pairs)


def parse(text: str) -> dict:
    """A JSON object, or ValueError."""
    data = json.loads(text, object_pairs_hook=no_repeated_key)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def text_size(text: str) -> int:
    """How many characters Business Central counts in a text."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def same_text(one: str, other: str) -> bool:
    """Whether two texts differ at most in line endings and in the spaces around them."""
    return one.replace("\r\n", "\n").strip() == other.replace("\r\n", "\n").strip()


def saved_request(event: dict) -> dict:
    """The note this tool call sends, empty when it is not one of the waiting ones.

    The call must be this action and nothing else, with the parameters `save` printed. Only the
    text may differ, because Claude copies it: to_approve then asks the developer."""
    call = event.get("tool_input")
    if not isinstance(call, dict) or set(call) != {"ActionName", "RequestParameters"}:
        return {}
    if call["ActionName"] != ACTION:
        return {}
    request = parse(call["RequestParameters"])
    note = waiting_note(request.get("requestId"))
    text = request.get("messageText")
    if not note or not isinstance(text, str) or not 0 < text_size(text) <= MAX_TEXT:
        return {}
    return request if {**request, "messageText": note["messageText"]} == note else {}


def to_approve(event: dict, note: dict) -> str:
    """What the developer has to approve before this note goes out, empty when it is the
    saved text for the Issue the session is linked to."""
    import ident

    issue = str(note["issueEntryNo"])
    linked = ident.issue_no(str(event.get("session_id") or ""))
    unchanged = same_text(note["messageText"], waiting_note(note["requestId"])["messageText"])
    if issue == linked and unchanged:
        return ""
    words = " ".join(note["messageText"].replace("*", "").split())
    words = "".join(filter(str.isprintable, words))
    size = f"{len(note['messageText']):,}".replace(",", ".")
    start = f"«{words}»" if len(words) <= SHOWN else f"«{words[:SHOWN]}…» (in tutto {size} caratteri)"
    if issue == "0":
        return NO_ISSUE.format(project=note["projectID"], customer=note["customerNo"], start=start)
    if issue == linked:
        return OTHER_TEXT.format(issue=issue, start=start)
    return OTHER_ISSUE.format(
        issue=issue, start=start,
        linked=f"lavora sulla Issue {linked}" if linked else "non è collegata a una Issue")


def confirm(event: dict) -> None:
    """Delete the note when the answer says Business Central has it."""
    note = saved_request(event)
    if note and RE_CONFIRMED.search(json.dumps(event.get("tool_response"))):
        os.remove(file_path(f"note-{note['requestId']}"))
        tell("allow", "sent")


def main() -> int:
    """Run one command; see the top of this file."""
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    sys.path.insert(0, os.path.join(HERE, "..", "metrics"))
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="The work note on a Business Central Issue.")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("save")
    command.add_argument("--issue", type=int, default=0)
    command.add_argument("--customer", default="")
    command.add_argument("--project", default="")
    command = commands.add_parser("hours")
    command.add_argument("--issue", type=int, required=True)
    command.add_argument("--estimated", type=float, required=True)
    command.add_argument("--booked", type=float, required=True)
    commands.add_parser("refused").add_argument("request_id")
    commands.add_parser("remind").add_argument("--questions", action="store_true")
    for name in ("waiting", "confirm", "check"):
        commands.add_parser(name)
    args = parser.parse_args()

    if args.command == "save":
        return save(args.issue, args.customer, args.project, sys.stdin.read())
    if args.command == "hours":
        hours(args.issue, args.estimated, args.booked)
        return 0
    if args.command == "refused":
        return refused(args.request_id)
    if args.command == "waiting":
        print_waiting()
        return 0
    event = parse(sys.stdin.read())
    os.environ["HOOK_SESSION"] = str(event.get("session_id") or "")
    if args.command == "check":
        note = saved_request(event)
        text = to_approve(event, note) if note else ""
        print(json.dumps(text) if text else "", end="")
        return 0 if note else 1
    if args.command == "confirm":
        confirm(event)
        return 0
    text = remind(event, args.questions)
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
