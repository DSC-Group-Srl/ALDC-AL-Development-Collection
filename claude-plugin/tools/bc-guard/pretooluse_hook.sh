#!/usr/bin/env bash
#
# PreToolUse guard for the DSC Business Central MCP server (server name `businesscentral` in
# .mcp.json, so its tools arrive as mcp__plugin_bc-dev_businesscentral__<toolName>). Routed
# here by tools/hooks/pretooluse.sh; never a hooks.json entry of its own.
#
# Why it exists: the connection points at DSC's own PRODUCTION Business Central (company
# DSC GROUP SRL, configuration OPERATIONS) with the developer's own permissions, and that
# configuration also exposes write actions (Create_/Modify_ on Issues and Tasks, the timesheet
# insert API). bc-dev uses it to LOOK THINGS UP - which Issue a piece of work belongs to, what
# similar work was estimated at and what it took, the notes and files on it - never to change
# the company's books. A prompt-level "read only" does not survive a long session, so it is
# enforced here, with two exceptions:
#
#   bc_actions_search / bc_actions_describe / list_companies / list_environments -> allowed
#   bc_actions_read with an ActionName starting with List_                        -> allowed
#   bc_actions_write Create_ProductRangeClaim_*                                   -> "ask"
#   bc_actions_write Create_IssueNoteRequest_PAG75123, a note saved by note.py:
#     the saved text on the Issue the session is linked to                        -> "allow"
#     any other: a changed text, another Issue, a session without one, no Issue   -> "ask"
#   bc_actions_invoke with an ActionName starting with List_                      -> allowed
#   bc_actions_invoke Create_ProductRangeClaim_*                                  -> "ask"
#   bc_actions_invoke Create_IssueNoteRequest_PAG75123                            -> as above
#   these three with any other ActionName (Create_, Modify_, Delete_, bound and unbound
#   actions, List_ on bc_actions_write) or without a readable ActionName         -> denied
#   any other tool of the server                                                 -> denied
#
# The server split bc_actions_invoke into bc_actions_read (List actions only) and
# bc_actions_write (every other action), with the same parameters (schemas checked 2026-12-27).
# bc_actions_invoke is what servers not yet updated still have.
#
# The write a person confirms: claiming the object ID range of an AppSource app
# (skill-app-id-range). It assigns IDs at once and is not idempotent, so "ask" prompts on every
# call, also in auto and bypass modes. Releasing a range (MarkAsFree_) stays denied.
#
# The write that goes out by itself: the work note on the session's own Issue (skill-bc-issue 5).
# It adds one note, and sending it twice changes nothing. tools/issue/note.py check decides: the
# whole input must be that action with the parameters of a note saved on this PC. Anything else
# in the call, or no python to check it, and it is denied. A note on another Issue, or from a
# session without one (a note left from another day), asks the developer, who sees the Issue and
# the first words: what the session has read must not end up on an Issue nobody chose.
#
# Writing timesheet lines is dsc-timesheet's job, on its own connection; creating Issues and
# Tasks is a human step in Business Central.
#
# Read-only actions on this server are all List_ (pages and queries; one record is a List_ with
# a filter). bc_actions_search offers only the types List, Create, Modify, Delete, BoundAction
# and UnboundAction; there is no Get_ action to allow (checked 2026-12-27).
#
# Contract: decision JSON on stdout, exit 0; an allowed read prints nothing. Pure bash, python
# only for the work note.
# Telemetry: hook_event bc-guard <deny|ask|allow>
# <write-action|wrong-tool|range-claim|issue-note|unknown-tool> <inputChars>.
# Kill switch: ALDC_BC_GUARD_DISABLE=1. Self-test: tools/hooks/test_dispatchers.sh.

set -uo pipefail
[ "${ALDC_BC_GUARD_DISABLE:-}" = "1" ] && exit 0

INPUT="$(cat 2>/dev/null || true)"

field() {
  printf '%s' "$INPUT" | grep -oE "\"$1\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" | head -1 \
    | sed -E 's/^"[^"]+"[[:space:]]*:[[:space:]]*"//; s/"$//' || true
}

full="$(field tool_name)"
case "$full" in
  mcp__plugin_bc-dev_businesscentral__*) ;;
  *) exit 0 ;;
esac
name="${full#mcp__plugin_bc-dev_businesscentral__}"

