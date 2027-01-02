import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  AUTOMATION_DOCTYPE_QUERY,
  DOCTYPE_FILTER_OPTIONS,
  DOCTYPE_LABELS,
  EVENT_LABELS,
  TEMPLATE_CATEGORIES,
  automationMetaLine,
  doctypeLabel,
  filterTemplates,
  runCountLabel,
  runRecordRoute,
  runStatusLabel,
  runStatusTheme,
  stepCountLabel,
  templateCategoryLabel,
  templateCategoryOptions,
  templateDescription,
  templateIcon,
  templateTitle,
  triggerHeadline,
  triggerSummary,
} from '../../src/components/automations/automationView.js'
import { shortDateTime } from '../../src/data/format.js'

test('triggerSummary formats custom events, field changes, and standard triggers', () => {
  assert.equal(
    triggerSummary({ trigger_type: 'Custom Event', custom_event: 'commera.checkout_abandoned' }),
    'Checkout abandoned',
  )
  assert.equal(
    triggerSummary({ trigger_type: 'Custom Event', custom_event: 'custom.ping' }),
    'custom.ping',
  )
  assert.equal(
    triggerSummary({ trigger_type: 'Field Value Changed', trigger_field: 'delivery_status' }),
    'When delivery status changes',
  )
  assert.equal(triggerSummary({ trigger_type: 'Doc Created' }), 'When created')
  assert.equal(triggerSummary(null), '')
})

test('stepCountLabel and runCountLabel handle singular, zero, and plural counts', () => {
  assert.equal(stepCountLabel(0), '0 steps')
  assert.equal(stepCountLabel(1), '1 step')
  assert.equal(stepCountLabel(3), '3 steps')

  assert.equal(runCountLabel(0), 'Never run')
  assert.equal(runCountLabel(1), '1 run')
  assert.equal(runCountLabel(12), '12 runs')
})

test('runStatusLabel and runStatusTheme map Automation Run statuses cleanly', () => {
  assert.equal(runStatusLabel('Success'), 'Succeeded')
  assert.equal(runStatusTheme('Success'), 'green')

  assert.equal(runStatusLabel('Waiting'), 'Waiting')
  assert.equal(runStatusTheme('Waiting'), 'amber')

  assert.equal(runStatusLabel('Running'), 'Running')
  assert.equal(runStatusTheme('Running'), 'blue')

  assert.equal(runStatusLabel('Failed'), 'Failed')
  assert.equal(runStatusTheme('Failed'), 'red')

  assert.equal(runStatusLabel('Partially Failed'), 'Partly failed')
  assert.equal(runStatusTheme('Partially Failed'), 'red')

  assert.equal(runStatusLabel('Skipped'), 'Skipped')
  assert.equal(runStatusTheme('Skipped'), 'gray')
  assert.equal(runStatusTheme('Unknown'), 'gray')
})

test('automationMetaLine uses friendly merchant labels and drops redundant doctype on custom events', () => {
  assert.equal(
    automationMetaLine({
      document_type: 'Commera Abandoned Checkout',
      trigger_type: 'Custom Event',
      custom_event: 'commera.checkout_abandoned',
      step_count: 3,
    }),
    'Checkout abandoned · 3 steps',
  )
  assert.equal(
    automationMetaLine({
      document_type: 'Product Review',
      trigger_type: 'Doc Created',
      step_count: 1,
    }),
    'Review created · 1 step',
  )
  assert.equal(
    automationMetaLine({
      document_type: 'Quotation',
      trigger_type: 'Doc Submitted',
      step_count: 2,
    }),
    'Quote submitted · 2 steps',
  )
  assert.equal(
    triggerHeadline({
      document_type: 'Sales Order',
      trigger_type: 'Field Value Changed',
      trigger_field: 'status',
    }),
    'Order · When status changes',
  )
  assert.equal(doctypeLabel('OOS Notify Subscription'), 'Back-in-stock alert')
  for (const doctype of DOCTYPE_FILTER_OPTIONS) {
    assert.ok(DOCTYPE_LABELS[doctype], `missing friendly DOCTYPE_LABELS entry for ${doctype}`)
  }
  assert.equal(
    AUTOMATION_DOCTYPE_QUERY,
    'commera.api.admin.automations.search_automation_doctypes',
  )
})

test('shortDateTime formats naive Frappe timestamps without timezone drift', () => {
  assert.equal(shortDateTime(''), '—')
  const thisYear = new Date().getUTCFullYear()
  const formatted = shortDateTime(`${thisYear}-11-14 09:30:00`)
  assert.match(formatted, /9:30/)
  assert.match(formatted, /14/)
})

