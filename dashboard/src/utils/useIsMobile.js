import { useMediaQuery } from '@vueuse/core'

// Below Tailwind's `sm` breakpoint, which is where the app swaps between the
// mobile and desktop layouts. A media query beats a resize listener: the browser
// only notifies on a breakpoint crossing, not on every frame of a drag-resize.
const MOBILE_QUERY = '(max-width: 639.98px)'

// A route's or a plugin page's `fullscreen`: true at every size, 'mobile' on phones only.
export function isFullscreenAt(fullscreen, isMobile) {
  return fullscreen === 'mobile' ? isMobile : Boolean(fullscreen)
}

export function useIsMobile() {
  return useMediaQuery(MOBILE_QUERY)
}
