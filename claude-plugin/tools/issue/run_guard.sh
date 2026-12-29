#!/usr/bin/env bash
#
# PreToolUse guard on Task/Agent: al-conductor and al-developer do not start until someone has
# said which Business Central Issue the work belongs to. Routed here by tools/hooks/pretooluse.sh.
#
# Why: a run is the unit DSC's estimation model learns from (planned size, measured minutes,
# tokens), and it is only usable when it carries the Issue it was planned and billed on. Up to
# bc-dev 8.19 none of 72 recorded runs did. The session-start hook links a session when the spec
# already names the Issue; this guard covers the other case — the run is about to start and
# nobody was asked.
#
# al-developer is asked since 11.7: 73% of the AL sessions carried no Issue, and most of them never
# start a conductor. It is asked only when the main thread launches it (no agent_id: a session
# started as an agent has an agent_type but can ask), because a subagent cannot ask the user; without python or a session id the answer cannot be recorded, so it passes.
#
# A launch of al-conductor or al-developer (bare or bc-dev:) passes when
#   - the brief names a NUMBER (`BC Issue: 4821`, opening a line or a sentence), or
#   - the spec the brief names has a header line `**BC Issue:** 4821|none`, or
#   - the session already holds the answer (tools/metrics/emit.py AldcIssue issueNo=<n|none>,
#     run by skill-bc-issue after the user's answer), or
#   - the in-progress spec whose `**Branch:**` is this branch has that header line.
# First match wins, except that "none" gives way to a number further down: it was the answer for
# other work. issue_facts.py reads all of them. The guard links the session itself, because up to
# 9.4 a number written only in the brief was never recorded and the run's telemetry carried no
# Issue, and says so when the session was on something else.
# A brief that only says `BC Issue: none` no longer passes on its own: on 9.x most runs started
# that way with no Issue and no trace of anyone being asked. "No Issue" stays a valid answer -
# it just has to be recorded (AldcIssue issueNo=none source=user), which also tells the
# estimation queries "asked, none" apart from "never asked" (issueState on AldcRunStart).
# Otherwise it is denied once with what to do. Nothing is ever blocked for good.
# Without python (the metrics scripts are python) the old brief rule applies: number or none.
#
# Spec gate, checked first: tools/spec-guard/spec_guard.py gate denies the launch while the spec
# of the run has an unanswered Open Questions row, an Excluded-by-the-user row whose answer ref
# is not a recorded "exclude" answer about that part (.dsc/answers.jsonl), or an empty
# requirement-coverage cell. It also covers an al-developer launch whose prompt names a *.spec.md
# (only bc-dev's own agents: blazor-dev gates its own). It asks (never allows silently) when it
# fails, when several specs are candidates and none is named, or when the named spec is not
# found anywhere in the repository (a name without its full path is searched).
# An old-template spec passes with a migrate note (additionalContext), printed with this guard's
# allow. Without python it is skipped. Kill switch: ALDC_SPEC_GUARD_DISABLE=1.
# Self-test: python tools/spec-guard/test_spec_guard.py (also covers this script).
#
# A gate that cannot run (empty output, non-zero exit: typically a cached `python3` that is the
# Microsoft Store stub) first drops a stale python cache (aldc_python_recheck), resolves python
# again and, when another interpreter comes back, runs the gate once more with it. Only a gate
# that still cannot run becomes the "failed to run" ask.
#
# Telemetry: the Issue deny emits hook_event issue-run-guard deny no-bc-issue <inputChars> (B5),
# no-bc-issue-developer for al-developer.
# The "failed to run" ask emits hook_event issue-run-guard ask gate-not-run <inputChars>, in the
# background, so it never delays or changes the answer (a crash inside spec_guard.py already
# emits its own internal-error and is not counted again).
#
# Every other subagent, and anything outside an AL workspace, passes untouched.
# Contract: decision JSON on stdout, exit 0; allowed -> prints nothing. Bash, python for the spec gate.
# Kill switch: ALDC_ISSUE_RUN_GUARD_DISABLE=1 (whole guard). Self-test: tools/hooks/test_dispatchers.sh.

set -uo pipefail
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../python/find-python.sh" 2>/dev/null || {
  aldc_python() { echo python3 python py; }
  aldc_python_recheck() { :; }
}
[ "${ALDC_ISSUE_RUN_GUARD_DISABLE:-}" = "1" ] && exit 0

