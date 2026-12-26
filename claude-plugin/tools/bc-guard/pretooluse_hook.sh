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
# enforced here:
#
#   bc_actions_search / bc_actions_describe / list_companies / list_environments -> allowed
#   bc_actions_read with an ActionName starting with List_                        -> allowed
#   bc_actions_write Create_ProductRangeClaim_*                                   -> "ask"
#   bc_actions_invoke with an ActionName starting with List_                      -> allowed
#   bc_actions_invoke Create_ProductRangeClaim_*                                  -> "ask"
#   these three with any other ActionName (Create_, Modify_, Delete_, bound and unbound
#   actions, List_ on bc_actions_write) or without a readable ActionName         -> denied
#   any other tool of the server                                                 -> denied
#
# The server split bc_actions_invoke into bc_actions_read (List actions only) and
# bc_actions_write (every other action), with the same parameters (schemas checked 2026-12-27).
# bc_actions_invoke is what servers not yet updated still have.
#
# The one write: claiming the object ID range of an AppSource app (skill-app-id-range). It
# assigns IDs at once and is not idempotent, so a person confirms every call - "ask" prompts
# also in auto and bypass modes. Releasing a range (MarkAsFree_) stays denied.
#
# Writing timesheet lines is dsc-timesheet's job, on its own connection; creating Issues and
# Tasks is a human step in Business Central.
#
# Read-only actions on this server are all List_ (pages and queries; one record is a List_ with
# a filter). bc_actions_search offers only the types List, Create, Modify, Delete, BoundAction
# and UnboundAction; there is no Get_ action to allow (checked 2026-12-27).
#
# Contract: decision JSON on stdout, exit 0; an allowed call prints nothing. Pure bash.
# Telemetry: hook_event bc-guard <deny|ask> <write-action|wrong-tool|range-claim|unknown-tool>
# <inputChars>.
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

hook_event() { :; }
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)/../metrics/hook_event.sh" >/dev/null 2>&1 || true
tin="${INPUT#*\"tool_input\"}"; [ "$tin" = "$INPUT" ] && tin=""

deny() {
  hook_event bc-guard deny "$2" "${#tin}" >/dev/null 2>&1 || true
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$1"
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
      bc_actions_write:List_*|bc_actions_read:Create_ProductRangeClaim_*)
        deny "bc-guard: tool sbagliato per l'azione '$action'. Le azioni List_ passano da bc_actions_read; Create_ProductRangeClaim passa da bc_actions_write, che chiede conferma all'utente. Ripeti la chiamata con il tool giusto." wrong-tool
        exit 0 ;;
    esac
    deny "bc-guard: bc-dev legge il Business Central di DSC, non ci scrive mai. L'azione '${action:-sconosciuta}' non è un'azione List_, quindi è bloccata (unica eccezione Create_ProductRangeClaim, che chiede conferma all'utente). Questa connessione è la società di produzione di DSC: Issue, Task e righe timesheet le crea una persona in Business Central, o il plugin dsc-timesheet per le righe timesheet; un range prodotto lo libera una persona nella pagina Product Ranges. Di' all'utente cosa avresti scritto e lascia che lo faccia lui o lei. Non riprovare." write-action
    exit 0 ;;
  *)
    deny "bc-guard: il tool '$(printf '%s' "$name" | tr -cd 'A-Za-z0-9_')' non è tra quelli che bc-dev usa sul Business Central di DSC. Ammessi: bc_actions_search, bc_actions_describe, bc_actions_read con un'azione List_ e bc_actions_write con Create_ProductRangeClaim, che chiede conferma all'utente (sui server non ancora aggiornati bc_actions_invoke, con le stesse regole). Non riprovare." unknown-tool
    exit 0 ;;
esac
