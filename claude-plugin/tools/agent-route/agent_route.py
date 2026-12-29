#!/usr/bin/env python3
"""Send a generic agent's AL work to al-developer before the agent starts.

PreToolUse on Task/Agent, run by launch_hook.sh. A launch of a generic agent (`general-purpose`,
`claude`, or no type at all) whose prompt asks to change AL code in an AL workspace is rewritten
to `bc-dev:al-developer`: same prompt, same options, and the caller is told. Everything else
passes in silence: research, reviews, documents, a prompt that says to change nothing, any
named agent.

The prompt asks for an AL change when one of its clauses STARTS with a verb of change
("Fix ...", "then add ...", "Correggi ...", "devi aggiungere ...") and names an .al file or an AL
object, or when the opening sentences give the order and an .al file is named further down.
"Find where codeunit X creates the lines" does not match. A miss costs little:
main-thread-guard stops the generic agent at its first .al edit.

    python agent_route.py            < PreToolUse JSON   (prints the answer, or nothing)
    python agent_route.py --self-test
"""
from __future__ import annotations

import json
import re
import sys

DEVELOPER = "bc-dev:al-developer"
GENERIC = {"", "general-purpose", "claude"}

CODE_VERBS = (
    r"fix|implement|refactor|modify|change|edit|rename|correct|extend|"
    r"correggi|correggere|sistema|sistemare|implementa|implementare|modifica|modificare|cambia|"
    r"cambiare|rinomina|rinominare|estendi|estendere"
)
OPEN_VERBS = (
    r"add|create|update|write|rewrite|remove|delete|replace|move|insert|"
    r"aggiungi|aggiungere|crea|creare|aggiorna|aggiornare|scrivi|scrivere|riscrivi|riscrivere|"
    r"rimuovi|rimuovere|elimina|eliminare|cancella|cancellare|sostituisci|sostituire|sposta|"
    r"spostare|inserisci|inserire"
)
LEAD = (
    r"(?:(?:and|then|please|now|also|you must|you should|you need to|your task is to|your job is to|"
    r"e|ed|poi|ora|quindi|devi|dovresti|per favore|il tuo compito è(?: di)?)\s+)*"
)
RE_ORDER = re.compile(
    rf"^[\s>*_`#\-•\d.)(]*{LEAD}(?:(?P<code>{CODE_VERBS})|(?:{OPEN_VERBS}))\b(?P<target>.*)", re.I | re.S)
RE_BESIDE = re.compile(
    r"\b(?:that|which|who|whose|how|why|where|describing|explaining|listing|about|with|"
    r"che|cui|come|perché|dove|con|descrivendo|elencando|sull[aeo]?|sui|sugli)\b", re.I)
RE_BESIDE_OPEN = re.compile(
    r"\b(?:of|on|for|from|di|del|dell[aeo]?|dei|degli|delle|per|su)\b", re.I)
RE_CLAUSE = re.compile(r"\n+|(?<=[.;:!?])\s+|,\s+|\s+(?=(?:and|then|e|ed|poi)\s)", re.I)
RE_SENTENCE = re.compile(r"\n+|(?<=[.;!?])\s+")
RE_AL = re.compile(
    r"[\w*]\.al\b|\bAL (?:code|files?|objects?|app|change|feature|extension)\b|"
    r"\b(?:codice|file|oggett[oi]|app) AL\b|"
    r"\b(?:codeunit|tableextension|table extension|pageextension|page extension|enumextension|"
    r"reportextension|permissionset|event ?subscriber)s?\b",
    re.I,
)
RE_AL_FILE = re.compile(r"\w\.al\b", re.I)
OPENING_SENTENCES = 3
RE_DOCUMENT = re.compile(
    r"\b(?:summary|document|documentation|guide|markdown|list|inventory|changelog|spec|notes?|findings|"
    r"overview|answer|issue|ticket|comment|pull request|e-?mail|message|script|query|spreadsheet|"
    r"excel|diagram|readme|wiki|workflow|"
    r"riassunto|documento|documentazione|guida|elenco|relazione|analisi|tabella riassuntiva|"
    r"risposta|messaggio|commento|foglio|diagramma)\b|\.(?:md|json|ya?ml|csv|xlsx|txt|ps1|py)\b",
    re.I,
)
RE_NOT_CODE = re.compile(
    r"\b(?:documentation|guide|markdown|changelog|spreadsheet|excel|diagram|readme|wiki|workflow|script|"
    r"e-?mail|documentazione|guida|foglio|diagramma)\b|\.(?:md|json|ya?ml|csv|xlsx|txt|ps1|py)\b",
    re.I,
)
RE_FORBIDS = re.compile(
    r"\b(?:do not|don['’]t|never|must not|mustn['’]t|should not|shouldn['’]t|cannot|can['’]t|not to|"
    r"no need to|avoid|without|non(?!-)|senza|mai|evita(?:re)?)\b", re.I)
