#!/usr/bin/env bash
# Self-test for tools/docs (check_customer_guide.py, check_guide_parity.py) and the docfx shape of skill-guides-common (needs docfx >= 2.82; DOCFX overrides the command). Temp folders only; exits non-zero on any failure.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$HERE/../python/find-python.sh"
PY="$(aldc_python)"
[ -n "$PY" ] || { echo "FAIL no working python (python3, python or py)"; exit 1; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
FAIL=0
ok()  { echo "ok   $1"; }
bad() { echo "FAIL $1"; FAIL=1; }
check() { if printf '%s' "$2" | grep -qE -- "$3"; then ok "$1"; else bad "$1 :: ${2:0:400}"; fi; }
run() { "$PY" "$HERE/check_customer_guide.py" "$@" 2>&1; echo "exit=$?"; }

mkdir -p "$T/app/src" "$T/guides/customer/it-IT" "$T/guides/customer/en-US"
printf '{"idRanges":[{"from":70000000,"to":70000049}]}' > "$T/app/app.json"
printf 'codeunit 70000007 "DSC XYZ Export Engine"\n{\n}\n' > "$T/app/src/a.al"
G="$T/guides/customer"; A="$T/app/app.json"

# 1. clean guide
printf '# App\n\nInvia i documenti da Business Central.\n\n1. Apri **Cerca (Alt+Q)**.\n' > "$G/it-IT/index.md"
printf '# App\n\nSend documents from Business Central. Up to 500 documents.\n' > "$G/en-US/index.md"
out="$(run "$G" --app-json "$A")"
check "clean guide passes" "$out" '2 pages, 0 errors, 0 warnings'
check "clean guide exit 0" "$out" 'exit=0'

# 2. every leak is caught
cat > "$G/it-IT/setup.md" <<'EOF'
# Setup
In questa versione il campo non ha effetto.
Crea la voce con ID 70000007.
Il valore va ancora da confermare con il cliente.
## Diagnostica
> **Riferimenti tecnici:** vedi il log
Vedi [la guida interna](../../functional/it-IT/setup.md).
La codeunit elabora la coda.
Gestito da DSC XYZ Export Engine.
Controlla il payload della chiamata.
La funzione non è ancora disponibile.
3. Scegli **Invia**.
   <!-- capture: recording=a.yml after=3 pins="Invia" reviewed=false -->
EOF
out="$(run "$G" --app-json "$A")"
for rule in version-limit object-id unconfirmed internal-section technical-box internal-link al-keyword object-name support-internals; do
  check "catches $rule" "$out" "error +it-IT/setup.md:[0-9]+ +$rule"
done
check "not-yet is a warning" "$out" 'warning it-IT/setup.md:[0-9]+ +not-yet'
check "unreviewed screenshot is a warning" "$out" 'warning it-IT/setup.md:[0-9]+ +unreviewed-screenshot'
check "leaks exit 1" "$out" 'exit=1'
check "marker text is not scanned" "$(printf '%s' "$out" | grep -c 'a.yml')" '^0$'
out="$(run "$G" --app-json "$A" --release)"
check "--release makes unreviewed an error" "$out" 'error +it-IT/setup.md:[0-9]+ +unreviewed-screenshot'

# 2b. a value that looks like a secret is an error, a masked one is not
HEXKEY="$(printf "0123456789abcdef%.0s" 1 2)"
printf '# K\nIncolla `%s` nel campo.\n' "$HEXKEY" > "$G/it-IT/setup.md"
out="$(run "$G" --app-json "$A")"
check "catches a key-like value" "$out" 'error +it-IT/setup.md:2 +secret-like-value'
printf '# K\nLa chiave ha la forma `PROD-xxxxxxxxxxxxxxxxxxxxxxxxxxxx`. Vedi getting-started-with-the-app.md e 20261207123456.\n' > "$G/it-IT/setup.md"
out="$(run "$G" --app-json "$A")"
check "masked value and plain words pass" "$out" '0 errors'

# 3. a number outside the ID range is fine
printf '# N\nFino a 69999999 righe e 12345 documenti.\n' > "$G/it-IT/setup.md"
out="$(run "$G" --app-json "$A")"
check "number outside range passes" "$out" '0 errors'

# 4. allow and forbid
printf '# F\nAmbiente TestSetup2. La codeunit qui e'"'"' una caption.\n' > "$G/it-IT/setup.md"
printf '{"allow":[{"file":"it-IT/setup.md","text":"codeunit","reason":"caption"}],"forbid":["TestSetup2"]}' > "$G/.guidecheck.json"
out="$(run "$G" --app-json "$A")"
check "forbid adds a word" "$out" 'forbidden-word: TestSetup2'
check "allow suppresses a finding" "$(printf '%s' "$out" | grep -c 'al-keyword')" '^0$'

# 5. json output and bad folder
out="$(run "$G" --app-json "$A" --json)"
check "json output" "$out" '"errors": 1'
out="$(run "$T/missing")"
check "missing folder exit 2" "$out" 'exit=2'

# ---------------------------------------------------------------- check_guide_parity.py
par() { "$PY" "$HERE/check_guide_parity.py" "$@" 2>&1; echo "exit=$?"; }
P="$T/par/functional"; mkdir -p "$P/it-IT/articles" "$P/en-US/articles" "$P/en-US/_site" "$P/en-US/reference"
page_it() { cat <<'EOF'
# Titolo
## Come funziona
```mermaid
flowchart TD
    A["Uno"] --> B{"Idoneo?"}
    B -- Sì --> C["Due"]
```
## Tutorial: come fare
1. Apri **Cerca**.
   <!-- capture: recording=a.yml after=3 pins="Cerca" reviewed=false -->
2. Scegli **OK**.
| Campo | Descrizione |
|---|---|
| **A** | b |
EOF
}
page_it > "$P/it-IT/a.md"
page_it | sed 's/Titolo/Title/; s/Uno/One/; s/Idoneo/Eligible/; s/Sì/Yes/; s/Due/Two/; s/pins="Cerca"/pins="Search"/; s/Apri \*\*Cerca/Open **Search/' > "$P/en-US/a.md"
printf -- '- name: A
  href: a.md
' > "$P/it-IT/toc.yml"; cp "$P/it-IT/toc.yml" "$P/en-US/toc.yml"
echo '# generated' > "$P/en-US/_site/x.md"; echo '# generated' > "$P/en-US/reference/y.md"
out="$(par "$P")"
check "parity: translated page passes" "$out" '2 files in it-IT, 2 in en-US, 0 differences'
check "parity: exit 0" "$out" 'exit=0'
echo '# Solo italiano' > "$P/it-IT/articles/b.md"
out="$(par "$P")"
check "parity: missing page" "$out" 'diff +articles/b.md +missing in en-US'
rm "$P/it-IT/articles/b.md"
sed -i 's/^2\. Scegli.*$//' "$P/en-US/a.md"
out="$(par "$P")"
check "parity: missing step" "$out" 'diff +a.md +numbered steps: it-IT=2 en-US=1'
check "parity: exit 1" "$out" 'exit=1'
page_it | sed 's/after=3/after=4/' > "$P/en-US/a.md"
out="$(par "$P")"
check "parity: marker key changed" "$out" 'diff +a.md +marker keys'
page_it | sed 's/    B -- Sì --> C\["Due"\]//' > "$P/en-US/a.md"
out="$(par "$P")"
check "parity: diagram arrow removed" "$out" 'diff +a.md +mermaid arrows'
out="$(par "$T/par/none")"
check "parity: missing folder exit 2" "$out" 'exit=2'
mkdir -p "$T/par/root/it-IT" "$T/par/root/en-US" "$T/par/root/theme/public"
printf '{}' > "$T/par/root/docfx.json"; printf '[]' > "$T/par/root/locales.json"; printf '<html></html>' > "$T/par/root/index.html"
echo '# A' > "$T/par/root/it-IT/index.md"; echo '# A' > "$T/par/root/en-US/index.md"
echo '# theme' > "$T/par/root/it-IT/theme.md"; mkdir -p "$T/par/root/it-IT/theme"; echo '# x' > "$T/par/root/it-IT/theme/x.md"
cp "$T/par/root/it-IT/theme.md" "$T/par/root/en-US/theme.md"
out="$(par "$T/par/root")"
check "parity: root files and theme folder are not pages" "$out" '2 files in it-IT, 2 in en-US, 0 differences'
mkdir -p "$T/cust/theme" "$T/cust/_site" "$T/cust/it-IT"
printf '{"build":{}}' > "$T/cust/docfx.json"; printf '<html></html>' > "$T/cust/index.html"
echo '# Dentro la codeunit' > "$T/cust/theme/x.md"; echo '# Dentro la codeunit' > "$T/cust/_site/x.md"
echo '# App' > "$T/cust/it-IT/index.md"
out="$(run "$T/cust")"
check "customer: root files, theme and _site are not pages" "$out" '1 pages, 0 errors'

# ---------------------------------------------------------------- docfx: one site per guide
# Builds the shape of skill-guides-common (references/docfx-base.json + the theme) with docfx >= 2.82.
# DOCFX overrides the command, e.g. DOCFX=/path/to/docfx.exe bash test_docs.sh
REF="$HERE/../../skills/skill-guides-common/references"
DOCFX="${DOCFX:-docfx}"
ver="$("$DOCFX" --version 2>/dev/null | head -n1 | tr -d '\r')"
if ! printf '%s' "$ver" | grep -qE '^[0-9]+\.[0-9]+'; then
  bad "docfx not found ($DOCFX): install docfx >= 2.82 (needs .NET 10) or set DOCFX"
elif [ "$(printf '%s' "$ver" | awk -F'[.+]' '{print ($1>2 || ($1==2 && $2>=82)) ? "y" : "n"}')" != y ]; then
  bad "docfx $ver is too old: the guides need docfx >= 2.82 (dotnet tool update -g docfx)"
else
  ok "docfx $ver"
  B="$T/repo/guides"; mkdir -p "$B"
  cp -r "$REF/theme" "$B/theme"
  "$PY" -c 'import base64,sys; open(sys.argv[1],"wb").write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))' "$B/theme/public/app-icon.png"
  fill() {
    "$PY" - "$REF/docfx-base.json" "$1" "$2" "$3" <<'EOF'
import json, sys
src, dest, langs, kind = sys.argv[1], sys.argv[2], sys.argv[3].split(","), sys.argv[4]
d = json.load(open(src, encoding="utf-8"))
b = d["build"]
b["globalMetadata"].update({"_appName": "Test App", "_appLogoPath": "public/app-icon.png", "_appFavIconPath": "public/app-icon.png"})
b["fileMetadata"]["_appTitle"] = {"it-IT/**": "Test App — Guida interna", "en-US/**": "Test App — Internal guide"}
for lang in langs[1:]:
    c = dict(b["content"][0]); c.update({"src": lang, "group": lang}); b["content"].append(c)
    r = dict(b["resource"][0]); r.update({"src": lang, "group": lang}); b["resource"].insert(len(langs) - 1, r)
    b["groups"][lang] = {"dest": lang}
if kind == "developer":
    for c in b["content"]:
        c["files"] = c["files"] + ["reference/**/*.yml", "reference/**/*.md"]
    b["template"] = ["default", "modern", "template/ContentTemplate", "../theme"]
json.dump(d, open(dest, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
EOF
  }
  guide() {
    local g="$B/$1"; mkdir -p "$g/it-IT/images"
    cp "$REF/index.html" "$g/index.html"
    "$PY" -c 'import json,sys; l=[e for e in json.load(open(sys.argv[1],encoding="utf-8")) if e["url"].strip("./") in sys.argv[3].split(",")]; json.dump(l,open(sys.argv[2],"w",encoding="utf-8"),ensure_ascii=False)' "$REF/locales.json" "$g/locales.json" "$2"
    fill "$g/docfx.json" "$2" "$1"
    printf '# Introduzione\n\nVedi [Configurazione](setup.md).\n\n```al\nprocedure Run()\nbegin\nend;\n```\n' > "$g/it-IT/index.md"
    printf '# Configurazione\n\n[← Introduzione](index.md)\n\n![Schermata](images/a.png)\n' > "$g/it-IT/setup.md"
    printf -- '- name: Introduzione\n  href: index.md\n- name: Configurazione\n  href: setup.md\n' > "$g/it-IT/toc.yml"
    cp "$B/theme/public/app-icon.png" "$g/it-IT/images/a.png"
    case "$2" in *en-US*)
      mkdir -p "$g/en-US/images"
      printf '# Introduction\n\nSee [Setup](setup.md).\n' > "$g/en-US/index.md"
      printf '# Setup\n\n[← Introduction](index.md)\n\n![Screen](images/a.png)\n' > "$g/en-US/setup.md"
      printf -- '- name: Introduction\n  href: index.md\n- name: Setup\n  href: setup.md\n' > "$g/en-US/toc.yml"
      cp "$g/it-IT/images/a.png" "$g/en-US/images/a.png" ;;
    esac
  }
  build() { "$DOCFX" build "$B/$1/docfx.json" 2>&1; echo "exit=$?"; }
  warnings() { printf '%s' "$1" | grep -oE '[0-9]+ warning' | head -n1 | grep -oE '[0-9]+'; }

  guide functional it-IT
  out="$(build functional)"; S="$B/functional/_site"
  check "docfx: Italian-only guide builds" "$out" 'exit=0'
  check "docfx: Italian-only guide has 0 warnings" "$(warnings "$out")" '^0$'
  for f in index.html locales.json it-IT/index.html it-IT/setup.html it-IT/images/a.png \
           public/main.js public/main.css public/app.css public/dsc-nav.js public/al.js public/app-icon.png; do
    [ -f "$S/$f" ] && ok "docfx: _site/$f" || bad "docfx: _site/$f missing"
  done
  check "docfx: theme main.js wins over modern's" "$(cat "$S/public/main.js" 2>/dev/null)" "locales: new URL\('\.\./locales\.json'"
  check "docfx: Italian pages have lang it" "$(cat "$S/it-IT/setup.html" 2>/dev/null)" '<html lang="it"'
  check "docfx: Italian title from fileMetadata" "$(cat "$S/it-IT/setup.html" 2>/dev/null)" 'Guida interna'
  check "docfx: locales.json lists Italian only" "$(cat "$S/locales.json" 2>/dev/null)" '^\[\{"label": "Italiano", "url": "\./it-IT/"\}\]$'
  [ -d "$S/en-US" ] && bad "docfx: no en-US folder before step 4" || ok "docfx: no en-US folder before step 4"

  rm -rf "$B/functional"; guide functional it-IT,en-US
  out="$(build functional)"
  check "docfx: guide with both languages builds" "$out" 'exit=0'
  check "docfx: both languages, 0 warnings" "$(warnings "$out")" '^0$'
  check "docfx: English pages have lang en" "$(cat "$S/en-US/setup.html" 2>/dev/null)" '<html lang="en"'
  check "docfx: English title from fileMetadata" "$(cat "$S/en-US/setup.html" 2>/dev/null)" 'Internal guide'
  check "docfx: locales.json lists both" "$(cat "$S/locales.json" 2>/dev/null)" 'it-IT.*en-US'
  check "docfx: one search index for the site" "$(cat "$S/index.json" 2>/dev/null)" 'en-US/setup.html.*|it-IT/setup.html'

  printf '# Configurazione\n\n[← Introduzione](index.md)\n\n[English](../en-US/setup.md)\n' > "$B/functional/it-IT/setup.md"
  out="$(build functional)"
  check "docfx: a link to the other language folder is InvalidFileLink" "$out" 'InvalidFileLink'

  guide developer it-IT,en-US
  mkdir -p "$B/developer/template/ContentTemplate/public"
  printf 'export default { aldoc: true }\n' > "$B/developer/template/ContentTemplate/public/main.js"
  out="$(build developer)"
  check "docfx: developer guide with aldoc's template builds" "$out" 'exit=0'
  check "docfx: theme main.js wins over aldoc's" "$(cat "$B/developer/_site/public/main.js" 2>/dev/null)" 'dsc-nav\.js'
fi

[ "$FAIL" = 0 ] && echo "ALL OK" || echo "FAILURES"
exit "$FAIL"
