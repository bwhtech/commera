import { openSettings } from '../ia/settings'
import { useMethodAction } from './api'
import { openAppearancePicker } from '../ia/appearancePicker'
import { openLanguagePicker } from '../ia/languagePicker'
import { canOpenSettings, isAdmin } from './boot'
import { hostBoot, logoutRedirectUrl, storefrontHref, storesUrl } from './host'
import { __ } from './translation'

// Opens the Storefront origin (either this origin or the mounted Store's dedicated Storefront host).
function openStorefront() {
  window.open(storefrontHref('/'), '_blank', 'noopener')
}

function openStores() {
  if (storesUrl) window.location.assign(storesUrl)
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
    await hostBoot.forgetUser?.().catch(() => {})
    window.location.replace(logoutRedirectUrl())
  }

  // Appearance and language belong to this browser/user, so staff without Settings can pick them.
  return [
    storesUrl && { label: __('Switch store'), icon: 'lucide-arrow-left-right', onClick: openStores },
    canOpenSettings && { label: __('Settings'), icon: 'lucide-settings', onClick: () => openSettings() },
    { label: __('Appearance'), icon: 'lucide-sun-moon', onClick: openAppearancePicker },
    { label: __('Language'), icon: 'lucide-languages', onClick: openLanguagePicker },
    isAdmin && { label: __('View storefront'), icon: 'lucide-external-link', onClick: openStorefront },
    { label: __('Log out'), icon: 'lucide-log-out', onClick: logout },
  ].filter(Boolean)
}
