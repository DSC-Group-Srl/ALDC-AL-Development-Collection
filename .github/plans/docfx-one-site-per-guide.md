# Spec — one docfx site per guide, with both languages

**Status:** PROPOSED (2026-12-15). Not implemented.
**Scope:** `claude-plugin/skills/skill-guides-common`, `skill-functional-docfx`, `skill-customer-docfx`,
`skill-aldoc`, `skill-developer-docfx`, `skill-al-go-workflows`, the documentation agents, `tools/docs/`;
the `FunctionalDocs.yaml` workflow and a new `PublishGuides.yaml` workflow in the AL-Go templates
`DSC-Group-Srl/al-pte` and `DSC-Group-Srl/al-appsource`; a GITCloner menu function that migrates the app repos
that already have guides.

## 1. Why

- Today every guide is two docfx sites: `guides/<guide>/it-IT/docfx.json` and `guides/<guide>/en-US/docfx.json`,
  each with its own copy of the theme. The reader has no way to switch language.
- The partner guide is inconsistent. `skill-aldoc` asks the Italian articles to link the reference at
  `../en-US/reference/…`, which only works if both sites are hosted side by side, which never happens. Until then
  agents must write object names without a link. aldoc has no language option, so there is no Italian reference.
- docfx 2.82.0 (2026-12-04, dotnet/docfx#11212) adds a locale selector to the `modern` template and builds one
  folder per locale from one `docfx.json` with content groups (docs: `docs/docs/locales.md` in dotnet/docfx).

## 2. What was tested (2026-12-15, docfx 2.82.0, aldoc 30.0.44 net10.0)

| Test | Result |
|---|---|
| dscgroup-base internal guide as one site, two groups | builds, 0 warnings |
| Locale selector, page exists in the other language | opens the same page (`it-IT/setup.html` → `en-US/setup.html`) |
| Locale selector, page missing in the other language | opens that language's home page |
| `_lang` and `_appTitle` per language through `fileMetadata` | `<html lang="it">` / `"en"`, Italian / English title |
| Search | **one index for the whole site**: an Italian word on an English page lists Italian pages |
| aldoc reference of dyna-ai-translator-v2 built with 2.81 vs 2.82 | 146 pages, article HTML identical |
| dyna-ai-translator-v2 partner guide as one site, reference in both languages | builds, 0 warnings, 0 errors; selector works on reference pages; AL highlighting works |
| `locales: '../locales.json'` in `main.js` | **breaks on nested pages**: resolved against the page URL, not the script |
| aldoc build without `aldoc.json` in the output folder | 18 `UidNotFound` warnings: base-app objects marked internal instead of external |

Microsoft's aldoc page still says "only works with DocFx 2.70.0 or lower". We already run 2.81 and the test above
shows 2.82 renders the same reference; the statement is out of date for our use.

## 3. Target layout

Same for the three guides. The language folders do not move: every tool that reads them keeps working.
The theme is one copy per repo, shared by the three guides.

```
guides/
├── theme/              the shared theme, one copy per repo, never edited by hand (see §3.1)
│   └── public/         main.css, main.js, dsc-nav.js, al.js, <app-icon>.png
└── <guide>/
    ├── docfx.json      one build, one content group per language
    ├── locales.json    the languages the selector offers
    ├── index.html      redirects to ./it-IT/
    ├── template/       developer guide only: aldoc's ContentTemplate, unchanged
    ├── it-IT/          index.md, toc.yml, *.md, images/ — unchanged
    └── en-US/          same, once the PM has validated the Italian (see §6)
```

### 3.1 Where the theme lives

- **Master copy:** `claude-plugin/skills/skill-guides-common/references/theme/`. Every change to the theme is made
  there.
- **In each repo:** `guides/theme/`, a copy of the master. The scaffold of the first guide writes it; the GITCloner
  function (§8) writes or refreshes it in every repo. Builds need nothing outside the repo: local, CI, Code Reader.
- Each guide points to it: `"template": ["default", "modern", "../theme"]`. The developer guide puts aldoc's
  template first: `["default", "modern", "template/ContentTemplate", "../theme"]`, so our `main.js` and
  `main.css` win over aldoc's.
- `al.js` (AL highlighting, from aldoc's template) is part of the theme, so AL code blocks are coloured in every
  guide. To verify with a test build before the skills are written.
- Per-repo colours: `main.css` keeps its `:root` and `[data-bs-theme="dark"]` variables; a repo that needs other
  colours overrides them in `guides/theme/public/app.css`, which `main.css` imports and the refresh never
  overwrites.

Developer guide, both language folders also hold `aldoc.json` (written by `aldoc init`, copied to the other
language) and the generated `reference/`. `_site/` and `reference/` are never edited and never committed.

### docfx.json (functional and customer)

```json
{
  "build": {
    "content": [
      { "files": ["**/*.md", "**/toc.yml"], "src": "it-IT", "dest": ".", "group": "it-IT" },
      { "files": ["**/*.md", "**/toc.yml"], "src": "en-US", "dest": ".", "group": "en-US" }
    ],
    "resource": [
      { "files": ["images/**"], "src": "it-IT", "dest": ".", "group": "it-IT" },
      { "files": ["images/**"], "src": "en-US", "dest": ".", "group": "en-US" },
      { "files": ["index.html", "locales.json"] }
    ],
    "groups": { "it-IT": { "dest": "it-IT" }, "en-US": { "dest": "en-US" } },
    "output": "_site",
    "globalMetadata": {
      "_appName": "[App Name]",
      "_appFooter": "&copy; DSC Group Srl",
      "_appLogoPath": "public/[app-icon].png",
      "_appFavIconPath": "public/[app-icon].png",
      "_enableSearch": true,
      "_disableNextArticle": true
    },
    "fileMetadata": {
      "_lang": { "it-IT/**": "it", "en-US/**": "en" },
      "_appTitle": { "it-IT/**": "[App] — [titolo]", "en-US/**": "[App] — [title]" }
    },
    "template": ["default", "modern", "../theme"],
    "markdownEngineName": "markdig",
    "disableGitFeatures": true
  }
}
```

Developer guide: the content `files` add `"reference/**/*.yml", "reference/**/*.md"`, and `template` is
`["default", "modern", "template/ContentTemplate", "../theme"]`.

### main.js (in `guides/theme/public/`)

```js
import { al } from './al.js'
import './dsc-nav.js'

export default {
  configureHljs: (hljs) => {
    hljs.registerLanguage('al', al)
  },
  locales: new URL('../locales.json', import.meta.url).href,
  lunrLanguages: ['en', 'it'],
}
```

- The manifest address is built from the script's own URL, so it works on nested pages and under any host prefix
  (Code Reader serves the site under `/docs/<repo>/<tag>/<exp>/<sig>/`).

### locales.json

```json
[
  { "label": "Italiano", "url": "./it-IT/" },
  { "label": "English", "url": "./en-US/" }
]
```

URLs are relative to the manifest, so the site works on any host and path.

## 4. Changes to the shared script

`dsc-nav.js` gets one more job: **search shows only the current language.**

- docfx writes one `index.json` for the site.
- The script hides search results whose link is not under the current page's locale folder.
- It finds the locale folder from `locales.json` (the longest entry URL that prefixes the page URL), the same way
  the selector does.
- The "Back" link keeps reading `<html lang>`.

## 5. The partner guide (fixes the mismatch)

- aldoc runs once per language folder:
  `aldoc build --source <app> --output guides/developer/it-IT` and the same for `en-US`. Both folders need
  `aldoc.json`, or base-app references are reported as missing.
- The Italian site gets the reference too: same English text (from the XML comments), Italian page frame. Its
  `toc.yml` entry is `Riferimento (in inglese)` → `reference/<app-folder>/toc.yml`.
- Italian articles link objects at `reference/<app-folder>/…`, exactly like the English ones. No cross-site links,
  no "name the object without a link" rule.
- A link from one language folder to the other is not allowed: docfx validates each group on its own and reports
  `InvalidFileLink`.
- PTE internals (`skill-developer-docfx`) follow the same layout.
- The empty `<title>` on reference pages comes from aldoc's template and is not changed here.

## 6. Language rules and the four-step process

The process in `skill-guides-common` does not change. Only the build changes.

| State | `en-US/` folder | `docfx.json` groups | `locales.json` |
|---|---|---|---|
| `proposed`, `draft`, `validated` (first time) | absent | it-IT only | Italiano only |
| `final` | present | it-IT + en-US | both |
| refresh (`draft` again after `final`) | present, may be behind | both | both |

- During a refresh the English pages may be behind. The selector already handles a page missing in English
  (opens the English home).
- Adding the en-US group and the English entry is part of step 4, done by the same agent that writes the
  translation.

## 7. Files to change

### Plugin (ALDC-AL-Development-Collection, `claude-plugin/`)

| File | Change |
|---|---|
| `skills/skill-guides-common/SKILL.md` | layout, "docfx: one base for every site", ports (one per guide), Languages (partner guide), §6 table |
| `skills/skill-guides-common/references/docfx-base.json` | the shape in §3 |
| `skills/skill-guides-common/references/{main.css,main.js,dsc-nav.js}` | move to `references/theme/public/`; `main.js` as in §3, `dsc-nav.js` with the search filter (§4), `al.js` added, `main.css` imports `app.css` |
| new `references/locales.json`, `references/index.html` | the two root files |
| `skills/skill-functional-docfx/SKILL.md` | scaffold, build and serve commands, checklist |
| `skills/skill-customer-docfx/SKILL.md` | same |
| `skills/skill-aldoc/SKILL.md` | layout, aldoc per language, `aldoc.json`, Italian reference, toc entry, links |
| `skills/skill-developer-docfx/SKILL.md` | same for PTE internals |
| `skills/skill-al-go-workflows/SKILL.md` | the Functional docs workflow row |
| `agents/al-documentation-conductor.md`, `al-documentation-subagent.md`, `al-conductor.md` | paths and build commands |
| `commands/al-docs-capture.md`, `al-spec-create.md`, `skill-demo-data`, `skill-functional-docx` | only where they name a per-language `docfx.json` |
| `tools/docs/test_docs.sh` | builds the new shape; requires docfx ≥ 2.82 |
| `tools/docs/check_guide_parity.py`, `check_customer_guide.py` | no change expected; add `theme` to the skipped folders |

### Templates (`DSC-Group-Srl/al-pte`, `DSC-Group-Srl/al-appsource`)

New repos get the new layout from the template; existing repos get it from the GITCloner function (§8).

Template Sync (`DSC-Group-Srl/actions-template-sync`, merge `-X theirs` with no merge base) **does** carry every
template file to existing repos unless the repo's own `.templatesyncignore` lists it. So:

- the templates' `.templatesyncignore` lists the per-app guide files (`guides-status.json`, each guide's
  `docfx.json`, `locales.json` and `it-IT`, `guides/theme/public/app.css`);
- the GITCloner migration adds the same lines to each migrated repo's `.templatesyncignore`, in the same commit,
  **before** the template changes are merged; otherwise the next sync PR replaces real guides with placeholders;
- the theme and both workflows reach every repo through the sync, which also refreshes the theme later.
- The workflow runs aldoc as `al doc build` (the `Microsoft.Dynamics.BusinessCentral.Development.Tools` tool's
  command); the skills call `aldoc.exe` from the same package. Same tool, same output.

Both templates today scaffold the old layout: `guides/functional/{it-IT,en-US}/.gitkeep` (al-appsource also
`guides/developer/en-US/.gitkeep`), with `README.md` and `CLAUDE.md` that describe one site per language and no
customer guide.

| File | al-appsource | al-pte |
|---|---|---|
| `guides/theme/` | master copy of the theme | same |
| `guides/functional/` | `docfx.json`, `locales.json`, `index.html`, `it-IT/` (`index.md`, `toc.yml`) | same |
| `guides/customer/` | same shape | not scaffolded (a PTE gets one only on request) |
| `guides/developer/` | same shape; `template/` comes from `aldoc init` | same shape (PTE internals) |
| `guides/guides-status.json` | all three guides `proposed` | functional and developer `proposed` |
| `guides/.gitignore` | add `**/reference/`, `**/aldoc.json` is kept | same |
| `guides/README.md`, `guides/CLAUDE.md` | rewritten: the three guides, one site per guide, the theme, what is published | same, without the customer guide and publishing |
| `.github/workflows/FunctionalDocs.yaml` | one build per guide, docfx 2.82 on .NET 10, same zip paths | same |
| `.github/workflows/PublishGuides.yaml` | new, §9 | **not added**: publishing is for AppSource apps only |
| `guides/publish.json` | not scaffolded: only for apps already published under another folder name | — |

- The scaffold has no `en-US/` folder and lists only Italian in `docfx.json` and `locales.json`: English is added at
  step 4 (§6). The old `.gitkeep` placeholders in `en-US/` go.
- `FunctionalDocs.yaml` accepts both layouts until every repo is migrated.
- The DSC AL/BC repository standard (§4.5, quoted by the al-appsource `guides/README.md`) still requires
  `functional/it-IT/`, `functional/en-US/` and `developer/en-US/`. Its wording needs the same update; it is not in
  this repo.

### GITCloner (`DSC-Group-Srl/git-cloner`)

New menu function, §8.

### Not changed

- Code Reader: reads `guides/functional/<lang>/*.md` and links `<lang>/<page>.html` in the zip. Both stay.
- bc-tutorial-kit: reads `guides/functional/<lang>/`. Stays.

## 8. Migration of existing repos — GITCloner menu function

A new GITCloner function, "Migra le guide a un sito per guida" (CLI and menu), run **once** by the user with
their own GitHub login.

**Which repos:** every DSC-Group-Srl repo whose `main` has `guides/functional`, `guides/customer` or
`guides/developer` with a per-language `docfx.json`. Whether GitHub Actions is enabled on the repo does not
matter: the function works on git only. Repos already migrated (`guides/<guide>/docfx.json` present) are skipped.

**Per repo:**

1. Clone or fetch, check out `main`, fast-forward to `origin/main`. A local clone with uncommitted changes or
   local commits is skipped and reported.
2. For each guide: read the per-language `docfx.json` files and keep `_appName`, `_appTitle` and the logo.
3. Write `guides/theme/` from the master copy (the GITCloner release bundles it), moving the app icon from the
   old `public/` and any colour changes from the old `main.css` into `app.css`.
4. Write each guide's root `docfx.json`, `locales.json` and `index.html`; the languages are the folders that
   exist.
5. Delete the per-language `docfx.json`, `public/` and the old copies of the theme. Developer guide: move
   `template/` from `en-US/` to the guide root, copy `aldoc.json` to every language folder that has a reference.
6. Build each guide with docfx 2.82. A build error: the repo is reset, skipped and reported.
7. Update `.github/workflows/FunctionalDocs.yaml` to the new version; in AppSource repos only, add
   `PublishGuides.yaml` (§9). Refresh `guides/README.md`, `guides/CLAUDE.md` and `guides/.gitignore` from the
   template of the repo's type.
8. One commit on `main`, message `docs: one docfx site per guide [skip ci]`, and push. No branch, no pull
   request. `[skip ci]` keeps the push from starting a build in every repo.
9. A push refused by branch protection or a ruleset: reported, nothing forced, the local commit stays for a
   manual push.

**Report at the end:** migrated, already migrated, skipped (and why), failed builds. Also written to a file under
GITCloner's log folder.

**Dry run first:** the same function with "solo verifica" does steps 1–6 in a temporary folder and pushes nothing.

**Later updates of the theme:** a second option of the same menu, "Aggiorna il tema delle guide", rewrites
`guides/theme/` (never `app.css`) and commits the same way.

Local count (2026-12-15):

- functional: 35 language sites in 65 repos
- customer: 3 in 2 repos
- developer: 16 in 64 repos

## 9. Publishing the customer and partner guides to dsc-group.net

The internal guide stays private: Code Reader keeps reading it from the repo and the release zip, and the
consultants' agents keep citing it. The customer guide and the partner guide are for outside readers and
AppSource, so a new workflow publishes them to DSC's website over FTP on every release.

### Workflow `PublishGuides.yaml` (custom file in `al-appsource` only)

For now only AppSource apps publish guides. The workflow ships only with the al-appsource template, and the
GITCloner function adds it only to AppSource repos.

| | |
|---|---|
| Triggers | `release: published`; `workflow_run` of `' Create release'` (completed, success); `workflow_dispatch` with an optional tag — the same triggers as `FunctionalDocs.yaml` |
| Runner | `vars.FUNCTIONAL_DOCS_RUNNER`, default self-hosted, like `FunctionalDocs.yaml` |
| Checkout | the release tag |
| Never blocks a release | every step `continue-on-error`, errors become warnings |

**What it publishes:**

| Guide | Published when |
|---|---|
| Customer (`guides/customer/`) | the app is Global (AppSource) **and** `guides-status.json` says `customer.state = final` |
| Partner (`guides/developer/`) | the app is Global **and** `developer.state = final` |
| Internal (`guides/functional/`) | never |

A PTE repo publishes nothing: its developer guide describes a customer's implementation and its customer guide
is the customer's own. The workflow is not in PTE repos; as a second guard it still checks the app type
(`.github/AL-Go-Settings.json` `type`, the method of `skill-guides-common`) and does nothing for a PTE.

**Steps:**

1. Folder name: `guides/publish.json` `folder` when present, otherwise `name` from `app/app.json` with every
   character that is not a letter, a digit or `-` removed (`Dyna AI Translator v2` → `DynaAITranslatorv2`).
   The server is case-sensitive (`/docs/DynaARX/` works, `/docs/DynaArx/` is 404), so the name is used exactly.
   `publish.json` exists for apps already published under another name: Dyna ARX W1 is `{ "folder": "DynaARX" }`.
2. Build each guide to publish with docfx 2.82 (.NET 10). The partner guide runs `aldoc build` for each language
   first, on the `.app` of the release.
3. Upload over FTPS (explicit TLS) to `<FolderName>/customer/` and `<FolderName>/developer/`, mirroring the
   built `_site`: files no longer in the site are deleted on the server, only inside that guide's folder. The FTP
   account's root is the public `/docs/` folder.
4. Write `<FolderName>/index.html`, a redirect to `customer/it-IT/`.
5. Notice with the public URL of each guide.

**Public URLs:** `https://dsc-group.net/docs/<FolderName>/<guide>/<lang>/`, the same shape used today
(`/docs/DynaARX/developer/en-US/`). The partner guide keeps its folder name `developer`, so its links do not change.

**Organization secrets and variables (names):**

| Name | Kind | Content |
|---|---|---|
| `DSC_GUIDES_FTP_SERVER` | secret | FTP host |
| `DSC_GUIDES_FTP_USERNAME` | secret | the account restricted to the guides folder |
| `DSC_GUIDES_FTP_PASSWORD` | secret | its password |
| `DSC_GUIDES_BASE_URL` | variable | `https://dsc-group.net/docs` |

Secrets are org-level, available to the repos of the templates. The workflow never prints them; the FTP step gets
them only through `env`/`with`.

**FTP action:** a maintained action pinned by commit SHA (candidate `SamKirkland/FTP-Deploy-Action`, which
supports FTPS, a server folder and deleting removed files), checked at implementation time; or `lftp mirror` if
the runner has it.

**AppSource:** once a guide is published, `app.json` `help` and `contextSensitiveHelpUrl` can point to
`<DSC_GUIDES_BASE_URL>/<FolderName>/customer/it-IT/`. Changing them stays a decision per app;
`skill-customer-docfx` § *Publishing and AppSource* is updated to say where the site is.

## 10. Acceptance

- [ ] dscgroup-base (functional) and dyna-ai-translator-v2 (developer) migrated and built with 0 warnings.
- [ ] Selector: same page when it exists, home page otherwise, on top-level and on reference pages.
- [ ] Search on an English page shows only English pages, and the same for Italian.
- [ ] "Back" link: Italian label on Italian pages, English label on English pages.
- [ ] The `FunctionalDocs.yaml` zip opens through a Code Reader `docs_link` and the selector works there.
- [ ] `check_guide_parity.py` and `check_customer_guide.py` give the same result before and after migration.
- [ ] `test_docs.sh` passes.
- [ ] GITCloner dry run on all repos lists the expected repos and builds every guide; then the real run on
      dscgroup-base and dyna-ai-translator-v2 first.
- [ ] `PublishGuides.yaml` on a test release of dyna-ai-translator-v2 uploads `DynaAITranslatorv2/customer/` and
      `/developer/`, the pages open from the public URL, the selector and search work there.
- [ ] A PTE repo and a guide not in state `final` publish nothing.

## 11. Open points

- docfx#11235 (fallback page at build time, `hreflang`, localized sitemap) is approved but not released. Not needed;
  pick it up when it ships.
- The theme's own UI strings ("In this article", "Filter by title") are English in both languages. A per-group
  `token.json` is not supported. Accept, or translate them at runtime from `dsc-nav.js`. Proposed: accept.
- AppSource `help` / `contextSensitiveHelpUrl` depth: `.../docs/<Folder>/customer/it-IT/` has four path levels; if
  AppSourceCop rejects it, use `https://dsc-group.net/docs/<Folder>/`, which redirects there. To confirm on the
  first app that adopts it.
- **DynaARX's internal guide is public today** at `/docs/DynaARX/functional/{it-IT,en-US}/` (checked
  2026-12-15: 200). Decided: the user removes it by hand later. The workflow never touches `functional/`.
