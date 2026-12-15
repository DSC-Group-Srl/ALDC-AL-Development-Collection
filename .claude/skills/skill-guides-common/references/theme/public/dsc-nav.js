const LABELS = {
  it: { back: 'Torna indietro', title: 'Torna al punto da cui sei partito' },
  en: { back: 'Back', title: 'Go back to where you came from' },
}

function labelsForPageLanguage() {
  const lang = (document.documentElement.lang || 'en').slice(0, 2).toLowerCase()
  return LABELS[lang] || LABELS.en
}

function arrivedFromAnotherPageOfThisSite() {
  if (!document.referrer) return false
  try {
    const from = new URL(document.referrer)
    return from.origin === location.origin && from.pathname !== location.pathname
  } catch {
    return false
  }
}

/**
 * Adds the "Back" link at the top of the article. It returns the reader to the exact point
 * they left, in this page or in the page they came from.
 */
function showBackLink() {
  if (document.querySelector('.dsc-back')) return
  const article = document.querySelector('article') || document.querySelector('main')
  if (!article || history.length < 2) return
  const labels = labelsForPageLanguage()
  const bar = document.createElement('div')
  bar.className = 'dsc-back'
  const link = document.createElement('a')
  link.href = '#'
  link.title = labels.title
  link.textContent = '← ' + labels.back
  link.addEventListener('click', (event) => {
    event.preventDefault()
    history.back()
  })
  bar.appendChild(link)
  article.insertBefore(bar, article.firstChild)
}

/**
 * Shows the "Back" link when the reader arrived from another page of the site, and as soon as
 * they jump to a section of the same page.
 */
function start() {
  if (arrivedFromAnotherPageOfThisSite()) showBackLink()
  window.addEventListener('hashchange', showBackLink)
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start)
else start()

const LOCALES_URL = new URL('../locales.json', import.meta.url).href

/**
 * Returns the base URL of the locale the current page belongs to: the longest entry of locales.json that
 * prefixes the page URL. Null when the site has no locales.json or the page is under none of them.
 */
async function currentLocaleBase() {
  try {
    const response = await fetch(LOCALES_URL)
    if (!response.ok) return null
    const locales = await response.json()
    const page = location.href.toLowerCase()
    let best = null
    for (const locale of locales) {
      const base = new URL(locale.url, LOCALES_URL).href.toLowerCase()
      if (page.startsWith(base) && (!best || base.length > best.length)) best = base
    }
    return best
  } catch {
    return null
  }
}

/**
 * Rewrites the result count after the other language's results are hidden, with the template's own wording.
 */
function showResultCount(results, shown) {
  const summary = results.querySelector('.search-list')
  const query = new URLSearchParams(location.search).get('q') || document.getElementById('search-query')?.value || ''
  if (!summary || !query) return
  const template = document.querySelector(`meta[name="${shown ? 'loc:searchResultsCount' : 'loc:searchNoResults'}"]`)
  const text = template?.content.replace('{count}', String(shown)).replace('{query}', query)
  if (text && summary.textContent !== text) summary.textContent = text
}

/**
 * Hides the search results that belong to another language: docfx writes one search index for the whole site.
 */
async function keepSearchInCurrentLanguage() {
  const results = document.getElementById('search-results')
  if (!results) return
  const base = await currentLocaleBase()
  if (!base) return
  const hideOtherLanguages = () => {
    let shown = 0
    for (const link of results.querySelectorAll('a[href]')) {
      if (link.closest('.pagination')) continue
      const item = link.closest('.sr-item') || link.parentElement
      const inCurrentLanguage = link.href.toLowerCase().startsWith(base)
      item.style.display = inCurrentLanguage ? '' : 'none'
      if (inCurrentLanguage) shown++
    }
    showResultCount(results, shown)
  }
  new MutationObserver(hideOtherLanguages).observe(results, { childList: true, subtree: true })
  hideOtherLanguages()
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', keepSearchInCurrentLanguage)
else keepSearchInCurrentLanguage()
