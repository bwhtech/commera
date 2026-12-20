import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  AUTOMATION_DOCTYPE_QUERY,
  DOCTYPE_FILTER_OPTIONS,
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
