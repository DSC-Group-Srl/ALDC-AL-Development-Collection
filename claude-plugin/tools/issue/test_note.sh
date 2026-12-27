#!/usr/bin/env bash
# Self-test for the work note on an Issue: tools/issue/note.py and tools/issue/note_hook.sh, on a
# throwaway repository. What bc-guard lets through is tested in tools/bc-guard/test_hook.sh.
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
stop() { printf '{"session_id":"%s","cwd":"%s","permission_mode":"%s","stop_hook_active":%s,"background_tasks":%s}' \
  "${1:-sess-note-0001}" "$(winpath "$P")" "${2:-auto}" "${3:-false}" "${4:-[]}" | bash "$HERE/note_hook.sh" remind; }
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
o="$(printf 'x' | note save --issue 0)" && bad "Issue 0 saved" || check "Issue 0 is not saved" "$o" "non è il numero di una Issue"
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
o="$(stop sess-note-0001 auto false '[{"id":"t","type":"subagent"}]')"; empty "waiting for background work: silent" "$o"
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

exit $FAIL