test('DOCTYPE_FILTER_OPTIONS matches backend AUTOMATION_DOCTYPES', () => {
  const py = readFileSync(new URL('../../../commera/api/admin/automations.py', import.meta.url), 'utf8')
  const block = py.match(/AUTOMATION_DOCTYPES\s*=\s*\(([\s\S]*?)\)/)?.[1] ?? ''
  const backendDoctypes = [...block.matchAll(/"([^"]+)"/g)].map((match) => match[1])
  assert.deepEqual(DOCTYPE_FILTER_OPTIONS, backendDoctypes)
})

test('AutomationEditor preserves System Manager run_as and shares one route record across first save', () => {
  const editor = readFileSync(new URL('../../src/pages/AutomationEditor.vue', import.meta.url), 'utf8')
  assert.match(editor, /isSystemManager\s*\?\s*''\s*:\s*currentUser/)
  assert.match(editor, /routeFlowId\(route\.params\.id\)\s*===\s*saved\.name/)

  const router = readFileSync(new URL('../../src/router.js', import.meta.url), 'utf8')
  assert.doesNotMatch(router, /name:\s*'AutomationNew'/)
  assert.match(router, /path:\s*'\/automations\/:id'[\s\S]*name:\s*'AutomationEditor'/)
})

test('AutomationRunsDialog scopes rendered rows to the selected workflow', () => {
  const dialog = readFileSync(
    new URL('../../src/components/automations/AutomationRunsDialog.vue', import.meta.url),
    'utf8',
  )
  assert.match(dialog, /runsRequest\.data\?\.automation\s*===\s*props\.automation\.name/)
})

test('Automations list configures empty tabs, search messages, and disable toast', () => {
  const page = readFileSync(new URL('../../src/pages/Automations.vue', import.meta.url), 'utf8')
  assert.match(page, /const EMPTY_TABS\s*=\s*\{[\s\S]*enabled:[\s\S]*disabled:[\s\S]*paused:/)
  assert.match(page, /searchAll:/)
  assert.match(page, /searchInTab:/)
  assert.match(page, /:search-all-label="__\('Search all automations'\)"/)
  assert.match(page, /:error-title="__\('Could not load automations'\)"/)
  assert.match(page, /disabled\. Runs already waiting will still finish\./)
})

test('commerce events and starter template catalog stay aligned with backend templates.py', () => {
  assert.equal(
    triggerSummary({ trigger_type: 'Custom Event', custom_event: 'commera.order_delivered' }),
    'Order delivered',
  )
  assert.equal(
    triggerSummary({ trigger_type: 'Custom Event', custom_event: 'commera.order_paid' }),
    'Order paid',
  )
  assert.equal(EVENT_LABELS['commera.store_order_placed'], 'Order placed')
  assert.equal(EVENT_LABELS['commera.order_placed'], 'Order placed from abandoned checkout')
  assert.equal(EVENT_LABELS['commera.gift_card_issued'], 'Gift card issued')
  assert.equal(EVENT_LABELS['commera.gift_card_redeemed'], 'Gift card redeemed')
  assert.equal(EVENT_LABELS['commera.gift_card_expired'], 'Gift card expired')
  assert.equal(doctypeLabel('Commera Gift Card'), 'Gift card')
  assert.deepEqual(
    runRecordRoute({ reference_doctype: 'Sales Order', reference_name: 'SO-001' }),
    { name: 'OrderDetail', params: { id: 'SO-001' } },
  )
  assert.deepEqual(
    runRecordRoute({ reference_doctype: 'Commera Gift Card', reference_name: 'GC-0001' }),
    { name: 'GiftCardDetail', params: { id: 'GC-0001' } },
  )
  assert.equal(runRecordRoute({ reference_doctype: 'Commera Abandoned Checkout', reference_name: 'AC-1' }), null)

  const py = readFileSync(new URL('../../../commera/automation/templates.py', import.meta.url), 'utf8')
  const ids = [...py.matchAll(/"id":\s*"([^"]+)"/g)].map((match) => match[1])
  assert.ok(ids.length >= 6)
  for (const id of ids) {
    assert.ok(templateTitle({ id }), `missing translated title for ${id}`)
    assert.ok(templateDescription({ id }), `missing translated description for ${id}`)
    assert.notEqual(templateIcon({ id }), 'lucide-workflow', `missing static icon for ${id}`)
  }

  const sample = [
    { id: 'post_delivery_review', category: 'Retention' },
    { id: 'high_value_order_alert', category: 'Operations' },
  ]
  assert.equal(filterTemplates(sample, 'all').length, 2)
  assert.equal(filterTemplates(sample, 'Retention').length, 1)
  assert.equal(templateCategoryLabel('Retention'), 'Retention')
  assert.deepEqual(
    templateCategoryOptions(sample).map((tab) => tab.value),
    ['all', 'Retention', 'Operations'],
  )
  assert.ok(TEMPLATE_CATEGORIES.some((tab) => tab.value === 'Wholesale'))
})
