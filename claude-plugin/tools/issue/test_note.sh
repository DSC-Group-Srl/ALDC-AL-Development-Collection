#!/usr/bin/env bash
# Self-test for the work note on an Issue and the two questions to the developer:
# tools/issue/note.py and tools/issue/note_hook.sh, on a throwaway repository. What bc-guard lets through is tested in tools/bc-guard/test_hook.sh.
# Nothing reaches Business Central, telemetry or the user's real state.
# Exits non-zero on any failure. Skips (exit 0) when no python is on PATH.
set -u
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../python/find-python.sh" 2>/dev/null || aldc_python() { echo python3 python py; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
FAIL=0
ok()  { echo "ok   $1"; }
bad() { echo "FAIL $1"; FAIL=1; }
check() { if printf '%s' "$2" | grep -qF -- "$3"; then ok "$1"; else bad "$1 :: ${2:0:400}"; fi; }
empty() { if [ -z "$2" ]; then ok "$1"; else bad "$1 :: ${2:0:300}"; fi; }

PY=""
for c in $(aldc_python); do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
[ -n "$PY" ] || { echo "skip: no python on PATH"; exit 0; }

export ALDC_METRICS_EXCLUDE=1 ALDC_METRICS_APPINSIGHTS_DISABLE=1
export ALDC_LIVE_DIR="$T/live" CLAUDE_PLUGIN_DATA="$T/data" ALDC_ISSUE_NOTES_DIR="$T/notes"
export ALDC_ISSUE_QUESTIONS=off
unset ALDC_ISSUE_NOTE_DISABLE CLAUDE_CODE_SESSION_ID CLAUDE_CODE_REMOTE CLAUDE_PROJECT_DIR
export GIT_CONFIG_GLOBAL="$T/gitconfig" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$T/live"

HOUR=3600
NOW="$(date +%s)"
P="$T/proj"
git init -q -b main "$P"
git -C "$P" config user.name Dev; git -C "$P" config user.email dev@example.com
winpath() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }

# commit <seconds ago> [author]
commit() {
  local at="@$((NOW - $1)) +0000"
  GIT_AUTHOR_DATE="$at" GIT_COMMITTER_DATE="$at" git -C "$P" commit -q --allow-empty -m x ${2:+--author="$2"}
}
# clocks <since: seconds ago> <asked: seconds ago>
clocks() { mkdir -p "$T/notes"; printf '{"since": %s, "asked": %s}' "$((NOW - $1))" "$((NOW - $2))" > "$T/notes/issue-4821.json"; }
note() { "$PY" "$HERE/note.py" "$@"; }
json() { PYTHONIOENCODING=utf-8 "$PY" -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1]))' "$1"; }
HOOK="$HERE/note_hook.sh"
stop() { printf '{"session_id":"%s","cwd":"%s","transcript_path":"%s","permission_mode":"%s","stop_hook_active":%s,"background_tasks":%s}' \
  "${1:-sess-note-0001}" "$(winpath "$P")" "$(winpath "$T/session.jsonl")" "${2:-auto}" "${3:-false}" "${4:-[]}" | bash "$HOOK" remind; }
# answered <request line> <answer of Business Central> [action]
answered() {
  local event
  event="$("$PY" -c 'import json,sys
print(json.dumps({"tool_name":"x","tool_input":{"ActionName":sys.argv[3],"RequestParameters":sys.argv[1]},"tool_response":[{"type":"text","text":sys.argv[2]}]}))' \
    "$1" "$2" "${3:-Create_IssueNoteRequest_PAG75123}")"
  printf '%s' "$event" | bash "$HERE/note_hook.sh" confirm
}
files() { ls "$T/notes" 2>/dev/null | grep -c "^$1-"; }

