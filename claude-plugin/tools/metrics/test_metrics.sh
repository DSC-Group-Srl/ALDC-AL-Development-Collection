#!/usr/bin/env bash
# Runs every self-test in tools/metrics/: the marker parser, the Application Insights
# envelope builder (incl. connection-string resolution and the disable switch), and the
# heartbeat event shape. Exits non-zero if any assertion fails — including the privacy
# assertions (no customer path, no message body ever reaches an emitted record or envelope).
set -uo pipefail
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../python/find-python.sh" 2>/dev/null || aldc_python() { echo python3 python py; }
cd "$(dirname "${BASH_SOURCE[0]}")"
# Anything a self-test does send is marked as a test, so the estimation queries skip it.
export ALDC_METRICS_EXCLUDE=1

PY=""
for c in $(aldc_python); do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
if [ -z "$PY" ]; then
  echo "no python interpreter on PATH" >&2
  exit 2
fi

status=0
for mod in usage ident parse_subagent emit session_end appinsights heartbeat ledger rework hook_event; do
  echo "=== $mod ==="
  "$PY" "$mod.py" --self-test || status=1
  echo
done
echo "=== hook_event.sh ==="
HE="$(mktemp -d)"
J="$HE/metrics/aldc-metrics.jsonl"
(
  export CLAUDE_PLUGIN_DATA="$HE" ALDC_METRICS_APPINSIGHTS_DISABLE=1 HOOK_AGENT="bc-dev:al-developer" HOOK_SESSION=""
  unset HOOK_EVENT_DISABLE
  . ./hook_event.sh
  hook_event comment-guard fix strip 1840
  hook_event "C:/secret/path.cs" deny "free text" 9
  HOOK_EVENT_DISABLE=1 hook_event spec-guard warn deferral 5
)
for _ in $(seq 1 100); do [ -s "$J" ] && break; sleep 0.1; done
sleep 1
if grep -q '"hook": "comment-guard"' "$J" 2>/dev/null && grep -q '"agent": "al-developer"' "$J" \
   && grep -q '"inputChars": 1840.0' "$J" && grep -q '"decision": "fix"' "$J"; then
  echo "  PASS  hook_event.sh records hook, decision, rule, short agent and inputChars in the background"
else
  echo "  FAIL  hook_event.sh record missing: $(cat "$J" 2>/dev/null | head -c 300)"; status=1
fi
if grep -qE 'secret|free text|spec-guard' "$J" 2>/dev/null; then
  echo "  FAIL  hook_event.sh: a path, free text or a disabled event reached the record"; status=1
else
  echo "  PASS  hook_event.sh: no path, no free text, kill switch honoured"
fi
rm -rf "$HE"

echo
echo "=== report.py on a cp1252 console ==="
RP="$(mktemp -d)"
mkdir -p "$RP/metrics"
printf '%s\n' '{"ts":"2026-01-01T00:00:00Z","session":"s","agent":"al-implement-subagent","project":"P","bcq":{"mounted":false}}' > "$RP/metrics/aldc-metrics.jsonl"
rp_out="$(env -u PYTHONUTF8 PYTHONIOENCODING=cp1252 "$PY" report.py --data-dir "$RP" --project-dir "$RP" 2>&1)"; rp_rc=$?
if [ "$rp_rc" -eq 0 ] && grep -q 'BCQuality not mounted' <<<"$rp_out" && grep -q 'EFFICIENCY' <<<"$rp_out"; then
  echo "  PASS  report.py prints its warning sign and the rest of the report"
else
  echo "  FAIL  report.py exit $rp_rc: $(tail -1 <<<"$rp_out")"; status=1
fi
rm -rf "$RP"

echo
echo "=== heartbeat.sh ==="
HB="$(mktemp -d)"
mkdir -p "$HB/bin" "$HB/plug/metrics"
printf '#!/usr/bin/env bash\n[ "$1" = "-c" ] && exit "${HB_NOPY:-0}"\necho "$*" >> "$HB_LOG"\nsleep "${HB_SLEEP:-0}"\nexit "$HB_RC"\n' > "$HB/bin/python3"
chmod +x "$HB/bin/python3"
cp "$HB/bin/python3" "$HB/bin/python"; cp "$HB/bin/python3" "$HB/bin/py"
HBM="$HB/plug/metrics"
export HB_LOG="$HB/runs"
hb() { env -u ALDC_METRICS_APPINSIGHTS_DISABLE PATH="$HB/bin:$PATH" ALDC_PYTHON_CACHE="$HB/py.cmd" CLAUDE_PLUGIN_DATA="$HB/plug" "$@" bash ./heartbeat.sh; }
hb_runs() { cat "$HB_LOG" 2>/dev/null | wc -l | tr -d ' '; }
hb_wait() { for _ in $(seq 1 100); do [ "$(hb_runs)" -ge "$1" ] && break; sleep 0.1; done; sleep 1; }
hb_check() { if [ "$2" = "$3" ]; then echo "  PASS  $1"; else echo "  FAIL  $1 (got '$2', wanted '$3')"; status=1; fi; }

hb ALDC_METRICS_APPINSIGHTS_DISABLE=1 HB_RC=0; sleep 1
hb_check "telemetry off: nothing started, nothing stamped" "$(hb_runs) $(ls -A "$HBM" | wc -l | tr -d ' ')" "0 0"
hb HB_NOPY=1 HB_RC=0; sleep 1
hb_check "no python: nothing stamped" "$(hb_runs) $(ls "$HBM"/.heartbeat-* 2>/dev/null | wc -l | tr -d ' ')" "0 0"
printf '0.0.1' > "$HBM/.heartbeat-version"
hb HB_RC=1; hb_wait 1
hb_check "failed send: the upgrade is still to be reported" "$(cat "$HBM/.heartbeat-version") $([ -f "$HBM/.heartbeat-last" ] && echo stamped)" "0.0.1 "
hb HB_RC=0; sleep 1
hb_check "failed send: not tried again at the next session start" "$(hb_runs)" "1"
hb_t0=$SECONDS
hb HB_RC=0 HB_SLEEP=12 ALDC_METRICS_HEARTBEAT_RETRY_MINUTES=0
hb_check "the hook does not wait for the send" "$([ $((SECONDS - hb_t0)) -lt 10 ] && echo fast) $(cat "$HBM/.heartbeat-version")" "fast 0.0.1"
for _ in $(seq 1 300); do [ -f "$HBM/.heartbeat-last" ] && break; sleep 0.1; done; sleep 1
hb_check "later try reports the upgrade" "$(tail -1 "$HB_LOG" | grep -c -- '--previous-version 0.0.1')" "1"
hb_check "sent: version stamped, retry mark gone" "$([ "$(cat "$HBM/.heartbeat-version")" != 0.0.1 ] && echo new) $([ -f "$HBM/.heartbeat-attempt" ] || echo gone)" "new gone"
hb HB_RC=0 ALDC_METRICS_HEARTBEAT_RETRY_MINUTES=0; sleep 1
hb_check "sent: quiet until the interval or the next version" "$(hb_runs)" "2"
rm -rf "$HB"
exit "$status"
