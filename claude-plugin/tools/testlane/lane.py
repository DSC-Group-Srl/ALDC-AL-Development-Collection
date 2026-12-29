#!/usr/bin/env python3
"""ALDC test lane — one shared BC test environment, used by one run at a time.

Most DSC jobs have exactly one environment that can run unit tests. Parallel work packages,
a second Claude session, or a colleague's agent on the same machine must not publish over
each other's apps mid-run, so every publish+test sequence goes through this lane:

    lane.py configs  <project-dir>                     list usable launch.json configurations,
                                                       each with its env's current lock state
    lane.py prepare  <project-dir> <config-name>       write a single-config scratch project
    lane.py acquire  <env-key> [--wait 900]            take the lock (blocks up to --wait s),
                                                       prints the owner `token`
    lane.py release  <env-key> [--token T] [--force]   give it back (idempotent)
    lane.py refresh  <env-key> [--token T]             "still working" (long work outside the lane)
    lane.py status   <env-key>                         who holds it, last sign of life
    lane.py publish  <scratch-dir> <app-file> [--token T]        al publishapp, classified result
    lane.py run      <scratch-dir> <codeunit-id>... [--token T]  al runtests per codeunit, parsed totals

WHY A SCRATCH PROJECT: the AL CLI (18.x) lower-cases every option it receives, so
`--environmentType Sandbox` never binds; `--project <dir>` is the only reliable way to
target an environment, and it reads the FIRST configuration in that dir's
.vscode/launch.json. `prepare` writes a scratch dir holding only the chosen configuration.

THE LOCK is a directory (mkdir is atomic on every filesystem we run on — same pattern as
tools/bcquality/precondition_hook.sh) under ~/.claude/aldc-testlane/ (override:
$ALDC_LANE_LOCK_ROOT), keyed by a hash of the environment identity (server+instance or
environmentName, plus tenant), so two projects pointing at the same environment share one
lock. Two developers on DIFFERENT machines are not covered.

Every change of a lock (take, steal, refresh, release) happens under an OS file lock on
<env-key>.guard, which the OS drops when a process dies: two waiters cannot both steal a stale
lock, and nobody can delete a lock that was just taken.

THE OWNER is the `token` that acquire prints; it lives in the lock's owner.json. Without
--token the caller is recognised by its session (CLAUDE_CODE_SESSION_ID), so the plain
`release <env-key>` keeps working. Parallel agents of ONE session share that id: as soon as a
second one asks for a lock its own session holds, the lock is marked `contested` and only the
token identifies the owner. Somebody else's lock is never released without --force, which is
for a human decision.

STALE: owner.json's `since` is the last sign of life (`acquiredAt` is when the lock was taken).
publish and run renew it every $ALDC_LANE_BEAT_S seconds (default 60) while `al` works, so only
a holder that has done nothing for --stale seconds (default 1800) is recovered.

Every command prints one JSON object on stdout and exits 0 unless the arguments are wrong,
so agents parse results instead of scraping logs. Timings are emitted as AldcLane metrics.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

LOCK_ROOT = (os.environ.get("ALDC_LANE_LOCK_ROOT")
             or os.path.join(os.path.expanduser("~"), ".claude", "aldc-testlane"))
BEAT_S = float(os.environ.get("ALDC_LANE_BEAT_S") or 60)
STALE_S = 1800  # a holder older than this is presumed dead (acquire --stale default)
HERE = os.path.dirname(os.path.abspath(__file__))


def out(obj: dict) -> int:
    print(json.dumps(obj, ensure_ascii=False))
    return 0


def _strip_jsonc(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(^|[^:\"])//[^\n]*", r"\1", text)
    return re.sub(r",(\s*[}\]])", r"\1", text)


def load_configs(project: str) -> list[dict]:
    p = os.path.join(project, ".vscode", "launch.json")
    try:
        with open(p, encoding="utf-8-sig") as fh:
            data = json.loads(_strip_jsonc(fh.read()))
    except (OSError, ValueError):
        return []
    return [c for c in data.get("configurations", []) if c.get("type") == "al"]


def env_type(c: dict) -> str:
    t = str(c.get("environmentType", "")).strip()
    if t:
        return t
    return "OnPrem" if c.get("server") else "Sandbox"


def env_key(c: dict) -> str:
    ident = "|".join(str(c.get(k, "")).lower() for k in
                     ("server", "serverInstance", "environmentName", "tenant"))
    return hashlib.sha256(ident.encode()).hexdigest()[:16]


def describe(c: dict) -> dict:
    t = env_type(c)
    where = (c.get("environmentName") or "") if t != "OnPrem" else \
        f"{c.get('server', '')}{c.get('serverInstance', '')}"
    return {"name": c.get("name", ""), "envType": t, "where": where, "envKey": env_key(c),
            "auth": c.get("authentication", "AAD" if t != "OnPrem" else "")}


def app_target(project: str) -> str:
    try:
        with open(os.path.join(project, "app.json"), encoding="utf-8-sig") as fh:
            return str(json.load(fh).get("target", "Cloud"))
    except (OSError, ValueError):
        return ""


def cmd_configs(project: str) -> int:
    cfgs = [describe(c) for c in load_configs(project)]
    target = app_target(project)
    for d in cfgs:
        # envKey is env_key(cfg), the same key prepare returns — so the lock is visible at pick time.
        d["lock"] = _lock_state(d["envKey"])
        # An OnPrem/Internal-targeted test app is rejected by a SaaS sandbox at publish time
        # ("destinazione di compilazione superiore a quella consentita") — flag it up front.
        d["compatible"] = not (target in ("OnPrem", "Internal") and d["envType"] != "OnPrem")
        if d["compatible"] and d["envType"] == "OnPrem":
            # A Docker config in launch.json says nothing about whether the container exists.
            d["reachable"] = reachable(next((c.get("server", "") for c in load_configs(project)
                                             if c.get("name") == d["name"]), ""))
    usable = [d["name"] for d in cfgs if d["compatible"] and d.get("reachable", True)]
    res = {"project": os.path.basename(os.path.abspath(project)), "appTarget": target,
           "configurations": cfgs, "usable": usable}
    dev = find_devenv(project)
    if dev:
        # AL-Go ships .AL-Go/localDevEnv.ps1 (Docker) and cloudDevEnv.ps1 (SaaS sandbox) in every
        # template repo. Always report them; `suggest` tells the caller to offer one now.
        dev["recommended"] = "local" if target in ("OnPrem", "Internal") or not dev.get("cloud") else \
            ("local" if dev.get("local") else "cloud")
        dev["suggest"] = not usable
        res["devEnv"] = dev
        if dev["suggest"]:
            emit_metric(["result=devenv-suggested"])
    return out(res)


def reachable(server: str, timeout: float = 4) -> bool:
    """Any HTTP answer (even 401/404) means a server is listening; only no answer is False."""
    if not server.startswith(("http://", "https://")) or os.environ.get("ALDC_LANE_NO_PROBE"):
        return True
    import urllib.error
    import urllib.request
    try:
        urllib.request.urlopen(server, timeout=timeout)
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def find_devenv(project: str) -> dict | None:
    """Walk up from the project to the repo root looking for AL-Go's dev-env scripts."""
    d = os.path.abspath(project)
    for _ in range(5):
        algo = os.path.join(d, ".AL-Go")
        if os.path.isdir(algo):
            found = {k: os.path.join(algo, f) for k, f in
                     (("local", "localDevEnv.ps1"), ("cloud", "cloudDevEnv.ps1"))
                     if os.path.isfile(os.path.join(algo, f))}
            return found or None
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