RE_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s")
RE_READ_ONLY = re.compile(
    r"^[\s>*_`#\-]*(?:read[- ]only|sola lettura|research only|analysis only)\b|"
    r"\b(?:this is|this task is|you are|strictly)\s+(?:a\s+)?(?:strictly\s+)?read[- ]only\b|"
    r"\bread[- ]only (?:task|research|review|analysis|investigation|audit|agent|exploration|mode)\b|"
    r"\bin sola lettura\b|"
    r"\b(?:do not|don't|never|must not)\s+(?:(?:edit|modify|change|write|touch|create)[,/ ]*(?:or |and )?)+"
    r"(?:anything|(?:any |the )?(?:\.al |AL )?(?:files?|code|objects?)|the repo(?:sitory)?)(?=\s*(?:[.;:!,)]|$))|"
    r"\bnon\s+(?:devi\s+)?(?:modificare|toccare|scrivere|cambiare)\s+(?:nulla|niente|"
    r"(?:alcun |nessun |i |il )?(?:file|codice|oggetti)(?: \.al| AL)?)(?=\s*(?:[.;:!,)]|$))|"
    r"\bsenza (?:modificare|toccare)\s+(?:nulla|niente|(?:alcun |i |il )?(?:file|codice|oggetti)(?: \.al| AL)?)\b",
    re.I | re.M,
)
NOTICE = (
    "ALDC: il lancio è stato corretto da agente generico ad al-developer, perché il compito chiede "
    "di modificare codice AL. Compito e opzioni sono rimasti uguali. Per il codice AL lancia "
    "direttamente bc-dev:al-developer."
)


def changes_code(clause: str) -> bool:
    """True when the clause orders a change whose own target is AL code: "add a field to the ..."
    is one, "create a table of all the ..." and "write a script that reads ..." are not."""
    order = RE_ORDER.match(clause)
    if not order:
        return False
    target = RE_BESIDE.split(order["target"], maxsplit=1)[0]
    if not order["code"]:
        target = RE_BESIDE_OPEN.split(target, maxsplit=1)[0]
        if RE_DOCUMENT.search(target):
            return False
    return bool(RE_AL.search(target))


def without_prohibitions(prompt: str) -> list[str]:
    """The sentences of the prompt, each cut where it starts to forbid something: the verbs of
    "do not add, remove or change X" are no orders, and neither are the bullets under "Do not:"."""
    kept, forbidding = [], False
    for sentence in filter(str.strip, RE_SENTENCE.split(prompt)):
        if forbidding and RE_BULLET.match(sentence):
            continue
        ban = RE_FORBIDS.search(sentence)
        forbidding = bool(ban) and sentence.rstrip(" *_").endswith(":")
        kept.append(sentence[:ban.start()] if ban else sentence)
    return [s for s in kept if s.strip()]


def orders_code_work(clause: str) -> bool:
    order = RE_ORDER.match(clause)
    return bool(order and not clause.lstrip().startswith("#") and order["code"] and not RE_NOT_CODE.search(order["target"]))


def asks_al_change(prompt: str) -> bool:
    """True when the prompt orders a change of AL code: a clause orders it on that code, or one
    of the opening sentences gives an order such as "fix" or "implement" and an .al file is named
    further down."""
    if RE_READ_ONLY.search(prompt):
        return False
    sentences = without_prohibitions(prompt)
    if any(changes_code(c) for s in sentences for c in RE_CLAUSE.split(s)):
        return True
    opening = [c for s in sentences[:OPENING_SENTENCES] for c in RE_CLAUSE.split(s)]
    return bool(RE_AL_FILE.search(prompt)) and any(map(orders_code_work, opening))


def route(event: dict) -> dict | None:
    """The launch rewritten, or None. Only the prompt counts: the description is a short title, and
    "Fix verification" orders nothing."""
    params = event.get("tool_input")
    if not isinstance(params, dict):
        return None
    if str(params.get("subagent_type") or "").strip().lower() not in GENERIC:
        return None
    if not asks_al_change(str(params.get("prompt") or "")):
        return None
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "updatedInput": {**params, "subagent_type": DEVELOPER},
        "additionalContext": NOTICE,
    }}