echo "=== save, waiting, refused"
TEXT='**Fatto:** l'"'"'IVA è "giusta" \ provata
**Manca:** niente'
one="$(printf '%s\n' "$TEXT" | note save --issue 4821)"
[ "$(printf '%s' "$one" | json 'sorted(d)')" = "['clientName', 'issueEntryNo', 'messageText', 'requestId']" ] && ok "save prints the four parameters" || bad "parameters :: $one"
[ "$(printf '%s' "$one" | json '(d["issueEntryNo"], d["clientName"], len(d["requestId"]))')" = "(4821, 'bc-dev', 36)" ] && ok "the Issue, the program and an identifier" || bad "values :: $one"
[ "$(printf '%s' "$one" | json 'd["messageText"]' | tr -d '\r')" = "$TEXT" ] && ok "accents, quotes, backslashes and new lines arrive as written" || bad "text :: $one"
[ "$(files note)" = 1 ] && ok "the note is on this PC before it is sent" || bad "no local note"
[ "$(note waiting | tr -d '\r')" = "$(printf '%s' "$one" | tr -d '\r')" ] && ok "waiting prints the same request, same identifier" || bad "waiting changed the request"
two="$(printf 'due' | note save --issue 77 | tr -d '\r')"
[ "$(printf '%s\n' "$two" | wc -l)" -eq 2 ] && [ "$(printf '%s\n' "$two" | head -1)" = "$(printf '%s' "$one" | tr -d '\r')" ] && ok "a new note is printed after the ones still waiting" || bad "order :: $two"
o="$(printf ' \n' | note save --issue 4821)" && bad "empty text saved" || check "an empty text is not saved" "$o" "Nota non salvata: ha 0 caratteri"
o="$(printf 'x' | note save --issue 0)" && bad "Issue 0 saved" || check "Issue 0 is not saved" "$o" "serve il numero di una Issue"
long() { "$PY" -c 'import sys; sys.stdout.reconfigure(encoding="utf-8"); print(chr(int(sys.argv[1]))*int(sys.argv[2]))' "$1" "$2"; }
o="$(long 97 2001 | note save --issue 4821)" && bad "2001 characters saved" || check "2001 characters are too many" "$o" "ha 2001 caratteri"
o="$(long 128512 1001 | note save --issue 4821)" && bad "2002 characters saved" || check "an emoji counts as two characters" "$o" "ha 2002 caratteri"
long 128512 1000 | note save --issue 4821 >/dev/null && ok "2000 characters are fine" || bad "2000 characters refused"
[ "$(files note)" = 3 ] && ok "only the good ones are kept" || bad "expected 3 notes, got $(files note)"
id="$(printf '%s' "$one" | json 'd["requestId"]' | tr -d '\r')"
note refused "$id" && [ "$(files note)$(files refused)" = 21 ] && ok "a refused text stays on this PC" || bad "refused"
note waiting | grep -q "$id" && bad "a refused note is still offered" || ok "a refused note is not offered again"
o="$(note refused "$id")" && bad "refused twice" || check "refused only knows the waiting notes" "$o" "Nessuna nota in attesa"
note refused "x/../issue-4821" >/dev/null && bad "refused took a path" || ok "refused takes an identifier, not a path"

echo "=== confirm: only Business Central's own confirmation deletes a note"
rm -rf "$T/notes"; one="$(printf 'uno' | note save --issue 4821 | tr -d '\r')"
gone() { [ "$(files note)" = 0 ] && ok "$1" || bad "$1"; }
kept() { [ "$(files note)" = 1 ] && ok "$1" || bad "$1"; }
answered "$one" '{"error":{"code":"Application_DialogException","message":"The issue 4821 does not exist."}}'; kept "an error keeps the note"
answered "$one" '{"createdEntryNo":0,"createdNoteEntryNo":0,"alreadyDone":false}'; kept "nothing created keeps the note"
answered "$one" '{"createdEntryNo":12}' Create_Issue_PAG75105; kept "the answer of another action keeps the note"
answered "${one/4821/4822}" '{"createdEntryNo":12}'; kept "the answer to other parameters keeps the note"
ALDC_ISSUE_NOTE_DISABLE=1 answered "$one" '{"createdEntryNo":12}'; kept "kill switch"
o="$(answered "$one" '{"@odata.etag":"x","createdEntryNo":12,"createdNoteEntryNo":7,"alreadyDone":false}')"; gone "a confirmed note is deleted"; empty "and nothing is said" "$o"
one="$(printf 'uno' | note save --issue 4821 | tr -d '\r')"
answered "$one" '{"createdEntryNo":0,"alreadyDone":true}'; gone "a note sent twice is deleted too"

