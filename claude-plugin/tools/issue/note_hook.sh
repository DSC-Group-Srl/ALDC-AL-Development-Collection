#!/usr/bin/env bash
#
# Work note on the Business Central Issue (hooks/hooks.json). The rules are in note.py.
#
#   note_hook.sh remind    Stop: in a session linked to an Issue, asks Claude for the note when
#                          one is due. When questions.txt says on, also the two questions of
#                          skill-bc-issue 6, the second one in sessions without an Issue
#   note_hook.sh confirm   PostToolUse of the two Business Central write tools: a note Business
#                          Central has confirmed is deleted from this PC
#
# Every other session and call leaves at once, without python. Never blocks: no python, or an
# error in note.py, and nothing happens.
#
# Setting: questions.txt, one word, on or off; ALDC_ISSUE_QUESTIONS=on or off decides for one PC.
# Kill switch: ALDC_ISSUE_NOTE_DISABLE=1. Self-test: bash tools/issue/test_note.sh.
set -uo pipefail
[ "${ALDC_ISSUE_NOTE_DISABLE:-}" = "1" ] && exit 0
[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] && exit 0

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:-}"
args=("$mode")
INPUT="$(cat 2>/dev/null || true)"
case "$mode" in
  remind)
    sid_re='"session_id"[[:space:]]*:[[:space:]]*"([A-Za-z0-9_-]+)"'
    [[ $INPUT =~ $sid_re ]] || exit 0
    issue="$(head -c 32 "${ALDC_LIVE_DIR:-${USERPROFILE:-$HOME}/.claude/aldc-plugin-data/live}/${BASH_REMATCH[1]}.issue" 2>/dev/null)"
    questions="$(printf '%s' "${ALDC_ISSUE_QUESTIONS:-$(cat "$here/questions.txt" 2>/dev/null)}" | tr -cd 'A-Za-z')"
    if [ "${questions,,}" = on ]; then
      args+=(--questions)
    else
      [[ $issue =~ ^[1-9][0-9]*$ ]] || exit 0
    fi ;;
  confirm)
    case "$INPUT" in *Create_IssueNoteRequest_PAG75123*) ;; *) exit 0 ;; esac ;;
  *) exit 0 ;;
esac

. "$here/../python/find-python.sh" 2>/dev/null || aldc_python() { echo python3 python py; }
for c in $(aldc_python); do
  command -v "$c" >/dev/null 2>&1 || continue
  printf '%s' "$INPUT" | "$c" "$here/note.py" "${args[@]}" 2>/dev/null
  break
done
exit 0
