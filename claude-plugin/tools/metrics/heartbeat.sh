#!/usr/bin/env bash
#
# ALDC metrics — plugin version heartbeat.
#
# Sends a lightweight "AldcHeartbeat" event to Application Insights whenever this machine's
# bc-dev version changes (an upgrade, reported immediately) or otherwise at most once every
# $ALDC_METRICS_HEARTBEAT_INTERVAL_HOURS (default 24h, so a machine that never upgrades still
# shows up as alive on its current version). This is the answer to "what version do people
# actually have" — the four quality metrics need a review to run before they say anything,
# but everyone updates the plugin before everyone runs a review, so version rollout needs its
# own signal that fires on SessionStart, not on SubagentStop.
#
# NEVER BLOCKS: best-effort throughout, always exits 0. Sends nothing when no connection
# string is configured (env var or the shipped tools/metrics/appinsights.connection default)
# or python is unavailable — same silent-degrade discipline as the BCQuality hook.
#
# The send runs detached, so the session start never waits for the network. The two stamps are
# written only after a send that was accepted: a failed one, or a machine without python, leaves
# the upgrade still to be reported. .heartbeat-attempt (version and time of the last try) holds
# the next try of the same version back for $ALDC_METRICS_HEARTBEAT_RETRY_MINUTES (default 60);
# a successful send removes it. With $ALDC_METRICS_APPINSIGHTS_DISABLE on, nothing is started and
# nothing is stamped: the version is reported at the first session after it is switched back on.
#
# Run on SessionStart by tools/hooks/sessionstart.sh, alongside the BCQuality and rules hooks.

set -uo pipefail
case "${ALDC_METRICS_APPINSIGHTS_DISABLE:-}" in
  1|[Tt][Rr][Uu][Ee]|[Yy][Ee][Ss]|[Oo][Nn]) exit 0 ;;
esac
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../python/find-python.sh" 2>/dev/null || aldc_python() { echo python3 python py; }

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || echo .)"
plugin_root="$(cd "$script_dir/../.." 2>/dev/null && pwd || echo .)"
manifest="$plugin_root/.claude-plugin/plugin.json"
data_dir="${CLAUDE_PLUGIN_DATA:-${HOME:-${USERPROFILE:-.}}/.claude/aldc-plugin-data}/metrics"
time_stamp="$data_dir/.heartbeat-last"
version_stamp="$data_dir/.heartbeat-version"
attempt_stamp="$data_dir/.heartbeat-attempt"
retry_min="${ALDC_METRICS_HEARTBEAT_RETRY_MINUTES:-60}"
interval_h="${ALDC_METRICS_HEARTBEAT_INTERVAL_HOURS:-24}"

[ -f "$manifest" ] || exit 0

mkdir -p "$data_dir" 2>/dev/null || true

# Plain grep/sed, no jq dependency — same convention as bcquality.pin's parser.
current_version=$(grep -o '"version"[[:space:]]*:[[:space:]]*"[^"]*"' "$manifest" | head -1 | sed -E 's/.*"([^"]+)"[[:space:]]*$/\1/')
[ -z "$current_version" ] && exit 0

previous_version=$(cat "$version_stamp" 2>/dev/null || echo "")
now=$(date +%s 2>/dev/null || echo 0)
last=$(cat "$time_stamp" 2>/dev/null || echo 0)
age_h=$(( (now - last) / 3600 ))

# Due either because the version changed (report the upgrade now, don't wait for the next
# window) or because the periodic interval elapsed (confirm this machine is still alive on
# its current version).
if [ "$current_version" = "$previous_version" ] && [ "$age_h" -lt "$interval_h" ]; then
  exit 0
fi

tried_version=""; tried_at=0
[ -r "$attempt_stamp" ] && read -r tried_version tried_at < "$attempt_stamp" 2>/dev/null
case "$tried_at" in ''|*[!0-9]*) tried_at=0 ;; esac
if [ "$tried_version" = "$current_version" ] && [ $(( (now - tried_at) / 60 )) -lt "$retry_min" ]; then
  exit 0
fi

PY=""
for c in $(aldc_python); do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
[ -z "$PY" ] && exit 0

printf '%s %s\n' "$current_version" "$now" > "$attempt_stamp" 2>/dev/null || exit 0
( nohup bash -c '"$0" "$1/heartbeat.py" --version "$2" --previous-version "$3" >/dev/null 2>>"$4/capture.log" || exit 0
    printf "%s" "$2" > "$4/.heartbeat-version"
    date +%s > "$4/.heartbeat-last"
    rm -f "$4/.heartbeat-attempt"' \
    "$PY" "$script_dir" "$current_version" "$previous_version" "$data_dir" >/dev/null 2>&1 & ) >/dev/null 2>&1
exit 0
