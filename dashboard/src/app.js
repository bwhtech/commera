import { createApp } from 'vue'
import { FrappeUI, frappeRequest, setConfig, toast, useColorScheme } from 'frappe-ui'
import { router } from './router'
import { applyDocumentDirection } from './data/boot'
import { showToastsAsText } from './data/plainToasts'
import { __, translation } from './data/translation'
import { scrollFade } from './utils/scrollFade'
import { installTelemetry } from './telemetry'
import { getSocket } from './socket'
import './style.css'
import App from './App.vue'

// Restores the saved light/dark preference before the first paint. Settings →
// Appearance writes it; this reads it back.
useColorScheme()

// The session's language/direction rides the boot payload (see data/boot.js)
// rather than being guessed from the browser, same as the rest of the shell.
applyDocumentDirection()

// The shared Frappe components read through frappe-ui resources, which need Frappe's request format.
setConfig('resourceFetcher', frappeRequest)
// The shared components translate through Frappe's global `__`, as Desk pages do.
globalThis.__ = __
showToastsAsText(toast)

const app = createApp(App)
app.config.globalProperties.$socket = getSocket()
app.use(router)
app.use(FrappeUI)
app.use(translation)
installTelemetry(app, router)
app.directive('scroll-fade', scrollFade)
app.mount('#app')
