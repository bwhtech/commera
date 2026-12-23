import { openSettings } from '../ia/settings'
import { useMethodAction } from './api'
import { openAppearancePicker } from '../ia/appearancePicker'
import { openLanguagePicker } from '../ia/languagePicker'
import { canOpenSettings, isAdmin } from './boot'
import { __ } from './translation'

// The storefront is served by this same site, so it is the origin's root — a
// bare '/' redirects to the shopper's language.
function openStorefront() {
  window.open('/', '_blank', 'noopener')
}

// What the desktop store menu and the phone's More sheet both offer: the things that
// are about the account, not about the page you are on.
export function useAccountMenu() {
  const logoutAction = useMethodAction('logout', { quiet: true })

  // `location.replace`, not router push: the server cleared the session cookie,
  // so keeping the in-memory shell would 403 behind a logged-in screen.
  async function logout() {
    // Redirect either way: a failed logout may still have cleared the session,
    // and landing on /login lets the merchant retry instead of being stranded.
    await logoutAction.submit().catch(() => {})
    window.location.replace('/login')
  }

  // Appearance and language belong to this browser/user, so staff without Settings can pick them.
  const appearanceItem = { label: __('Appearance'), icon: 'lucide-sun-moon', onClick: openAppearancePicker }
  const languageItem = { label: __('Language'), icon: 'lucide-languages', onClick: openLanguagePicker }
  const logoutItem = { label: __('Log out'), icon: 'lucide-log-out', onClick: logout }
  const settingsItem = { label: __('Settings'), icon: 'lucide-settings', onClick: () => openSettings() }
  if (!isAdmin) return [...(canOpenSettings ? [settingsItem] : []), appearanceItem, languageItem, logoutItem]

  return [
    settingsItem,
    appearanceItem,
    languageItem,
    { label: __('View storefront'), icon: 'lucide-external-link', onClick: openStorefront },
    logoutItem,
  ]
}
