import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { FlowIcon, ShippingIcon } from '../../src/ia/moduleIcons.js'
import { NAV_ITEMS, REPORTS } from '../../src/ia/navItems.js'

const sprite = readFileSync(new URL('../../../commera/public/icons/module-icons.svg', import.meta.url), 'utf8')

test('each core navigation icon resolves to a unique soft symbol and inherits its size', async () => {
  const destinations = [
    ...Object.values(NAV_ITEMS),
    ...REPORTS,
    { label: 'Flow', icon: FlowIcon },
    { label: 'Shipping', icon: ShippingIcon },
  ]
  const used = new Set()
  for (const { label, icon } of destinations) {
    const svg = await renderToString(h(icon, { class: 'size-4' }))
    assert.match(svg, /<svg [^>]*class="size-4"/, label)
    assert.match(svg, /aria-hidden="true"/, label)
    const id = svg.match(/<use href="#(icon-commera-[a-z-]+-soft)"/)?.[1]
    assert.ok(id, label)
    assert.equal(sprite.split(`id="${id}"`).length, 2, label)
    assert.ok(!used.has(id), label)
    used.add(id)
  }
})
