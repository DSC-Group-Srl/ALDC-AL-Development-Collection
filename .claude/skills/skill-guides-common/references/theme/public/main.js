import { al } from './al.js'
import './dsc-nav.js'

export default {
  configureHljs: (hljs) => {
    hljs.registerLanguage('al', al)
  },
  locales: new URL('../locales.json', import.meta.url).href,
  lunrLanguages: ['en', 'it'],
}
