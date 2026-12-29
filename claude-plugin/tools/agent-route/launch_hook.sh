#!/usr/bin/env bash
#
# PreToolUse fixer on Task/Agent: a generic agent asked to change AL code is launched as
# al-developer instead (rules and self-test in agent_route.py). Routed here by
# tools/hooks/pretooluse.sh, before issue/run_guard.sh, so the rewritten launch gets the same
# spec and Issue checks as any al-developer launch.
#
# It never denies. No python, no AL workspace, or any doubt -> silent; main-thread-guard then
# stops the generic agent at its first .al edit.
# Telemetry: hook_event main-thread-guard fix generic-to-developer <inputChars>.
# Kill switch: ALDC_AGENT_ROUTE_DISABLE=1. Self-test: python tools/agent-route/agent_route.py
# --self-test, and tools/hooks/test_dispatchers.sh.
set -uo pipefail
[ "${ALDC_AGENT_ROUTE_DISABLE:-}" = "1" ] && exit 0

INPUT="$(cat 2>/dev/null || true)"
sub="$(printf '%s' "$INPUT" | grep -oE '"subagent_type"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 \
  | sed -E 's/^"[^"]+"[[:space:]]*:[[:space:]]*"//; s/"$//' || true)"
case "${sub,,}" in
  ""|general-purpose|claude) ;;
  *) exit 0 ;;
esac
if [ ! -f "app.json" ] && ! find . -maxdepth 2 -iname "app.json" -print -quit 2>/dev/null | grep -q .; then
  exit 0
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$here/../python/find-python.sh" 2>/dev/null || aldc_python() { echo python3 python py; }
hook_event() { :; }
. "$here/../metrics/hook_event.sh" >/dev/null 2>&1 || true
for c in $(aldc_python); do
  command -v "$c" >/dev/null 2>&1 || continue
  out="$(printf '%s' "$INPUT" | "$c" "$here/agent_route.py" 2>/dev/null)" || continue
  [ -n "$out" ] || exit 0
  hook_event main-thread-guard fix generic-to-developer "${#INPUT}" >/dev/null 2>&1 || true
  printf '%s\n' "$out"
  exit 0
done
exit 0
