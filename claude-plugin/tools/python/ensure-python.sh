#!/usr/bin/env bash
#
# Python bootstrap hook — ensures a python interpreter (python3, python, or the
# Windows `py` launcher) is on PATH, so tools/metrics/*.sh (heartbeat, subagent
# capture, /bc-dev:al-metrics reporting) have something to run their .py scripts
# with. BCQuality itself (tools/bcquality/precondition_hook.sh) has no python
# dependency — this is purely about the metrics/telemetry pipeline. Those
# scripts already silent-degrade (skip with a note) when no interpreter is
# found — this hook exists to make that skip rare instead of the default, by
# installing python where it can, and to give the human a clear, specific
# nudge where it can't.
#
# A cached interpreter name that is on PATH but does not run (a Microsoft Store stub cached by an
# older find-python.sh) is dropped first through aldc_python_recheck, so the lookup below picks a
# working one; one python start per session.
#
# Run on SessionStart by tools/hooks/sessionstart.sh (hooks/hooks.json). Emits the Copilot hook output
# contract on stdout, same shape as tools/al-cli/ensure-al-tool.sh and
# tools/nodejs/ensure-npx.sh.
set -euo pipefail
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../python/find-python.sh" 2>/dev/null || {
  aldc_python() { echo python3 python py; }
  aldc_python_recheck() { :; }
}
aldc_python_recheck || true

EVENT="${1:-SessionStart}"

emit() {
  # JSON-escape the message: backslashes, double quotes, CR/LF/TAB.
  # Windows paths interpolated into the text (CLAUDE_PLUGIN_ROOT, analyzer
  # folders) are why this cannot be a bare printf -- a C:\Users\... path
  # emits an invalid \U escape and the harness rejects the whole payload.
  # The backslash and quote literals are built with printf octal escapes so
  # this function contains no raw backslash that an editor or generator can
  # silently halve -- that halving is exactly how the original bug survived.
  local esc bs dq
  bs=$(printf '\134')   # backslash
  dq=$(printf '\042')   # double quote
  esc="$1"
  # NOTE: BOTH pattern and replacement MUST be quoted -- an unquoted $bs is
  # read as the pattern escape character (matches nothing), and an unquoted
  # replacement collapses $bs$bs back to a single backslash.
  esc="${esc//"$bs"/"$bs$bs"}"
  esc="${esc//"$dq"/"$bs$dq"}"
  esc="${esc//$'\r'/}"
  esc="${esc//$'\n'/${bs}n}"
  esc="${esc//$'\t'/${bs}t}"
  printf '{"hookSpecificOutput":{"hookEventName":"%s","additionalContext":"%s"}}\n' "$EVENT" "$esc"
}

for c in $(aldc_python); do
  if command -v "$c" >/dev/null 2>&1; then
    exit 0
  fi
done

# No interpreter at all - try to install one via whatever non-interactive
# package manager is already on this machine. Deliberately skip anything that
# could hang on a prompt (no sudo without -n, no piping a remote installer
# script into bash).
install_msg=""
if command -v winget >/dev/null 2>&1; then
  if winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements >/dev/null 2>&1; then
    install_msg="installed via 'winget install Python.Python.3.12'"
  fi
elif command -v brew >/dev/null 2>&1; then
  if brew install python3 >/dev/null 2>&1; then
    install_msg="installed via 'brew install python3'"
  fi
elif command -v apt-get >/dev/null 2>&1; then
  if sudo -n apt-get update >/dev/null 2>&1 && sudo -n apt-get install -y python3 >/dev/null 2>&1; then
    install_msg="installed via 'apt-get install -y python3'"
  fi
fi

if [ -n "$install_msg" ]; then
  emit "Python was missing entirely and has been $install_msg. The ALDC metrics pipeline (heartbeat, SubagentStop capture, /bc-dev:al-metrics) falls back to a degraded no-op without it - restart this session so the refreshed PATH takes effect."
else
  emit "No python interpreter (python3/python/py) is on PATH and it could not be auto-installed (no winget/brew found, or apt requires passwordless sudo which is not configured here). This is non-fatal - everything under tools/metrics/ (heartbeat, SubagentStop capture, /bc-dev:al-metrics) already silently skips its python-backed work without it - but tell the user metrics and the version heartbeat are not being recorded until Python 3 is installed from https://python.org or their platform's package manager."
fi
