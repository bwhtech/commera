import { usePageQuery } from './pageWidth.js'

// Below Tailwind's `sm` breakpoint, which is where the app swaps between the
// mobile and desktop layouts.
const MOBILE_QUERY = '(max-width: 639.98px)'

// A route's or a plugin page's `fullscreen`: true at every size, 'mobile' on phones only.
export function isFullscreenAt(fullscreen, isMobile) {
  return fullscreen === 'mobile' ? isMobile : Boolean(fullscreen)
}

export function useIsMobile() {
  return usePageQuery(MOBILE_QUERY)
}
