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

CHANGE = (
    r"fix|implement|add|create|modify|change|edit|update|write|rewrite|rename|refactor|remove|delete|"
    r"replace|move|correct|extend|insert|"
    r"correggi|correggere|sistema|sistemare|implementa|implementare|aggiungi|aggiungere|crea|creare|"
    r"modifica|modificare|cambia|cambiare|aggiorna|aggiornare|scrivi|scrivere|riscrivi|riscrivere|"
    r"rinomina|rinominare|rimuovi|rimuovere|elimina|eliminare|cancella|cancellare|sostituisci|"
    r"sostituire|sposta|spostare|estendi|estendere|inserisci|inserire"
)
LEAD = (
    r"(?:(?:and|then|please|now|also|you must|you should|you need to|your task is to|your job is to|"
    r"e|ed|poi|ora|quindi|devi|dovresti|per favore|il tuo compito è(?: di)?)\s+)*"
)
RE_CHANGE = re.compile(rf"^[\s>*_`#\-•\d.)(]*{LEAD}(?:{CHANGE})\b", re.I)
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
    r"\b(?:summary|document|documentation|guide|markdown|list of|inventory|changelog|spec|notes?|"
    r"riassunto|documento|documentazione|guida|elenco|relazione|analisi)\b|\.md\b",
    re.I,
)
RE_READ_ONLY = re.compile(
    r"^[\s>*_`#\-]*(?:read[- ]only|sola lettura|research only|analysis only)\b|"
    r"\b(?:this is|this task is|you are|strictly)\s+(?:a\s+)?(?:strictly\s+)?read[- ]only\b|"
    r"\bread[- ]only (?:task|research|review|analysis|investigation|audit|agent|exploration|mode)\b|"
    r"\bin sola lettura\b|"
    r"\b(?:do not|don't|never|must not)\s+(?:(?:edit|modify|change|write|touch|create)[,/ ]*(?:or |and )?)+"
    r"(?:anything|any (?:files?|code)|files?|code|the code|the repo(?:sitory)?)(?=\s*(?:[.;:!,)]|$))|"
    r"\bnon\s+(?:devi\s+)?(?:modificare|toccare|scrivere|cambiare)\s+(?:nulla|niente|file|codice|"
    r"alcun file|nessun file|il codice)(?=\s*(?:[.;:!,)]|$))|"
    r"\bsenza (?:modificare|toccare)\s+(?:nulla|niente|file|il codice)\b",
    re.I | re.M,
)
NOTICE = (
    "ALDC: il lancio è stato corretto da agente generico ad al-developer, perché il compito chiede "
    "di modificare codice AL. Compito e opzioni sono rimasti uguali. Per il codice AL lancia "
    "direttamente bc-dev:al-developer."
)


def orders_change(sentence: str) -> bool:
    return any(RE_CHANGE.match(c) and not RE_DOCUMENT.search(c) for c in RE_CLAUSE.split(sentence))


def asks_al_change(prompt: str) -> bool:
    """True when the prompt orders a change of AL code: a sentence with the order names AL code,
    or one of the opening sentences gives the order and an .al file is named further down."""
    if RE_READ_ONLY.search(prompt):
        return False
    sentences = [s for s in RE_SENTENCE.split(prompt) if s.strip()]
    if any(RE_AL.search(s) and orders_change(s) for s in sentences):
        return True
    return bool(RE_AL_FILE.search(prompt)) and any(map(orders_change, sentences[:OPENING_SENTENCES]))


def route(event: dict) -> dict | None:
    params = event.get("tool_input")
    if not isinstance(params, dict):
        return None
    if str(params.get("subagent_type") or "").strip().lower() not in GENERIC:
        return None
    text = f"{params.get('description') or ''}\n{params.get('prompt') or ''}"
    if not asks_al_change(text):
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
        "Fix the wrong total.\n\nThe code is in Src/Foo.al. Do not edit app/changelog.json.",
        "Implement the field. The other app is a clone, read only.\nFiles: Src/Foo.al",
    ]
    no = [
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
