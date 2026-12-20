import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  AUTOMATION_DOCTYPE_QUERY,
  automationMetaLine,
  runCountLabel,
  runStatusLabel,
  runStatusTheme,
  stepCountLabel,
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
    triggerSummary({ trigger_type: 'Field Value Changed', trigger_field: 'status' }),
    'When status changes',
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

test('automationMetaLine joins document type, trigger summary, and step count', () => {
  assert.equal(
    automationMetaLine({
      document_type: 'Commera Abandoned Checkout',
      trigger_type: 'Custom Event',
      custom_event: 'commera.checkout_abandoned',
      step_count: 3,
    }),
    'Commera Abandoned Checkout · Checkout abandoned · 3 steps',
  )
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
