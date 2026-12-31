import assert from 'node:assert/strict'
import { test } from 'node:test'
import { accessProblem, comparePlans, describeService } from '../../src/data/cloudPlan.js'

test('a limited service shows what it used', () => {
  const push = describeService({ service: 'push', monthly_limit: 2500, used: 500 })
  assert.equal(push.usage, '500 of 2,500 used')
  assert.equal(push.allowance, '2,500 a month')
  assert.equal(push.percent, 20)
  assert.equal(push.isNearLimit, false)
})

test('usage over the limit fills the bar and no more', () => {
  const push = describeService({ service: 'push', monthly_limit: 100, used: 130 })
  assert.equal(push.percent, 100)
  assert.equal(push.isNearLimit, true)
})

test('an unlimited service has no bar to fill', () => {
  const whatsapp = describeService({ service: 'whatsapp_own', monthly_limit: -1, used: 9000 })
  assert.equal(whatsapp.allowance, 'Unlimited')
  assert.equal(whatsapp.percent, 0)
})

test('WhatsApp is marked as coming soon until Commera can send it', () => {
  assert.equal(describeService({ service: 'whatsapp_shared', monthly_limit: 50 }).comingSoon, true)
  assert.ok(!describeService({ service: 'push', monthly_limit: 50 }).comingSoon)
})

test('only a store that can fix the problem gets a way to connect again', () => {
  assert.equal(accessProblem('active'), null)
  assert.equal(accessProblem('pending'), null)
  assert.equal(accessProblem('refused').canReconnect, true)
  assert.ok(!accessProblem('team_suspended').canReconnect)
})

test('the comparison has one row for each service and a gap where a plan has none', () => {
  const push = (monthly_limit) => ({ service: 'push', monthly_limit })
  const rows = comparePlans([
    { services: [push(50000)] },
    { services: [push(250000), { service: 'whatsapp_own', monthly_limit: -1 }] },
  ])
  assert.deepEqual(rows.map((row) => row.key), ['push', 'whatsapp_own'])
  assert.deepEqual(rows[1].limits, [null, 'Unlimited'])
})

test('only a full limit says that it is reached', () => {
  assert.equal(describeService({ service: 'push', monthly_limit: 100, used: 99 }).isAtLimit, false)
  assert.equal(describeService({ service: 'push', monthly_limit: 100, used: 100 }).isAtLimit, true)
})