INPUT="$(cat 2>/dev/null || true)"

sub="$(printf '%s' "$INPUT" | grep -oE '"subagent_type"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 \
  | sed -E 's/^"[^"]+"[[:space:]]*:[[:space:]]*"//; s/"$//' || true)"
case "${sub##*:}" in
  al-conductor|al-developer) ;;
  *) exit 0 ;;
esac

# AL workspace only (app.json at the root or one level down).
if [ ! -f "app.json" ] && ! find . -maxdepth 2 -iname "app.json" -print -quit 2>/dev/null | grep -q .; then
  exit 0
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || echo .)"
hook_event() { :; }
. "$here/../metrics/hook_event.sh" >/dev/null 2>&1 || true
gate_ctx=""
allow() { [ -n "$gate_ctx" ] && printf '%s\n' "$gate_ctx"; exit 0; }
sg="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../spec-guard/spec_guard.py"
if [ "${ALDC_SPEC_GUARD_DISABLE:-}" != "1" ] && [ -f "$sg" ]; then
  for c in $(aldc_python); do
    command -v "$c" >/dev/null 2>&1 || continue
    gate="$(printf '%s' "$INPUT" | "$c" "$sg" gate --plugin bc 2>/dev/null)"; rc=$?
    if [ -z "$gate" ] && [ "$rc" -ne 0 ]; then
      aldc_python_recheck 2>/dev/null || true
      c2="$(aldc_python | head -1)"
      if [ -n "$c2" ] && [ "$c2" != "$c" ] && command -v "$c2" >/dev/null 2>&1; then
        gate="$(printf '%s' "$INPUT" | "$c2" "$sg" gate --plugin bc 2>/dev/null)"; rc=$?
      fi
    fi
    if [ -z "$gate" ] && [ "$rc" -ne 0 ]; then
      hook_event issue-run-guard ask gate-not-run "${#INPUT}" >/dev/null 2>&1 || true
      gate='{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"ALDC spec gate: il controllo della spec non è partito, quindi la spec non è stata controllata. Decidi tu se il lancio può partire."}}'
    fi
    case "$gate" in
      *'"permissionDecision"'*) printf '%s\n' "$gate"; exit 0 ;;
      ?*) gate_ctx="$gate" ;;
    esac
    break
  done
fi
agent="${sub##*:}"
sub_re='"agent_id"[[:space:]]*:[[:space:]]*"[^"]+"'
[ "$agent" = al-developer ] && [[ $INPUT =~ $sub_re ]] && allow

PY=""
# Only an interpreter that runs: on Windows `python3` is often the Microsoft Store stub, which
# exists on PATH and fails every call - the link would then be lost without a word.
for c in $(aldc_python); do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
sid="$(printf '%s' "$INPUT" | grep -oE '"session_id"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 \
  | sed -E 's/^"[^"]+"[[:space:]]*:[[:space:]]*"//; s/"$//' | tr -cd 'A-Za-z0-9_-')"
[ -n "$sid" ] || sid="${CLAUDE_CODE_SESSION_ID:-}"

brief="-" named="-" branch="-" held="-" shared="-"
facts=""
[ -n "$PY" ] && facts="$(printf '%s' "$INPUT" | "$PY" "$here/issue_facts.py" 2>/dev/null | tr -d '\r')"
is_number() { [[ ${1:-} =~ ^[1-9][0-9]{0,9}$ ]]; }
for f in $facts; do
  case "$f" in
    brief=*) brief="${f#*=}" ;; named=*) named="${f#*=}" ;; branch=*) branch="${f#*=}" ;;
    held=*) held="${f#*=}" ;; shared=*) shared="${f#*=}" ;;
  esac
done

# 1. No python (or no session id): nothing can be recorded, keep the brief and spec rule.
if [ -z "$facts" ]; then
  [ "$agent" = al-developer ] && allow
  printf '%s' "$INPUT" | grep -qiE 'BC Issue(\*\*)?:(\*\*)?[[:space:]]*`?([1-9][0-9]{0,9}|none)([^0-9A-Za-z]|$)' && allow
  here_branch="$(git branch --show-current 2>/dev/null || true)"
  if [ -n "$here_branch" ]; then
    while IFS= read -r spec; do
      head="$(head -c 8000 "$spec" 2>/dev/null | tr -d '\r')"
      printf '%s\n' "$head" | grep -qF "**Branch:** \`$here_branch\`" || continue
      printf '%s\n' "$head" | grep -qiE '^\*\*BC Issue:\*\*[[:space:]]*([1-9][0-9]{0,9}|none)([^0-9A-Za-z]|$)' && allow
    done < <(find . -maxdepth 5 -path '*/requirements/in-progress/*' -name '*.spec.md' 2>/dev/null)
  fi
