// Tailwind v3 does not merge `content` from a preset, and frappe-ui's own list
// covers surfaces this app's globs missed — the experimental CommandPalette
// among them, which is why its padding classes were never generated.
import { readFileSync } from 'node:fs'
import frappeUIPreset, { content as frappeUIContent } from 'frappe-ui/tailwind'
import { readPluginApps, sourceDirOf } from './pluginApps.js'

// Apps name their sidebar icon in Python, which no content glob scans.
const pluginIcons = JSON.parse(readFileSync(new URL('../commera/sdk/plugin_icons.json', import.meta.url), 'utf8'))

/** @type {import('tailwindcss').Config} */
export default {
  presets: [frappeUIPreset],
  // Plugins ship no CSS: their classes join this one stylesheet, so a plugin's `hidden` never lands after `sm:block`.
  content: [
    ...frappeUIContent,
    './index.html',
    './src/**/*.{vue,js,ts,jsx,tsx}',
    // Shared Frappe components (timeline, composer) ship as source, so their classes are scanned too.
    './node_modules/@framework/ui/src/**/*.{vue,js,ts}',
    ...readPluginApps().map((app) => `${sourceDirOf(app)}/**/*.{vue,js,ts}`),
  ],
  safelist: pluginIcons.map((name) => `lucide-${name}`),
  plugins: [
    // For something hidden until hover, which must stay visible on a screen that cannot hover.
    ({ addVariant }) => addVariant('can-hover', '@media (hover: hover) and (pointer: fine)'),
  ],
  theme: {
    extend: {
      // Named so motion reads `ease-out-strong` instead of a bezier pasted per class. Out is for
      // anything entering or answering a press; in-out for something already on screen moving.
      transitionTimingFunction: {
        'out-strong': 'cubic-bezier(0.23, 1, 0.32, 1)',
        'in-out-strong': 'cubic-bezier(0.77, 0, 0.175, 1)',
        spring: 'cubic-bezier(0.34, 1.56, 0.64, 1)',
      },
    },
  },
}
