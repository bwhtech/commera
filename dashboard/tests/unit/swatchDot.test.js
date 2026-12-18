import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { semanticColors } from 'frappe-ui/tailwind/tokens'
import { findNode, loadComponent, mount } from '../helpers/mountVue.js'

// Smallest lightness gap that still reads as a visible ring on a 12px dot.
const MIN_RING_CONTRAST = 0.1
// Pages, dialogs and the gray-2 value chips in the attribute list.
const SURFACES = ['base', 'elevation-2', 'gray-2']

test('dark swatches keep a visible ring on dark surfaces', () => {
  const dark = semanticColors.dark
  const ring = ringLightness(dark, ringToken(), 0)
  for (const surface of SURFACES) {
    assert.ok(ring - lightness(dark.surface[surface]) >= MIN_RING_CONTRAST, `ring blends into dark ${surface}`)
  }
})

test('white swatches keep a visible ring on light surfaces', () => {
  const light = semanticColors.light
  const ring = ringLightness(light, ringToken(), 1)
  for (const surface of SURFACES) {
    assert.ok(lightness(light.surface[surface]) - ring >= MIN_RING_CONTRAST, `ring blends into light ${surface}`)
  }
})

function ringToken() {
  const SwatchDot = loadComponent('components/SwatchDot', {})
  const view = mount({ render: () => Vue.h(SwatchDot, { color: '#000000', label: 'Black' }) })
  const dot = findNode(view.root, (node) => node.type === 'span')
  const classes = [dot.props.class].flat(Infinity).filter(Boolean).join(' ').split(' ')
  view.unmount()
  const match = classes.map((name) => name.match(/^border-(outline(?:-alpha)?)-(.+)$/)).find(Boolean)
  assert.ok(match, 'swatch dot has no outline border token')
  return { category: match[1], name: match[2] }
}

// The border paints over the dot's own fill, so a translucent ring is blended with that fill.
function ringLightness(theme, { category, name }, fillLightness) {
  const [l, alpha] = parseOklch(theme[category][name])
  return blend(l, fillLightness, alpha)
}

function lightness(color) {
  return parseOklch(color)[0]
}

function parseOklch(color) {
  const [l, , , alpha = 1] = color.match(/[\d.]+/g).map(Number)
  return [l, alpha]
}

// Browsers blend in gamma-encoded sRGB; oklab lightness of a neutral gray is the cube root of linear luminance.
function blend(top, bottom, alpha) {
  const encoded = alpha * toSrgb(top) + (1 - alpha) * toSrgb(bottom)
  return Math.cbrt(toLinear(encoded))
}

function toSrgb(l) {
  const linear = l ** 3
  return linear <= 0.0031308 ? 12.92 * linear : 1.055 * linear ** (1 / 2.4) - 0.055
}

function toLinear(encoded) {
  return encoded <= 0.04045 ? encoded / 12.92 : ((encoded + 0.055) / 1.055) ** 2.4
}