tools="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." 2>/dev/null && pwd)"
hook_event() { :; }
. "$tools/metrics/hook_event.sh" >/dev/null 2>&1 || true
tin="${INPUT#*\"tool_input\"}"; [ "$tin" = "$INPUT" ] && tin=""

deny() {
  hook_event bc-guard deny "$2" "${#tin}" >/dev/null 2>&1 || true
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$1"
}

saved_note() {
  local py
  . "$tools/python/find-python.sh" 2>/dev/null || return 1
  py="$(aldc_python)"
  [ -n "$py" ] && printf '%s' "$INPUT" | "$py" "$tools/issue/note.py" check 2>/dev/null
}

case "$name" in
  bc_actions_search|bc_actions_describe|list_companies|list_environments|authenticate|complete_authentication)
    exit 0 ;;
  bc_actions_read|bc_actions_write|bc_actions_invoke)
    action="$(field ActionName | tr -cd 'A-Za-z0-9_')"
    case "$name:$action" in
      bc_actions_read:List_*|bc_actions_invoke:List_*) exit 0 ;;
      bc_actions_write:Create_ProductRangeClaim_*|bc_actions_invoke:Create_ProductRangeClaim_*)
        hook_event bc-guard ask range-claim "${#tin}" >/dev/null 2>&1 || true
        printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"%s"}}\n' \
          "bc-guard: questa chiamata assegna ID oggetto a un'app AppSource nel Business Central di DSC (produzione). Gli ID vengono assegnati subito e ogni chiamata ne assegna altri: approva una volta sola, e solo se prodotto, app, prefisso e numero di ID mostrati sono giusti. Un range assegnato per errore va liberato a mano da una persona nella pagina Product Ranges."
        exit 0 ;;
      bc_actions_write:Create_IssueNoteRequest_PAG75123|bc_actions_invoke:Create_IssueNoteRequest_PAG75123)
        if ! to_approve="$(saved_note)"; then
          deny "bc-guard: questa non è una nota salvata su questo PC, o i suoi parametri sono cambiati. Salvala con tools/issue/note.py save e manda la riga che stampa così com'è, senza aggiungere altro (bc-dev:skill-bc-issue §5)." issue-note
        elif [ -n "$to_approve" ]; then
          hook_event bc-guard ask issue-note "${#tin}" >/dev/null 2>&1 || true
          printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":%s}}\n' "$to_approve"
        else
          hook_event bc-guard allow issue-note "${#tin}" >/dev/null 2>&1 || true
          printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"allow","permissionDecisionReason":"%s"}}\n' \
            "bc-guard: nota di lavoro sulla Issue di questa sessione, salvata su questo PC."
        fi
        exit 0 ;;
      bc_actions_write:List_*|bc_actions_read:Create_ProductRangeClaim_*|bc_actions_read:Create_IssueNoteRequest_PAG75123)
        deny "bc-guard: tool sbagliato per l'azione '$action'. Le azioni List_ passano da bc_actions_read; Create_ProductRangeClaim, che chiede conferma all'utente, e la nota di lavoro Create_IssueNoteRequest passano da bc_actions_write. Ripeti la chiamata con il tool giusto." wrong-tool
        exit 0 ;;
    esac
    deny "bc-guard: bc-dev legge il Business Central di DSC, non ci scrive mai. L'azione '${action:-sconosciuta}' non è un'azione List_, quindi è bloccata (due sole eccezioni: Create_ProductRangeClaim, che chiede conferma all'utente, e la nota di lavoro sulla Issue, bc-dev:skill-bc-issue §5). Questa connessione è la società di produzione di DSC: Issue, Task e righe timesheet le crea una persona in Business Central, o il plugin dsc-timesheet per le righe timesheet; un range prodotto lo libera una persona nella pagina Product Ranges. Di' all'utente cosa avresti scritto e lascia che lo faccia lui o lei. Non riprovare." write-action
    exit 0 ;;
  *)
    deny "bc-guard: il tool '$(printf '%s' "$name" | tr -cd 'A-Za-z0-9_')' non è tra quelli che bc-dev usa sul Business Central di DSC. Ammessi: bc_actions_search, bc_actions_describe, bc_actions_read con un'azione List_ e bc_actions_write con Create_ProductRangeClaim, che chiede conferma all'utente, o con la nota di lavoro sulla Issue (sui server non ancora aggiornati bc_actions_invoke, con le stesse regole). Non riprovare." unknown-tool
    exit 0 ;;
esac