fi
if [ -n "$facts" ] && [ -z "$sid" ]; then
  [ "$agent" = al-developer ] && allow
  case "$brief$named$branch" in *[0-9]*|*none*) allow ;; esac
fi

record() {
  [ -n "$PY" ] && [ -n "$sid" ] && "$PY" "$here/../metrics/emit.py" AldcIssue "issueNo=$1" \
    "source=$2" --session "$sid" >/dev/null 2>&1
}
moved() {
  local from="dalla Issue $held" note=" se il lavoro sulla $held non ha ancora la sua nota, proponi di scriverla." text
  [ "$held" = "-" ] && return 0
  is_number "$held" || { from="da 'nessuna Issue'"; note=""; }
  text="ALDC Issue: la sessione passa $from alla Issue $1, come indicato $2: da ora telemetria e note vanno sulla $1. Dillo all'utente in una riga;$note"
  text="${text%;}"
  if [ -n "$gate_ctx" ]; then
    gate_ctx="${gate_ctx/\"additionalContext\": \"/\"additionalContext\": \"$text }"
  else
    gate_ctx="{\"hookSpecificOutput\":{\"hookEventName\":\"PreToolUse\",\"additionalContext\":\"$text\"}}"
  fi
}
link() {
  [ "$1" = "$held" ] && allow
  record "$1" "$2"
  moved "$1" "$3"
  allow
}
# 2. A number in the brief, then in the spec the brief names: a session that moves on to a second
# task names its Issue there.
is_number "$brief" && link "$brief" brief "nel brief"
is_number "$named" && link "$named" spec "nella spec"
# 3. What the session already answered. "none" gives way to a number in the branch's spec: it was
# the answer for other work.
is_number "$held" && allow
is_number "$branch" && link "$branch" spec "nella spec del branch"
[ "$held" = none ] && allow
if [ "$named" = none ] || [ "$branch" = none ]; then
  record none spec
  allow
fi

emit_py="$here/../metrics/emit.py"
command -v cygpath >/dev/null 2>&1 && emit_py="$(cygpath -m "$emit_py")"
[ -n "$PY" ] || PY=python
rule=no-bc-issue
[ "$agent" = al-developer ] && rule=no-bc-issue-developer
hook_event issue-run-guard deny "$rule" "${#INPUT}" >/dev/null 2>&1 || true
printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' \
  "ALDC Issue: $agent parte solo dopo che l'utente ha detto a quale Issue di Business Central appartiene il lavoro, e nessuno lo ha ancora chiesto. Prima individua la Issue probabile con bc-dev:skill-bc-issue: la proprietà customer del repository più le Issue aperte assegnate a questo sviluppatore (tools/issue/whoami.sh dà l'e-mail aziendale dell'account gh, List_Employees la collega al dipendente). Poi PROPONILA con AskUserQuestion: 'È questa la Issue di Business Central per questo lavoro?', con la candidata migliore per prima, fino ad altre due, 'Nessuna Issue per questo lavoro' e la risposta libera per un altro numero. Non collegare mai una Issue senza il sì dell'utente; una Issue senza stima è normale. Se la connessione businesscentral non ha fatto l'accesso, chiedi direttamente il numero, con la stessa opzione 'Nessuna Issue'. Poi registra la risposta dove la leggono gli script: nella riga di intestazione della spec '**BC Issue:** <number> (<reference>)' o '**BC Issue:** none' (se il requisito ha una spec), e 'BC Issue: <number|none>' nel brief che passi ad $agent. Se la risposta è 'Nessuna Issue', registra anche: ${PY//\\//} '$emit_py' AldcIssue issueNo=none source=user (un brief che dice solo 'BC Issue: none' non basta). Dopo, rilancia bc-dev:$agent. Si chiede una volta sola per sessione; se poi il lavoro passa a un'altra Issue, scrivi 'BC Issue: <numero>' su una riga del brief e la sessione si collega a quella. Se nessuno può rispondere (sessione senza utente), registra issueNo=none source=agent e rilancia. Non indovinare un numero e non scrivere 'none' senza aver chiesto."