def cmd_prepare(project: str, name: str) -> int:
    cfg = next((c for c in load_configs(project) if c.get("name") == name), None)
    if not cfg:
        return out({"ok": False, "error": "configuration not found", "name": name})
    scratch = os.path.join(tempfile.gettempdir(), f"aldc-lane-{env_key(cfg)}")
    os.makedirs(os.path.join(scratch, ".vscode"), exist_ok=True)
    with open(os.path.join(scratch, ".vscode", "launch.json"), "w", encoding="utf-8") as fh:
        json.dump({"version": "0.2.0", "configurations": [cfg]}, fh, indent=2)
    shutil.copyfile(os.path.join(project, "app.json"), os.path.join(scratch, "app.json"))
    return out({"ok": True, "scratch": scratch, **describe(cfg)})


def _lock_dir(key: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{8,64}", key):
        raise SystemExit(out({"ok": False, "error": "bad env key"}) or 2)
    return os.path.join(LOCK_ROOT, f"{key}.lock")


def _session() -> str:
    return (os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID", ""))[:8]


def _owner(contested: bool) -> dict:
    now = time.time()
    return {"pid": os.getpid(), "session": _session(),
            "host": os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME", ""),
            "since": now, "acquiredAt": now, "token": uuid.uuid4().hex[:12], "contested": contested}


def _public(owner: dict) -> dict:
    """The owner as shown to others: never its token."""
    return {k: v for k, v in owner.items() if k != "token"}


@contextlib.contextmanager
def _guard(key: str, timeout: float = 30):
    """Exclusive access to the lock of `key` for a few milliseconds, across processes and threads."""
    os.makedirs(LOCK_ROOT, exist_ok=True)
    fd = os.open(os.path.join(LOCK_ROOT, f"{key}.guard"), os.O_RDWR | os.O_CREAT)
    try:
        if os.name == "nt":
            import msvcrt
            attempt = lambda: msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            unlock = lambda: msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            attempt = lambda: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            unlock = lambda: fcntl.flock(fd, fcntl.LOCK_UN)
        end = time.monotonic() + timeout
        while True:
            try:
                attempt()
                break
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.02)
        try:
            yield
        finally:
            unlock()
    finally:
        os.close(fd)


def _write_owner(d: str, owner: dict) -> None:
    """Atomic replace, repeated while a reader or an antivirus has the file open (Windows)."""
    tmp = os.path.join(d, "owner.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(owner, fh)
    for left in range(50, -1, -1):
        try:
            os.replace(tmp, os.path.join(d, "owner.json"))
            return
        except PermissionError:
            if not left:
                raise
            time.sleep(0.02)


def _remove_lock(d: str) -> bool:
    for _ in range(50):
        shutil.rmtree(d, ignore_errors=True)
        if not os.path.isdir(d):
            return True
        time.sleep(0.02)
    return False


def _take(key: str, stale: float, contested: bool = False) -> tuple[dict | None, dict, bool]:
    """One attempt: (my owner record or None, the previous/current holder, was it stale)."""
    d = _lock_dir(key)
    with _guard(key):
        holder, recovered = {}, False
        try:
            os.mkdir(d)
        except FileExistsError:
            holder = _read_owner(d)
            same = bool(_session()) and holder.get("session") == _session()
            contested = contested or same
            age = _age(d)
            if age is None or age <= stale:
                if same and holder.get("token") and not holder.get("contested"):
                    _write_owner(d, {**holder, "contested": True})
                return None, holder, False
            recovered = True
        mine = _owner(contested)
        _write_owner(d, mine)
        return mine, holder, recovered


def _standing(owner: dict, token: str) -> str:
    """Is the lock of this caller? mine / other / ambiguous (two agents of one session)."""
    if token:
        return "mine" if token == owner.get("token") else "other"
    if not _session() or owner.get("session") != _session():
        return "other"
    return "ambiguous" if owner.get("contested") else "mine"


def _touch(key: str, token: str) -> tuple[str, dict]:
    """Renew the lock if it belongs to this caller: (free / mine / other / ambiguous, owner)."""
    d = _lock_dir(key)
    with _guard(key):
        if not os.path.isdir(d):
            return "free", {}
        owner = _read_owner(d)
        state = _standing(owner, token)
        if state == "mine":
            _write_owner(d, {**owner, "since": time.time()})
        return state, owner


STANDING_HINTS = {
    "free": "Nobody holds the lane, so your lock is gone (stale or released) and what is installed may have "
            "changed: `acquire` again and repeat the cycle from the first publish.",
    "other": "The lane belongs to another run. `acquire <envKey> --wait 900` queues behind it. If you hold the "
             "lane, pass --token <the token your acquire printed>.",
    "ambiguous": "Two agents of this session want this lane, so the session no longer says which one holds it: pass "
                 "--token <the token your acquire printed>. No token = your acquire did not get the lane.",
}


def cmd_acquire(key: str, wait: float, stale: float) -> int:
    t0 = time.time()
    contested = False
    while True:
        mine, holder, recovered = _take(key, stale, contested)
        waited = round(time.time() - t0, 1)
        if mine:
            emit_metric(["result=acquired", f"lockWaitS={waited}", f"staleRecovered={int(recovered)}"])
            return out({"ok": True, "acquired": True, "token": mine["token"], "waitedS": waited,
                        "staleRecovered": int(recovered)})
        same = bool(_session()) and holder.get("session") == _session()
        contested = contested or same
        if time.time() - t0 >= wait:
            emit_metric(["result=lock-timeout", f"lockWaitS={waited}"])
            return out({"ok": False, "acquired": False, "waitedS": waited, "holder": _public(holder),
                        "sameSession": same})
        time.sleep(min(5, max(0.05, wait - (time.time() - t0))))


def _age(d: str) -> float | None:
    o = _read_owner(d)
    if o and isinstance(o.get("since"), (int, float)):
        return time.time() - o["since"]
    try:
        return time.time() - os.path.getmtime(d)
    except OSError:
        return None


def _read_owner(d: str) -> dict:
    try:
        with open(os.path.join(d, "owner.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def cmd_release(key: str, token: str = "", force: bool = False) -> int:
    d = _lock_dir(key)
    with _guard(key):
        if not os.path.isdir(d):
            return out({"ok": True, "released": False})
        owner = _read_owner(d)
        state = "mine" if force else _standing(owner, token)
        if state != "mine":
            return out({"ok": False, "released": False,
                        "error": "token-needed" if state == "ambiguous" else "not-owner",
                        "holder": _public(owner),
                        "hint": STANDING_HINTS[state] + " --force releases it anyway: only when the user decides so."})
        gone = _remove_lock(d)
    res = {"ok": gone, "released": gone}
    if force:
        res.update(forced=True, holder=_public(owner))
    return out(res)


def cmd_refresh(key: str, token: str = "") -> int:
    state, owner = _touch(key, token)
    if state == "mine":
        return out({"ok": True, "refreshed": True})
    return out({"ok": False, "refreshed": False, "holder": _public(owner), "hint": STANDING_HINTS[state]})


class Lane:
    """Keeps the caller's lock alive while `al` works against the scratch project's environment.

    `refusal` is set when the lane belongs to somebody else: nothing may run. With a free lane and
    no token the lock is taken for this one command and given back (`borrowed`). `lost` turns True
    if the lock stops being ours half way (released with --force, or stolen after a suspend).
    """

    def __init__(self, scratch: str, token: str):
        cfgs = load_configs(scratch)
        self.key = env_key(cfgs[0]) if cfgs else ""
        self.token = token
        self.refusal: dict | None = None
        self.borrowed = self.lost = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._beat, daemon=True)

    def __enter__(self) -> "Lane":
        if not self.key:
            return self
        state, owner = _touch(self.key, self.token)
        if state == "free" and not self.token:
            mine, owner, _ = _take(self.key, STALE_S)
            state = "mine" if mine else "other"
            self.borrowed = bool(mine)
            owner = mine or owner
        if state != "mine":
            self.refusal = {"ok": False, "result": "lane-not-held", "holder": _public(owner),
                            "hint": STANDING_HINTS[state]}
            emit_metric(["result=lane-not-held"])
            return self
        self.token = owner.get("token", "")
        self._thread.start()
        return self

    def _beat(self) -> None:
        while not self._stop.wait(BEAT_S):
            try:
                if _touch(self.key, self.token)[0] != "mine":
                    self.lost = True
                    return
            except OSError:
                continue

    def __exit__(self, *exc) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join()
        if self.borrowed:
            with open(os.devnull, "w", encoding="utf-8") as null, contextlib.redirect_stdout(null):
                cmd_release(self.key, self.token)

    def report(self, payload: dict) -> dict:
        if self.borrowed:
            payload["borrowedLane"] = True
        if self.lost:
            payload.update(ok=False, laneLost=True, hint="The lock was taken away while this command was working, so "
                           "another run may have changed the environment: do not trust this result. " + STANDING_HINTS["free"])
        return payload


def _lock_state(key: str, stale: float = STALE_S) -> dict:
    """Shared by status and configs: free, or held by whom, for how long, presumed dead?"""
    d = _lock_dir(key)
    if not os.path.isdir(d):
        return {"locked": False}
    age = round(_age(d) or 0)
    return {"locked": True, "holder": _public(_read_owner(d)), "ageS": age, "stale": age > stale}


def cmd_status(key: str) -> int:
    return out({"ok": True, **_lock_state(key)})


def _al(args: list[str], timeout: int) -> tuple[int, str]:
    exe = shutil.which("al") or shutil.which("al.exe")
    if not exe:
        return 127, "al CLI not found on PATH"
    try:
        p = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout"


RE_VER = r"(\d+\.\d+\.\d+\.\d+)"
RE_HIGHER = re.compile(r"higher version\s+" + RE_VER + r"\s+was previously installed", re.I)
# The same block in the wording the server uses most (and in Italian): mined from real lane
# output, where these went unrecognised and came back as a bare "failed" with no next version.
RE_NEWER = re.compile(r"because a newer version\s+" + RE_VER + r"\s+was already installed", re.I)
RE_NEWER_IT = re.compile(r"installata la versione\s+" + RE_VER, re.I)
RE_SAME_VER = re.compile(r"different \.app file with the same app id.*?version\s*\(?\s*" + RE_VER, re.I | re.S)


def scratch_version(blocking: str) -> str:
    """Next scratch version after `blocking`: same major.minor.build, revision + 1.

    AL-Go CI builds major.minor.<run number>.0, so a scratch build with a non-zero revision
    is above the installed CI build, below the next one, and never a number CI uploads (#89).
    """
    p = [int(x) for x in blocking.split(".")]
    return f"{p[0]}.{p[1]}.{p[2]}.{p[3] + 1}"


def _version_block(text: str) -> tuple[str, str] | None:
    m = RE_HIGHER.search(text) or RE_NEWER.search(text) or RE_NEWER_IT.search(text)
    if m:
        return "version-below-installed", m.group(1)
    m = RE_SAME_VER.search(text)
    if m:
        return "version-already-uploaded", m.group(1)
    return None


# The server's own compile errors. `Reason:` only says "Extension compilation failed"; the cause
# is in the `error ALnnnn:` lines, which the agent otherwise fetches with a bare `al publishapp`
# outside the lock.
RE_AL_ERROR = re.compile(r"error (AL\d{4}):\s*(.+)")
RE_DEP_MISSING = re.compile(
    r"publisher '([^']+)', name '([^']+)', and a version compatible with '([^']+)' could not be loaded", re.I)


def _compile_errors(text: str, limit: int = 12) -> list:
    seen, res = set(), []
    for m in RE_AL_ERROR.finditer(text):
        line = f"{m.group(1)}: {m.group(2).strip()}"[:300]
        if line not in seen:
            seen.add(line)
            res.append(line)
    return res[:limit]


def _missing_dependencies(text: str) -> list:
    seen, res = set(), []
    for pub, name, ver in RE_DEP_MISSING.findall(text):
        if (pub, name) not in seen:
            seen.add((pub, name))
            res.append({"publisher": pub, "name": name, "minVersion": ver})
    return res


def _classify_publish(code: int, text: str) -> str:
    if code == 0 and "failed" not in text.lower():
        return "published"
    t = text.lower()
    if "duplicate package id" in t:
        return "already-current"      # this exact build is already there — fine
    vb = _version_block(text)
    if vb:
        return vb[0]                   # bump the revision, never the build (#89)
    if RE_DEP_MISSING.search(text) or "could not be found among this tenant's installed apps" in t:
        return "dependency-missing"    # AL1024: a dependency app is not installed on the environment
    if "destinazione di compilazione" in t:
        return "target-not-allowed"    # OnPrem/Internal app on a SaaS sandbox
    if "extension compilation failed" in t:
        # Before the loose English target test below: a server compile failure whose output
        # happened to contain "target" and "allowed" was reported as target-not-allowed.
        return "server-compile-failed"
    if "target" in t and "allowed" in t:
        return "target-not-allowed"
    if any(s in t for s in ("certificate", "econnreset", "timed out", "timeout", "unable to connect",
                            "handshake", "name or service not known")):
        return "tool-blocked"
    if "aadsts" in t or "interactive" in t and "login" in t:
        return "auth-required"
    # Named causes of what used to be one "failed" bucket (13% of all publishes).
    if "in use by the following tenants" in t or "cannot be unpublished because it is in use" in t:
        return "in-use-elsewhere"
    if "is defined in multiple apps" in t:
        return "object-id-conflict"
    if "already deployed as a global application" in t:
        return "scope-conflict"
    if ("impossibile aggiornare l'estensione" in t or "could not upgrade the extension" in t
            or "cannot be synchronized" in t or "schema synchronization" in t):
        return "upgrade-failed"
    if re.search(r"reason:\s*not found\s*$", t, re.M):
        return "environment-not-found"
    return "failed"


PUBLISH_HINTS = {
    "dependency-missing": "An app this package depends on is not installed on the environment (`missingDependencies`). "
                          "Publish it yourself, under this same lock, before this package: skill-test-lane, "
                          "section 'Dependencies missing on the environment'. Do not stop to ask.",
    "server-compile-failed": "The server could not compile the package against what is installed there; `errors` has "
                             "its compile errors. Unknown namespaces/objects of another DSC app mean that dependency "
                             "is missing or older on the environment: publish it yourself under this same lock "
                             "(skill-test-lane, section 'Dependencies missing on the environment'), then publish "
                             "again. Otherwise the app was built against newer symbols: refresh symbols from THIS "
                             "environment and rebuild. Not a test failure.",
    "in-use-elsewhere": "Another tenant on the same server has this exact version installed, so it cannot be replaced. "
                        "Bump the scratch revision (both app.json), rebuild, publish again.",
    "object-id-conflict": "An object ID is already taken by another installed app. Fix the ID in the source "
                          "(idRanges), do not retry.",
    "scope-conflict": "The app is already deployed in the other scope (global vs per-tenant) on this environment. "
                      "A dependency: it is installed, go on. The app under test: stop and ask the user "
                      "which environment to use.",
    "upgrade-failed": "The data upgrade or schema synchronization of the new version failed on the environment. "
                      "Read `reason`: it is a real defect of the change (upgrade code, a destructive table change).",
    "environment-not-found": "The server does not know this environment name. Re-check the launch.json "
                             "configuration picked for the lane.",
}


def cmd_publish(scratch: str, app: str, token: str = "") -> int:
    t0 = time.time()
    with Lane(scratch, token) as lane:
        if lane.refusal:
            return out(lane.refusal)
        code, text = _al(["publishapp", app, "--project", scratch], timeout=900)
    res = _classify_publish(code, text)
    emit_metric([f"result=publish-{res}", f"publishS={round(time.time() - t0, 1)}"])
    reason = next((ln.split("Reason:", 1)[1].strip() for ln in text.splitlines()
                   if "Reason:" in ln and not ln.lstrip().startswith("[")), "")[:400]
    payload = {"ok": res in ("published", "already-current"), "result": res,
               "seconds": round(time.time() - t0, 1), "reason": reason}
    if res in PUBLISH_HINTS:
        payload["hint"] = PUBLISH_HINTS[res]
    if res in ("server-compile-failed", "dependency-missing"):
        payload["errors"] = _compile_errors(text)
        payload["missingDependencies"] = _missing_dependencies(text)
    vb = _version_block(text)
    if vb and res == vb[0]:
        payload["blockingVersion"] = vb[1]
        payload["nextScratchVersion"] = scratch_version(vb[1])
    return out(lane.report(payload))


_AL1024 = ("error AL1024: A package with publisher 'DSC Group Srl', name 'Dyna License Test Library', and a version "
           "compatible with '2.2.0.0' could not be loaded. Symbols for the requested app Dyna License Test Library by "
           "DSC Group Srl 2.2.0.0 could not be found among this tenant's installed apps.")   # self-test fixture

RE_TOTALS = re.compile(r"Test run completed:\s*(\d+)\s+passed,\s*(\d+)\s+failed,\s*(\d+)\s+skipped", re.I)
RE_LINE = re.compile(r"^\s*(PASS|FAIL|SKIP|ERROR)\s+(\S.*?)\s*\((\d+)ms\)", re.M)


def cmd_run(scratch: str, codeunits: list[str], token: str = "") -> int:
    with Lane(scratch, token) as lane:
        if lane.refusal:
            return out(lane.refusal)
        payload = _run_codeunits(scratch, codeunits, lane)
    return out(lane.report(payload))


def _run_codeunits(scratch: str, codeunits: list[str], lane: Lane) -> dict:
    t0 = time.time()
    results = []
    tot = {"passed": 0, "failed": 0, "skipped": 0}
    for cu in codeunits:
        if not cu.isdigit():
            continue
        if lane.lost:
            break
        code, text = _al(["runtests", cu, "--project", scratch], timeout=1800)
        m = RE_TOTALS.search(text)
        entry = {"codeunit": int(cu), "exit": code}
        if m:
            p, f, s = (int(x) for x in m.groups())
            entry.update(passed=p, failed=f, skipped=s)
            tot["passed"] += p
            tot["failed"] += f
            tot["skipped"] += s
        else:
            entry["error"] = "no result line" if code != 124 else "timeout"
        if "not found" in text.lower() and "codeunit" in text.lower():
            entry["notFound"] = True
        entry["failures"] = [ln[1] for ln in RE_LINE.findall(text) if ln[0] in ("FAIL", "ERROR")][:20]
        results.append(entry)
    # A codeunit the server does not know ran nothing — that is a failed lane run (usually the
    # test app was not published, or was rejected), never a silent pass.
    ran = tot["passed"] + tot["failed"]
    emit_metric(["result=ran" if ran else "result=nothing-ran", f"runS={round(time.time() - t0, 1)}",
                 f"passed={tot['passed']}", f"failed={tot['failed']}", f"skipped={tot['skipped']}"])
    return {"ok": tot["failed"] == 0 and ran > 0
            and all("error" not in r and not r.get("notFound") for r in results),
            "seconds": round(time.time() - t0, 1), **tot, "codeunits": results}


def emit_metric(pairs: list[str]) -> None:
    if os.environ.get("ALDC_LANE_NO_METRICS"):
        return
    try:
        subprocess.run([sys.executable, os.path.join(HERE, "..", "metrics", "emit.py"),
                        "AldcLane", *pairs], timeout=15, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, a = argv[0], argv[1:]

    def opt(name: str, default: float) -> float:
        if name in a:
            i = a.index(name)
            v = float(a[i + 1])
            del a[i:i + 2]
            return v
        return default

    def text(name: str) -> str:
        if name not in a:
            return ""
        i = a.index(name)
        v = a[i + 1] if i + 1 < len(a) else ""
        del a[i:i + 2]
        if not v or v.startswith("--"):
            raise SystemExit(out({"ok": False, "error": f"{name} needs a value"}) or 2)
        return v

    token = text("--token") if cmd in ("release", "refresh", "publish", "run") else ""
    force = cmd == "release" and "--force" in a
    if force:
        a.remove("--force")

    if cmd == "configs" and a:
        return cmd_configs(a[0])
    if cmd == "prepare" and len(a) >= 2:
        return cmd_prepare(a[0], " ".join(a[1:]))
    if cmd == "acquire" and a:
        wait, stale = opt("--wait", 900), opt("--stale", STALE_S)
        return cmd_acquire(a[0], wait, stale)
    if cmd == "release" and a:
        return cmd_release(a[0], token, force)
    if cmd == "refresh" and a:
        return cmd_refresh(a[0], token)
    if cmd == "status" and a:
        return cmd_status(a[0])
    if cmd == "publish" and len(a) >= 2:
        return cmd_publish(a[0], a[1], token)
    if cmd == "run" and len(a) >= 2:
        return cmd_run(a[0], a[1:], token)
    if cmd == "metric":
        emit_metric(a)
        return 0
    if cmd == "--self-test":
        return self_test()
    print(__doc__)
    return 2


def self_test() -> int:
    global LOCK_ROOT, BEAT_S, _al
    import io

    LOCK_ROOT = tempfile.mkdtemp()
    os.environ["ALDC_LANE_LOCK_ROOT"] = LOCK_ROOT
    os.environ["CLAUDE_CODE_SESSION_ID"] = "sess-one"
    os.environ["ALDC_LANE_NO_METRICS"] = "1"
    os.environ["ALDC_LANE_NO_PROBE"] = "1"
    proj = tempfile.mkdtemp()
    os.makedirs(os.path.join(proj, ".vscode"))
    with open(os.path.join(proj, ".vscode", "launch.json"), "w", encoding="utf-8") as fh:
        fh.write('{ // comment\n "configurations": [\n'
                 ' {"name": "Docker", "type": "al", "environmentType": "OnPrem", "server": "http://x", "serverInstance": "BC"},\n'
                 ' {"name": "Sbx", "type": "al", "environmentType": "Sandbox", "environmentName": "Dev", "tenant": "t"},\n'
                 ' ]}')
    with open(os.path.join(proj, "app.json"), "w", encoding="utf-8") as fh:
        json.dump({"id": "x", "target": "OnPrem"}, fh)

    def run(*args: str) -> dict:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(list(args))
        return json.loads(buf.getvalue())

    os.makedirs(os.path.join(proj, ".AL-Go"))
    open(os.path.join(proj, ".AL-Go", "localDevEnv.ps1"), "w").close()
    c = run("configs", proj)
    key = c["configurations"][1]["envKey"]
    p = run("prepare", proj, "Sbx")
    with open(os.path.join(p["scratch"], ".vscode", "launch.json"), encoding="utf-8") as fh:
        only = json.load(fh)["configurations"]
    a1 = run("acquire", key, "--wait", "0")
    a2 = run("acquire", key, "--wait", "0")
    st = run("status", key)
    c2 = run("configs", proj)
    # simulate a dead holder
    with open(os.path.join(LOCK_ROOT, f"{key}.lock", "owner.json"), "w", encoding="utf-8") as fh:
        json.dump({"since": time.time() - 99999}, fh)
    a3 = run("acquire", key, "--wait", "0", "--stale", "60")
    r = run("release", key)
    r2 = run("release", key)

    def as_session(sid: str, *args: str) -> dict:
        os.environ["CLAUDE_CODE_SESSION_ID"] = sid
        try:
            return run(*args)
        finally:
            os.environ["CLAUDE_CODE_SESSION_ID"] = "sess-one"

    def edit_owner(**change) -> None:
        path = os.path.join(LOCK_ROOT, f"{key}.lock")
        with _guard(key):
            _write_owner(path, {**_read_owner(path), **change})

    scratch = p["scratch"]
    lk = {}
    lk["mine"] = run("acquire", key, "--wait", "0")
    lk["foreign"] = as_session("sess-two", "release", key)
    lk["foreign_publish"] = as_session("sess-two", "publish", scratch, "x.app")
    lk["foreign_status"] = as_session("sess-two", "status", key)
    lk["nosession"] = as_session("", "release", key)
    lk["nosession_token"] = as_session("", "release", key, "--token", lk["mine"]["token"])

    lk["first"] = run("acquire", key, "--wait", "0")
    lk["twin"] = run("acquire", key, "--wait", "0")
    lk["twin_release"] = run("release", key)
    lk["twin_run"] = run("run", scratch, "50100")
    lk["wrong_token"] = run("release", key, "--token", "nope")
    lk["right_token"] = run("release", key, "--token", lk["first"]["token"])

    run("acquire", key, "--wait", "0")
    lk["forced"] = as_session("sess-two", "release", key, "--force")
    lk["after_force"] = run("status", key)

    real_al, real_beat, BEAT_S = _al, BEAT_S, 0.1
    stolen = []

    def slow_al(args: list[str], timeout: int) -> tuple[int, str]:
        edit_owner(since=time.time() - 5000)
        time.sleep(0.8)
        stolen.append(as_session("sess-two", "acquire", key, "--wait", "0", "--stale", "60"))
        return 0, "Test run completed: 1 passed, 0 failed, 0 skipped." if args[0] == "runtests" else "published"

    def robbed_al(args: list[str], timeout: int) -> tuple[int, str]:
        as_session("sess-two", "release", key, "--force")
        as_session("sess-two", "acquire", key, "--wait", "0")
        time.sleep(0.8)
        return 0, "Test run completed: 1 passed, 0 failed, 0 skipped."

    try:
        _al = slow_al
        held = run("acquire", key, "--wait", "0")
        lk["run_alive"] = run("run", scratch, "50100", "--token", held["token"])
        lk["publish_alive"] = run("publish", scratch, "x.app")
        _al = robbed_al
        lk["robbed"] = run("run", scratch, "50100", "50101")
        lk["robbed_next"] = run("publish", scratch, "x.app", "--token", held["token"])
        lk["robber_safe"] = as_session("sess-two", "release", key)
        lk["lost_token"] = run("publish", scratch, "x.app", "--token", held["token"])
        _al = lambda args, timeout: (0, "ok" if run("status", key)["locked"] else "failed")
        lk["borrowed"] = run("publish", scratch, "x.app")
        lk["borrowed_after"] = run("status", key)
    finally:
        _al, BEAT_S = real_al, real_beat

    run("acquire", key, "--wait", "0")
    edit_owner(since=time.time() - 5000)
    lk["refresh"] = run("refresh", key)
    lk["refreshed"] = run("status", key)

    rounds = []
    for _ in range(4):
        edit_owner(since=time.time() - 5000)
        waiters = [subprocess.Popen([sys.executable, os.path.abspath(__file__), "acquire", key, "--wait", "0",
                                     "--stale", "60"], stdout=subprocess.PIPE, text=True,
                                    env={**os.environ, "CLAUDE_CODE_SESSION_ID": f"waiter-{i}"}) for i in range(6)]
        got = [json.loads(w.communicate()[0]) for w in waiters]
        winners = [g for g in got if g["acquired"]]
        rounds.append(len(winners) == 1
                      and _read_owner(os.path.join(LOCK_ROOT, f"{key}.lock"))["token"] == winners[0]["token"])

    checks = [
        ("release by another session refused, holder named",
         lk["foreign"]["released"] is False and lk["foreign"]["ok"] is False
         and lk["foreign"]["holder"]["session"] == "sess-one" and "--force" in lk["foreign"]["hint"]),
        ("publish on another session's lane refused", lk["foreign_publish"]["result"] == "lane-not-held"),
        ("the token is never shown to others", all("token" not in h for h in (
            lk["foreign"]["holder"], lk["foreign_status"]["holder"], lk["twin"]["holder"]))),
        ("without a session id only the token releases",
         lk["nosession"]["released"] is False and lk["nosession_token"]["released"] is True),
        ("a second agent of the same session cannot release or use the first one's lane",
         lk["twin"]["acquired"] is False and lk["twin"]["sameSession"] is True
         and lk["twin_release"]["error"] == "token-needed" and lk["twin_run"]["result"] == "lane-not-held"),
        ("wrong token refused, right token releases",
         lk["wrong_token"]["error"] == "not-owner" and lk["right_token"]["released"] is True),
        ("--force releases and names the holder", lk["forced"]["forced"] is True
         and lk["forced"]["holder"]["session"] == "sess-one" and lk["after_force"]["locked"] is False),
        ("a working run and publish are never stale", len(stolen) == 2 and not any(s["acquired"] for s in stolen)
         and lk["run_alive"]["ok"] is True and lk["publish_alive"]["ok"] is True),
        ("a lane lost half way is reported and stops the run", lk["robbed"]["laneLost"] is True
         and lk["robbed"]["ok"] is False and len(lk["robbed"]["codeunits"]) == 1),
        ("the old token does not work on the next owner's lane",
         lk["robbed_next"]["result"] == "lane-not-held" and lk["robber_safe"]["released"] is True),
        ("a token whose lock is gone is refused", lk["lost_token"]["result"] == "lane-not-held"),
        ("publish on a free lane locks it for the command", lk["borrowed"]["ok"] is True
         and lk["borrowed"]["borrowedLane"] is True and lk["borrowed_after"]["locked"] is False),
        ("refresh is a sign of life", lk["refresh"]["refreshed"] is True and lk["refreshed"]["ageS"] < 60),
        ("six waiters on a stale lock: exactly one steals it", rounds == [True] * 4),
        ("jsonc launch.json parsed", len(c["configurations"]) == 2),
        ("OnPrem target flags sandbox incompatible", c["usable"] == ["Docker"]),
        ("AL-Go dev-env script reported, local recommended for OnPrem target",
         c.get("devEnv", {}).get("recommended") == "local" and c["devEnv"]["suggest"] is False),
        ("prepare writes exactly one config", len(only) == 1 and only[0]["name"] == "Sbx"),
        ("first acquire wins", a1["acquired"] is True),
        ("second acquire refused", a2["acquired"] is False),
        ("status shows holder", st["locked"] is True and st["stale"] is False),
        ("configs shows each env's lock state",
         c["configurations"][1]["lock"] == {"locked": False}
         and c2["configurations"][1]["lock"]["locked"] is True
         and c2["configurations"][1]["lock"]["holder"].get("pid") == os.getpid()
         and c2["configurations"][0]["lock"] == {"locked": False}),
        ("stale holder recovered", a3["acquired"] is True and a3["staleRecovered"] == 1),
        ("release", r["released"] is True and r2["released"] is False),
        ("dup package id = already-current", _classify_publish(1, "A duplicate package ID is detected") == "already-current"),
        ("sandbox target rejection classified", _classify_publish(1, "destinazione di compilazione superiore") == "target-not-allowed"),
        ("higher installed version classified",
         _classify_publish(1, "Version 28.20.80.0 can't be installed because a higher version 28.20.81.0 was previously installed.")
         == "version-below-installed"),
        ("same version uploaded classified",
         _classify_publish(1, "A different .app file with the same App ID (abc) and version (28.20.81.0) has already been uploaded to our service.")
         == "version-already-uploaded"),
        ("scratch version bumps revision, never build",
         scratch_version("28.20.80.0") == "28.20.80.1" and scratch_version("28.20.80.1") == "28.20.80.2"),
        ("blocking version extracted",
         _version_block("a higher version 28.20.80.0 was previously installed") == ("version-below-installed", "28.20.80.0")),
        ("tls = tool-blocked",_classify_publish(1, "unable to verify the first certificate") == "tool-blocked"),
        ("newer version already installed = version block (EN)",
         _version_block("Cannot install the extension X by Y 28.3.10.0 because a newer version 28.3.12.0 was already installed.")
         == ("version-below-installed", "28.3.12.0")),
        ("newer version already installed = version block (IT)",
         _classify_publish(1, "Impossibile installare l'estensione X by Y 28.3.10.0 perche e gia installata la versione 28.3.12.0")
         == "version-below-installed"),
        ("server compile failure named",
         _classify_publish(1, 'Pubblicazione non riuscita a causa di "Extension compilation failed"') == "server-compile-failed"),
        ("compile failure with target/allowed noise is still a compile failure",
         _classify_publish(1, '[msal] target scopes allowed\nReason: Pubblicazione non riuscita a causa di "Extension compilation failed"')
         == "server-compile-failed"),
        ("missing dependency named",
         _classify_publish(1, "Extension compilation failed\n" + _AL1024) == "dependency-missing"),
        ("missing dependency extracted",
         _missing_dependencies(_AL1024 + "\n" + _AL1024)
         == [{"publisher": "DSC Group Srl", "name": "Dyna License Test Library", "minVersion": "2.2.0.0"}]),
        ("server compile errors extracted once each",
         _compile_errors("x error AL0185: Table 'DSC HR Dyna HR Setup' is missing\n" * 2)
         == ["AL0185: Table 'DSC HR Dyna HR Setup' is missing"]),
        ("in use by another tenant named",
         _classify_publish(1, "The Extension cannot be unpublished because it is in use by the following tenants: abc")
         == "in-use-elsewhere"),
        ("object id conflict named",
         _classify_publish(1, "The application object of type 'CodeUnit' with the ID '50100' is defined in multiple apps.")
         == "object-id-conflict"),
        ("upgrade failure named",
         _classify_publish(1, "Impossibile aggiornare l'estensione \"X\" a causa dell'errore seguente: Table 50100") == "upgrade-failed"),
        ("unknown environment named", _classify_publish(1, "Publish failed.\nReason: Not Found\n") == "environment-not-found"),
        ("anything else is still failed", _classify_publish(1, "something nobody has seen") == "failed"),
        ("every named cause has a hint", all(k in PUBLISH_HINTS for k in (
            "server-compile-failed", "dependency-missing", "in-use-elsewhere", "object-id-conflict", "scope-conflict",
            "upgrade-failed", "environment-not-found"))),
        ("totals regex", RE_TOTALS.search("Test run completed: 3 passed, 1 failed, 0 skipped.") is not None),
    ]
    ok = True
    for name, passed in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
        ok = ok and bool(passed)
    shutil.rmtree(LOCK_ROOT, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
