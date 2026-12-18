import { loadTranslations } from './data/translation'

if (window.demo_mode && !document.querySelector('script[data-commera-demo-bar]')) {
  const script = document.createElement('script')
  script.src = `/assets/commera/js/commera-demo-bar.js?v=${window.demo_bar_version || 1}`
  script.defer = true
  script.dataset.commeraDemoBar = 'dashboard'
  document.head.appendChild(script)
}

// Modules translate their labels as they load, so the app is imported only once the strings are in.
loadTranslations().then(() => import('./app.js'))