def self_test() -> int:
    yes = [
        "Fix the posting error in Src/SalesPost.Codeunit.al",
        "Look at the page and then add a field to the tableextension Customer Ext",
        "1. Update codeunit 50100 so it skips blocked items",
        "Correggi il file app/src/Item.TableExt.al",
        "Devi aggiungere un event subscriber alla codeunit Vendite",
        "Fix codeunit 50100. Do not edit any other file.",
        "Your task is to rename the variable in Foo.al",
        "Create a codeunit that posts the lines",
        "Add an event subscriber in codeunit 50100 for OnAfterPost",
        "Modifica il codice della codeunit 50100",
        "Fix the total. Do not modify AL files outside app/. The error is in Src/Foo.al",
        "Fix the wrong total.\n\nThe code is in Src/Foo.al. Do not edit app/changelog.json.",
        "Implement the field. The other app is a clone, read only.\nFiles: Src/Foo.al",
    ]
    yes += [
        "Fix GitHub issue #67 in Expense Notes.\nThe error is in Src/Foo.al",
    ]
    yes += [
        "Fix Foo.al, do not touch the other files",
        "Fix the total in Foo.al without changing the API",
        "Do not:\n- rename files\n\nFix the total in Foo.al",
    ]
    no = [
        "Review Foo.al and report. Do not edit, create or delete Foo.al",
        "Explain how Foo.al computes totals. Do not add, remove or change anything in Foo.al.",
        "Non rinominare, spostare o modificare Foo.al",
        "Review the totals. Do not:\n- edit Foo.al\n- delete Foo.al",
        "# Fix verification\nCheck that the rounding in Foo.al is right and report.",
        "Fix the CI workflow.\nIt fails while compiling Src/Foo.al",
        "Find where codeunit 80 creates the lines",
        "Explain how to fix Foo.al",
        "Read-only: add up how many codeunits there are in Src/*.al",
        "Review Foo.al and report. Do not modify files.",
        "Leggi Foo.al senza modificare niente, poi scrivi un riassunto della codeunit",
        "Fix the workflow file .github/workflows/ci.yml",
        "Write the changelog for release 2",
        "Update the total in the .also file",
        "Add a test for CRLF .razor and .al inputs",
        "Write a summary of codeunit 80",
        "Create a table of all codeunits that subscribe to OnAfterPost",
        "Create a GitHub issue describing the bug in codeunit 50100",
        "Investigate the crash in codeunit 50100 and write your findings",
        "Write a report on how codeunit 80 posts the lines. Do not modify any .al file.",
        "Do not edit .al files. Create an overview of the codeunits.",
        "Fix codeunit 50100 on paper only: do not change any AL files.",
        "Non modificare i file .al. Correggi solo il testo della mail sulla codeunit 80",
        "Write a Python script that lists every codeunit in Src/*.al",
        "Update the spreadsheet with the codeunit names",
        "Scrivi la guida della app.\nFonti: Src/Foo.al",
        "This is a read-only task. Fix nothing.\nLook at Foo.al",
        "Leggi in sola lettura. Correggi mentalmente Foo.al",
    ]
    checks = [(f"rewritten: {p[:50]}", asks_al_change(p)) for p in yes]
    checks += [(f"left alone: {p[:50]}", not asks_al_change(p)) for p in no]
    full = {"prompt": yes[0], "description": "d", "run_in_background": True, "model": "opus"}
    out = (route({"tool_input": full}) or {}).get("hookSpecificOutput", {})
    checks += [
        ("no type at all is a generic agent", out.get("updatedInput", {}).get("subagent_type") == DEVELOPER),
        ("prompt and options kept", {k: v for k, v in out.get("updatedInput", {}).items()
                                     if k != "subagent_type"} == full),
        ("it corrects, it does not decide", "permissionDecision" not in out),
        ("a title is not an order", route({"tool_input": {
            "description": "Fix verification", "prompt": "Check the rounding in Foo.al and report."}}) is None),
        ("a named agent is never touched",
         all(route({"tool_input": {**full, "subagent_type": a}}) is None
             for a in ("Explore", "fork", "bc-dev:al-triage", "bc-dev:al-developer"))),
    ]
    for name, passed in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}")
    return 0 if all(p for _, p in checks) else 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["--self-test"]:
        return self_test()
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
        out = route(event) if isinstance(event, dict) else None
    except ValueError:
        return 0
    if out:
        sys.stdout.buffer.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
