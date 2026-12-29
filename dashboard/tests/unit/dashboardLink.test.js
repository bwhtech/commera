import assert from 'node:assert/strict'
import { test } from 'node:test'
import { clickedDashboardPath } from '../../src/utils/dashboardLink.js'

const ORIGIN = 'https://store.example.com'
globalThis.window = { location: { origin: ORIGIN } }

function link(href, attributes = {}) {
  const url = new URL(href, ORIGIN)
  return {
    localName: 'a',
    origin: url.origin,
    pathname: url.pathname,
    search: url.search,
    hash: url.hash,
    target: '',
    href: url.href,
    hasAttribute: (name) => name in attributes,
    ...attributes,
  }
}

function click(anchor, event = {}) {
  // An island is a shadow root: the event's own target is the island, and only the composed path holds the link.
  const label = { localName: 'span' }
  return {
    button: 0,
    defaultPrevented: false,
    target: { localName: 'div' },
    composedPath: () => [label, anchor, { localName: 'div' }, {}].filter(Boolean),
    ...event,
  }
}

const pathOf = (event) => clickedDashboardPath(event, '/commera')

test('a plain click on a Commera link gives the path the router opens', () => {
  assert.equal(pathOf(click(link('/commera/orders'))), '/orders')
  assert.equal(pathOf(click(link('/commera/orders/SO-1?tab=items#notes'))), '/orders/SO-1?tab=items#notes')
  assert.equal(pathOf(click(link('/commera'))), '/')
  assert.equal(pathOf(click(link('/commera/orders', { target: '_self' }))), '/orders')
})

test('the browser keeps a click that opens a new tab, a window, or a download', () => {
  for (const event of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }]) {
    assert.equal(pathOf(click(link('/commera/orders'), event)), null)
  }
  assert.equal(pathOf(click(link('/commera/orders', { target: '_blank' }))), null)
  assert.equal(pathOf(click(link('/commera/orders', { download: '' }))), null)
})

test('the browser keeps a link to any other page, and a click that is not on a link', () => {
  for (const href of ['/app/sales-order', '/commera-help', 'https://other.example.com/commera/orders', 'mailto:help@example.com']) {
    assert.equal(pathOf(click(link(href))), null, href)
  }
  assert.equal(pathOf(click(null)), null)
})

test('a click the plugin already handled is left alone', () => {
  assert.equal(pathOf(click(link('/commera/orders'), { defaultPrevented: true })), null)
})