echo "=== check: what the developer approves for a note on another Issue"
# approves <request line>: the text bc-guard shows for it
approves() {
  "$PY" -c 'import json,sys
print(json.dumps({"session_id":"sess-note-0001","tool_input":{"ActionName":"Create_IssueNoteRequest_PAG75123","RequestParameters":sys.argv[1]}}))' \
    "$1" | note check | json d
}
o="$(approves "$(printf 'Fatto: tutto' | note save --issue 4821 | tr -d '\r')")"; check "a short note is shown whole" "$o" "La nota comincia così: «Fatto: tutto»"
o="$(approves "$(long 97 1430 | note save --issue 4821 | tail -1 | tr -d '\r')")"; check "a long one is cut, with its whole length" "$o" "aaa…» (in tutto 1.430 caratteri)"

echo "=== remind: when Claude is asked for a note"
rm -rf "$T/notes"
commit $((3 * HOUR))
o="$(stop)"; empty "session without an Issue: silent" "$o"
printf none > "$T/live/sess-note-0001.issue"
o="$(stop)"; empty "the developer said there is no Issue: silent" "$o"
printf 4821 > "$T/live/sess-note-0001.issue"
o="$(stop)"; empty "no commit since the session was linked: silent" "$o"
[ -s "$T/notes/issue-4821.json" ] && ok "the starting point is written down" || bad "no starting point"
commit $((-60)) "Other <other@example.com>"
o="$(stop)"; empty "somebody else's commit: silent" "$o"
git -C "$P" checkout -q -b side HEAD~1; commit $((-61)) "Other <other@example.com>"; git -C "$P" checkout -q main
GIT_COMMITTER_DATE="@$((NOW + 62)) +0000" git -C "$P" merge -q --no-ff -m x side
o="$(stop)"; empty "only a merge: silent" "$o"

clocks $((5 * HOUR)) $((5 * HOUR))
o="$(stop sess-note-0001 plan)"; empty "plan mode: silent" "$o"
o="$(stop sess-note-0001 auto true)"; empty "already continuing because of a Stop hook: silent" "$o"
o="$(stop sess-note-0001 auto false '[{"id":"t","type":"subagent"}]')"; empty "an agent works in the background: silent" "$o"
o="$(stop sess-note-0001 auto false '[{"id":"s","type":"shell"},{"id":"t","type":"subagent"}]')"; empty "an agent and a command: silent" "$o"
o="$(stop sess-note-0001 auto false '[{"id":"w","type":"workflow"}]')"; empty "a workflow: silent" "$o"
o="$(stop sess-note-0001 auto false '[{"id":"s","type":"shell"},{"id":"m","type":"monitor"}]')"; check "only a command and a monitor in the background: asked" "$o" "ci sono commit nuovi dal "
clocks $((5 * HOUR)) $((5 * HOUR))
o="$(ALDC_ISSUE_NOTE_DISABLE=1 stop)"; empty "kill switch" "$o"
o="$(CLAUDE_CODE_REMOTE=true stop)"; empty "cloud session: silent" "$o"
o="$(cd "$T" && printf '{"session_id":"sess-note-0001","cwd":"%s"}' "$(winpath "$T/live")" | bash "$HERE/note_hook.sh" remind)"; empty "not a repository: silent" "$o"
o="$(stop)"
check "a new commit: Claude is asked for the note" "$(printf '%s' "$o" | json 'd["hookSpecificOutput"]["additionalContext"]')" "Nota sulla Issue 4821: ci sono commit nuovi dal "
[ "$(printf '%s' "$o" | json 'd["hookSpecificOutput"]["hookEventName"]' | tr -d '\r')" = Stop ] && ok "as Stop hook feedback" || bad "event name :: $o"
o="$(stop)"; empty "asked once, not at every stop" "$o"
later() { sed -i -E 's/"asked": [0-9.]+/"asked": 0/' "$T/notes/issue-4821.json"; }
later; o="$(stop)"; check "never written: asked again after 4 hours, for the same commits" "$o" "ci sono commit nuovi dal "
printf 'fatto' | note save --issue 4821 >/dev/null
later; o="$(stop)"; empty "nothing new after the note: silent" "$o"
commit $((-120))
o="$(stop)"; check "a commit after the note: asked again" "$o" "ci sono commit nuovi dal "

