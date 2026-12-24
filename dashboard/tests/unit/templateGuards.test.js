import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { parse } from '@vue/compiler-sfc'

const template = (path) =>
  parse(readFileSync(new URL(`../../src/${path}.vue`, import.meta.url), 'utf8')).descriptor.template.content

test('India GST reads erp_settings only through optional chaining, since a store may have none', () => {
  assert.doesNotMatch(template('components/settings/IndiaGstSettings'), /erp_settings\.(?!\?)/)
  assert.match(template('components/settings/IndiaGstSettings'), /v-if="india\.erp_settings\?\.url"/)
})

test('every item row on an order is priced in the order currency', () => {
  const rows = template('pages/OrderDetail').match(/<FulfilmentItemRow[\s\S]*?\/>/g)
  assert.ok(rows.length >= 2)
  for (const row of rows) assert.match(row, /:currency="order\.currency"/)
})

test('the quote page uses the current Dialog API and no hand-rolled leave dialog', () => {
  const quote = template('pages/QuoteDetail')
  const dialogs = quote.match(/<Dialog[\s\S]*?>/g)
  assert.equal(dialogs.length, 1)
  assert.doesNotMatch(dialogs[0], /:options=/)
  assert.doesNotMatch(quote, /#body-content|leaveOpen/)
  assert.match(quote, /v-model:open="declineOpen"/)
})
