#!/usr/bin/env bash
# Self-test for the BCQuality hook's lock (precondition_hook.sh and, where a PowerShell is
# available, precondition_hook.ps1 under pwsh and Windows PowerShell 5.1): an abandoned lock is
# taken over by exactly one session, a sync in progress is left alone. Everything happens in a
# temp folder with a space in its name ($BCQUALITY_HOME); git is a stub, nothing is downloaded. Non-zero on any failure.
set -u
export ALDC_METRICS_EXCLUDE=1 ALDC_METRICS_APPINSIGHTS_DISABLE=1
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
native() { cygpath -m "$1" 2>/dev/null || printf '%s' "$1"; }
FAIL=0
PY=""; for c in python3 python py; do "$c" -c 'pass' >/dev/null 2>&1 && { PY="$c"; break; }; done
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) SEP='\\' ;; *) SEP=/ ;; esac
ok()  { echo "ok   $1"; }
bad() { echo "FAIL $1"; FAIL=1; }

mkdir -p "$T/bin" "$T/ws" "$T/home"
echo '{}' > "$T/ws/app.json"
cat > "$T/bin/git" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  *" fetch "*) echo fetch >> "$GIT_STUB_LOG"; sleep "${GIT_STUB_SLEEP:-0}" ;;
  *" checkout "*) mkdir -p "$2/skills"; echo x > "$2/skills/entry.md" ;;
esac
exit 0
STUB
printf '@bash "%%~dp0git" %%*\r\n' > "$T/bin/git.cmd"
chmod +x "$T/bin/git"
export PATH="$T/bin:$PATH" HOME="$T/home"

case_env() {
  N="$T/a $1"; mkdir -p "$N"
  export BCQUALITY_HOME="$(native "$N")/bcq" GIT_STUB_LOG="$(native "$N")/git.log" GIT_STUB_SLEEP="${2:-0}"
  LOCK="$N/bcq.lock"; : > "$N/git.log"
}
hook() { ( cd "$T/ws" && "${RUN[@]}" SessionStart 2>/dev/null </dev/null ); }
started() { grep -c 'just started' "$1"; }
fetches() { grep -c fetch "$N/git.log"; }
settle() { local i; for i in $(seq 1 150); do [ -d "$LOCK" ] || return 0; sleep 0.2; done; return 1; }
age_lock() { mkdir -p "$LOCK"; touch -d "$1" "$LOCK"; }

suite() {
  local tag="$1" i
  case_env "$tag-first"
  hook > "$N/out"
  [ "$(started "$N/out")" = 1 ] && settle && [ -f "$N/bcq/skills/entry.md" ] \
    && ok "$tag: first install runs and gives the lock back" || bad "$tag: first install: $(cut -c1-200 "$N/out")"

  if [ -n "$PY" ]; then
    "$PY" -c 'import json,sys; json.load(open(sys.argv[1], encoding="utf-8-sig", errors="replace"))' "$(native "$N/out")" 2>/dev/null \
      && ok "$tag: the output is valid JSON" || bad "$tag: invalid JSON: $(cut -c1-200 "$N/out")"
    ( export BCQUALITY_HOME="$(printf '%s' "$BCQUALITY_HOME" | tr '/' "$SEP")"; hook ) > "$N/out2"
    "$PY" -c 'import json,sys; json.load(open(sys.argv[1], encoding="utf-8-sig", errors="replace"))' "$(native "$N/out2")" 2>/dev/null \
      && ok "$tag: valid JSON with a Windows path too" || bad "$tag: invalid JSON: $(cut -c1-200 "$N/out2")"
  fi

  case_env "$tag-busy"; age_lock '10 minutes ago'
  hook > "$N/out"
  [ "$(started "$N/out")" = 0 ] && [ -d "$LOCK" ] && [ "$(fetches)" = 0 ] \
    && ok "$tag: a sync in progress is left alone" || bad "$tag: a sync in progress was disturbed"

  case_env "$tag-dead" 3; age_lock '2 hours ago'
  for i in 1 2 3 4; do hook > "$N/out$i" & done; wait
  [ "$(cat "$N"/out? | grep -c 'just started')" = 1 ] \
    && ok "$tag: an abandoned lock is taken over by exactly one of four sessions" \
    || bad "$tag: takeovers: $(cat "$N"/out? | grep -c 'just started')"
  settle && [ "$(fetches)" = 1 ] && [ -f "$N/bcq/skills/entry.md" ] \
    && ok "$tag: installed after the takeover, lock given back" || bad "$tag: after the takeover: fetches $(fetches), lock $(ls -d "$LOCK" 2>/dev/null)"
  [ -z "$(ls -d "$N"/bcq.lock.* 2>/dev/null)" ] \
    && ok "$tag: no takeover marker left" || bad "$tag: left behind: $(ls -d "$N"/bcq.lock.*)"

  case_env "$tag-late" 4
  hook > "$N/out"
  for i in $(seq 1 100); do [ "$(fetches)" = 1 ] && break; sleep 0.1; done
  touch -d '10 minutes ago' "$LOCK"
  sleep 6
  [ -d "$LOCK" ] && ok "$tag: a sync that lost its lock does not remove the next owner's" || bad "$tag: the late sync removed somebody else's lock"
}

RUN=(bash "$HERE/precondition_hook.sh"); suite sh
for ps in pwsh powershell; do
  command -v "$ps" >/dev/null 2>&1 && "$ps" -NoProfile -Command 'exit 0' >/dev/null 2>&1 || { echo "skip $ps not available"; continue; }
  RUN=("$ps" -NoProfile -ExecutionPolicy Bypass -File "$(native "$HERE")/precondition_hook.ps1"); suite "$ps"
done
exit $FAIL