echo "=== remind: notes still to send"
printf '{"tried": %s}' "$((NOW - 21 * HOUR))" > "$T/notes/sending.json"
o="$(stop)"; check "a waiting note is offered again the next day" "$o" "ancora da inviare da questo PC: 1"
o="$(stop)"; empty "once a day" "$o"
touch -d "@$((NOW - 31 * 24 * HOUR))" "$T"/notes/note-*
stop >/dev/null; [ "$(files note)" = 0 ] && ok "after 30 days it is deleted" || bad "old note kept"

echo "=== the setting of the two questions: questions.txt, one word"
case "$(tr -d '\r\n' < "$HERE/questions.txt")" in on|off) ok "it says on or off" ;; *) bad "questions.txt must say on or off" ;; esac
mkdir -p "$T/plugin"; cp -r "$HERE" "$HERE/../python" "$HERE/../metrics" "$T/plugin/"
HOOK="$T/plugin/issue/note_hook.sh"
for word in 'On\r\n' off si ''; do
  clocks 0 0; printf "$word" > "$T/plugin/issue/questions.txt"
  o="$(ALDC_ISSUE_QUESTIONS= stop)"
  case "$word" in
    On*) check "on: Claude is asked to read the hours" "$o" "Issue 4821: leggi la stima" ;;
    *) empty "'$word': nothing is asked" "$o" ;;
  esac
done
clocks 0 0; o="$(ALDC_ISSUE_QUESTIONS=on stop)"; check "ALDC_ISSUE_QUESTIONS decides for one PC" "$o" "leggi la stima"
HOOK="$HERE/note_hook.sh"
export ALDC_ISSUE_QUESTIONS=on

# worked <minutes> [AL lines] [minutes ago]: the transcript of the session, an entry every 5
# minutes, then a file of that many lines
worked() {
  "$PY" - "$(winpath "$T/session.jsonl")" "$(winpath "$P/src/a.al")" "$1" "${2:-0}" "${3:-0}" <<'EOF'
import json, sys, time
from datetime import datetime, timezone
path, al, minutes, lines, ago = *sys.argv[1:3], *map(int, sys.argv[3:])
end = time.time() - ago * 60
code = "\n".join(f"Message('line {n}');" for n in range(lines))
write = {"type": "tool_use", "id": "t1", "name": "Write", "input": {"file_path": al, "content": code}}
rows = [(left, "user", "x") for left in range(minutes, -1, -5)]
rows += [(0, "assistant", [write]), (0, "user", [{"type": "tool_result", "tool_use_id": "t1"}])]
with open(path, "w", encoding="utf-8") as fh:
    for left, kind, content in rows:
        at = datetime.fromtimestamp(end - left * 60, timezone.utc).isoformat()
        print(json.dumps({"type": kind, "timestamp": at, "message": {"content": content}}), file=fh)
EOF
}
# spent <hours> <estimate> <minutes ago they were counted>: the hours of the Issue, read today
spent() {
  printf '{"since": %s, "asked": %s, "hours_asked": %s, "spent": %s, "estimated": %s, "counted": %s}' \
    "$NOW" "$NOW" "$NOW" "$1" "$2" "$((NOW - $3 * 60))" > "$T/notes/issue-4821.json"
}
state() { json "$1" < "$T/notes/issue-4821.json" | tr -d '\r'; }

