import { createApp } from 'vue'
import { FrappeUI, useColorScheme } from 'frappe-ui'
import { router } from './router'
import { applyDocumentDirection } from './data/boot'
import { translation } from './data/translation'
import { scrollFade } from './utils/scrollFade'
import { installTelemetry } from './telemetry'
import './style.css'
import App from './App.vue'

// Restores the saved light/dark preference before the first paint. Settings →
// Appearance writes it; this reads it back.
useColorScheme()

// The session's language/direction rides the boot payload (see data/boot.js)
// rather than being guessed from the browser, same as the rest of the shell.
applyDocumentDirection()

const app = createApp(App)
app.use(router)
app.use(FrappeUI)
app.use(translation)
installTelemetry(app, router)
app.directive('scroll-fade', scrollFade)
// Mounted once the first route has resolved, which waits for that page's lazy chunk. Mounted earlier,
// the shell painted for START_LOCATION (`/`): Home lit, every sidebar group shut and no page header,
// then repainted for the real route, so the highlight jumped, Analytics opened 90px under the cursor
// and the content area dropped 48px. `finally`: a failed first navigation still needs a shell.
router.isReady().finally(() => app.mount('#app'))
