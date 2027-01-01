import { computed, ref } from 'vue'
import { useStorage } from '@vueuse/core'
import { releases } from 'virtual:latest-release'
import { __ } from '../data/translation'
import { currentUser, direction, isAdmin, language } from '../data/boot'

// The tour uses short, translated captions. New entries can use the website copy until curated.
const highlights = {
  'v16.0.0-rc.6': {
    demo: 'gift',
    title: __('Sell gift cards'),
    summary: __('Shoppers can send a gift card by email today or schedule it for a birthday. Track balances in Gift cards.'),
  },
  'v16.0.0-rc.5': {
    demo: 'stock',
    title: __('Set low-stock levels by variant'),
    summary: __('Set a higher limit for popular sizes. Check Low stock to see what needs restocking.'),
  },
  'v16.0.0-rc.4': {
    demo: 'funnel',
    title: __('See where shoppers drop off'),
    summary: __('With Frappe Insights installed, open Storefront analytics to see how many visits turn into purchases.'),
  },
}

export const updates = releases.map((release) => {
  const highlight = highlights[release.version]
  return highlight
    ? { ...release, ...highlight, language, direction }
    : { ...release, language: 'en', direction: 'ltr' }
})
export const latestRelease = updates[0]

const seen = useStorage(`commera:whats-new:${currentUser}`, '')
export const showReleaseNotice = computed(() => isAdmin && latestRelease && seen.value !== latestRelease.version)
export const whatsNewOpen = ref(false)

export function dismissRelease() {
  seen.value = latestRelease.version
}