echo "=== first question: are the hours of the Issue enough"
clocks $((5 * HOUR)) $((5 * HOUR)); commit $((-180)); worked 0
o="$(stop)"; check "the hours are read first" "$o" "Issue 4821: leggi la stima e le ore"; check "with the note, when it is due" "$o" "ci sono commit nuovi dal "
o="$(stop)"; empty "not connected, nothing read: silent for the day" "$o"
note hours --issue 4821 --estimated 4 --booked 1.5
[ "$(state '(d["estimated"], d["spent"])')" = "(4.0, 1.5)" ] && ok "the hours read are kept" || bad "hours :: $(cat "$T/notes/issue-4821.json")"
spent 1 4 50; worked 50; o="$(stop)"; empty "less than half of the estimate: silent" "$o"
[ "$(state 'round(d["spent"], 1)')" = 1.8 ] && ok "the activity of the session is added" || bad "spent :: $(cat "$T/notes/issue-4821.json")"
spent 1.5 4 300; worked 10; o="$(stop)"; empty "a pause is not work" "$o"
spent 1.55 4 50; worked 50; o="$(stop)"; check "half of the estimate: the developer is asked" "$o" "Issue 4821: circa 2,4 ore usate su 4 stimate"
o="$(stop)"; empty "once" "$o"
printf 'basta' | note save --issue 4821 >/dev/null; [ "$(state '"enough_asked" in d')" = True ] && ok "a note does not make it start again" || bad "forgotten after a note"
spent 3.3 8 50; o="$(stop)"; check "8 hours: still at half" "$o" "su 8 stimate"
spent 7.05 10 50; o="$(stop)"; empty "over 8 hours: not at half" "$o"
spent 7.3 10 50; o="$(stop)"; check "over 8 hours: at 80%" "$o" "circa 8,1 ore usate su 10 stimate"
mkdir -p "$T/session/subagents"; mv "$T/session.jsonl" "$T/session/subagents/agent-1.jsonl"
spent 1.55 4 50; o="$(stop)"; check "the work of the subagents counts" "$o" "circa 2,4 ore"
rm -rf "$T/session"
spent 3 4 50; sed -i 's/"asked": [0-9]*, "hours/"asked": 0, "hours/; s/"since": [0-9]*/"since": 0/' "$T/notes/issue-4821.json"
o="$(stop)"; check "it comes before the note" "$o" "ore usate su"; printf '%s' "$o" | grep -q "commit nuovi" && bad "both at once" || ok "and alone: the answer goes in the note"
o="$(stop)"; check "no answer: the note is asked for at the next stop" "$o" "ci sono commit nuovi"
spent 3 100 0; sed -i 's/"hours_asked": [0-9]*/"hours_asked": 0/' "$T/notes/issue-4821.json"
o="$(stop)"; check "the hours are read again the next day" "$o" "leggi la stima"
note hours --issue 4821 --estimated 100 --booked 2; [ "$(state 'd["spent"]')" = 3 ] && ok "fewer hours booked than counted: the higher number stays" || bad "spent :: $(state 'd["spent"]')"
note hours --issue 4821 --estimated 0 --booked 3; sed -i 's/"hours_asked": [0-9.]*/"hours_asked": 0/' "$T/notes/issue-4821.json"
o="$(stop)"; empty "an Issue without an estimate: nothing to ask" "$o"
note hours --issue 78 --estimated 4 --booked 3; printf 78 > "$T/live/sess-note-0078.issue"
o="$(stop sess-note-0078)"; check "hours read before the first stop" "$o" "Issue 78: leggi la stima"

echo "=== second question: what is the work for"
mkdir -p "$T/bin"
if command -v cygpath >/dev/null 2>&1; then
  printf '@type "%%~dp0answer.json"\r\n' > "$T/bin/gh.cmd"
else
  printf '#!/bin/sh\ncat "$(dirname "$0")/answer.json"\n' > "$T/bin/gh"; chmod +x "$T/bin/gh"
