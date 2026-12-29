const COOKIE = 'preview_theme'

function openStore() {
  return window.open('/', '_blank')
}

export function viewLiveTheme() {
  document.cookie = `${COOKIE}=; path=/; max-age=0`
  openStore()
}

export async function previewTheme(theme, saveDraft) {
  const tab = window.open('', '_blank')
  if (!(await saveDraft())) {
    tab?.close()
    return
  }
  document.cookie = `${COOKIE}=${encodeURIComponent(theme)}; path=/; samesite=lax`
  if (tab) tab.location.href = '/'
  else openStore()
}