fi
export PATH="$T/bin:$PATH"
customer() { printf '[{"property_name":"product","value":null},{"property_name":"customer","value":"%s"}]' "$1" > "$T/bin/answer.json"; }
git -C "$P" remote add origin https://github.com/example-org/example-app.git
printf '{"id":"00000000-0000-0000-0000-000000000001","name":"App di prova"}' > "$P/app.json"
rm -rf "$T/notes"; customer "CLIENTE SRL"
worked 0 19; o="$(stop sess-none-0001)"; empty "19 lines: silent" "$o"
worked 0 30 $((8 * 24 * 60)); o="$(stop sess-none-0001)"; empty "lines of last week: silent" "$o"
worked 0 20; o="$(ALDC_ISSUE_QUESTIONS=off stop sess-none-0001)"; empty "switched off: silent" "$o"
o="$(stop sess-none-0001)"; check "20 lines of a customer's app: the developer is asked" "$o" "Il lavoro su App di prova"
check "saying who gets the answer" "$o" "la risposta va al project manager"
if command -v cygpath >/dev/null 2>&1; then
  printf '{"next": 0}' > "$T/notes/app-proj.json"
  printf '@echo run> "%%~dp0planted.txt"\r\n' > "$P/gh.cmd"; cp "$P/gh.cmd" "$P/gh.bat"
  (unset NoDefaultCurrentDirectoryInExePath; cd "$P" && stop sess-none-0001 >/dev/null)
  [ ! -e "$P/planted.txt" ] && ok "a gh inside the repository is never run" || bad "the gh of the repository was run"
  rm -f "$P/gh.cmd" "$P/gh.bat" "$P/planted.txt"
fi
o="$(stop sess-none-0002)"; empty "once a week per app, whatever the session" "$o"
week() { [ "$("$PY" -c 'import json,sys; print(round((json.load(open(sys.argv[1]))["next"]-float(sys.argv[2]))/86400))' "$(winpath "$T/notes/app-proj.json")" "$NOW" | tr -d '\r')" = "$2" ] && ok "$1" || bad "$1 :: $(cat "$T/notes/app-proj.json")"; }
week "next time in 7 days" 7
printf '{"next": 0}' > "$T/notes/app-proj.json"; printf none > "$T/live/sess-none-0001.issue"
o="$(stop sess-none-0001)"; check "a week later, also when there is no Issue" "$o" "collegato a una Issue"
printf '{"next": 0}' > "$T/notes/app-proj.json"; customer "Dsc Group"
o="$(stop sess-none-0001)"; empty "DSC's own product: silent" "$o"; week "and not looked up again for 7 days" 7
printf '{"next": 0}' > "$T/notes/app-proj.json"; printf '{"message":"Not Found"}' > "$T/bin/answer.json"
o="$(stop sess-none-0001)"; empty "customer unknown: silent" "$o"; week "looked up again the next day" 1
o="$(printf 'x' | note save --customer C1)" && bad "saved without a project" || check "without the project it is not saved" "$o" "il cliente e il progetto"
o="$(printf '**Cosa:** prova' | note save --customer C1 --project P1)"
[ "$(printf '%s' "$o" | json 'sorted(d)')" = "['clientName', 'customerNo', 'issueEntryNo', 'messageText', 'projectID', 'requestId']" ] && ok "the answer goes to the project" || bad "parameters :: $o"
[ "$(printf '%s' "$o" | json '(d["issueEntryNo"], d["customerNo"], d["projectID"])' | tr -d '\r')" = "(0, 'C1', 'P1')" ] && ok "with no Issue" || bad "values :: $o"
printf '{"tried": 0}' > "$T/notes/sending.json"
o="$(ALDC_ISSUE_QUESTIONS=off stop sess-none-0001)"; empty "switched off: a session without an Issue sends nothing" "$o"
o="$(stop sess-none-0001)"; check "an answer still to send is offered again" "$o" "ancora da inviare da questo PC: 1"

echo "=== telemetry: every step leaves an event"
LOG="$T/data/metrics/aldc-metrics.jsonl"
for rule in ask:note-due ask:hours-read ask:estimate-reached ask:work-reason ask:notes-waiting \
            allow:note-saved allow:reason-saved allow:hours-saved allow:sent deny:refused; do
  found=0
  for _ in $(seq 20); do
    grep '"hook": "issue-note"' "$LOG" 2>/dev/null | grep "\"decision\": \"${rule%%:*}\"" | grep -q "\"rule\": \"${rule#*:}\"" && { found=1; break; }
    sleep 0.5
  done
  [ $found = 1 ] && ok "$rule" || bad "no event for $rule"
done
grep '"rule": "note-due"' "$LOG" | grep -q '"issueNo": "4821"' && ok "the event names the Issue" || bad "no Issue on the event"
grep -qE 'giusta|Fatto|"C1"|"P1"' "$LOG" && bad "text or customer in telemetry" || ok "no text, customer or project of the note"

exit $FAIL
