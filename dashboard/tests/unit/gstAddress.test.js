import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  emptyGstAddress,
  hasAddressForGstin,
  isGstAddressComplete,
  isGstin,
  prefillGstAddress,
} from '../../src/ia/gstAddress.js'
import { asksForGstin, missingField } from '../../src/ia/onboardingSteps.js'

const GSTIN = '29AABCU9603R1ZJ'
const ADDRESS = { address_line1: '12 MG Road', city: 'Bengaluru', state: 'Karnataka', pincode: '560001' }

test('a GSTIN needs its pattern and its check character', () => {
  assert.equal(isGstin(GSTIN), true)
  assert.equal(isGstin(` ${GSTIN.toLowerCase()} `), true)
  assert.equal(isGstin('29AABCU9603R1ZX'), false)
  assert.equal(isGstin('29AABCU9603R1Z'), false)
  assert.equal(isGstin(null), false)
})

test('an address is complete with every field and a six-digit PIN', () => {
  assert.equal(isGstAddressComplete(ADDRESS), true)
  for (const key of Object.keys(ADDRESS)) assert.equal(isGstAddressComplete({ ...ADDRESS, [key]: '' }), false)
  assert.equal(isGstAddressComplete({ ...ADDRESS, pincode: '060001' }), false)
})

test('a lookup fills what was left alone and never what the merchant typed', () => {
  const address = { ...emptyGstAddress(), city: 'Mysuru' }
  prefillGstAddress(address, emptyGstAddress(), ADDRESS)
  assert.deepEqual(address, { ...ADDRESS, city: 'Mysuru' })

  const next = { address_line1: '', city: 'Pune', state: 'Maharashtra', pincode: '' }
  prefillGstAddress(address, ADDRESS, next)
  assert.deepEqual(address, { address_line1: '', city: 'Mysuru', state: 'Maharashtra', pincode: '' })
})

test('an address fits a GSTIN in its state unless another GSTIN holds it', () => {
  const row = { name: 'A', state_code: '29', gstin: '' }
  assert.equal(hasAddressForGstin([row], GSTIN, ''), true)
  assert.equal(hasAddressForGstin([{ ...row, state_code: '27' }], GSTIN, 'A'), false)
  assert.equal(hasAddressForGstin([{ ...row, gstin: 'other' }], GSTIN, ''), false)
  assert.equal(hasAddressForGstin([{ ...row, gstin: 'other' }], GSTIN, 'A'), true)
  assert.equal(hasAddressForGstin([], GSTIN, ''), false)
})

test('onboarding asks for a GSTIN only where India Compliance can use it', () => {
  const states = ['Karnataka']
  assert.equal(asksForGstin({ gst_states: states }, { country: 'India' }), true)
  assert.equal(asksForGstin({ gst_states: states }, { country: 'Germany' }), false)
  assert.equal(asksForGstin({ gst_states: [] }, { country: 'India' }), false)

  const existing = (company) => ({ gst_states: states, existing_store: { companies: [{ name: 'Acme', ...company }] } })
  assert.equal(asksForGstin(existing({ country: 'India' }), { company: 'Acme' }), true)
  assert.equal(asksForGstin(existing({ country: 'India', gstin: GSTIN }), { company: 'Acme' }), false)
  assert.equal(asksForGstin(existing({ country: 'Germany' }), { company: 'Acme' }), false)
})

test('a typed GSTIN holds the store step until it is valid and has its address', () => {
  const draft = { storeName: 'Acme', country: 'India', gstin: '', gstAddress: emptyGstAddress() }
  assert.equal(missingField('store', draft, { asksGstin: true }), '')
  assert.equal(missingField('store', { ...draft, gstin: '29AB' }, { asksGstin: true }), 'gstin')
  assert.equal(missingField('store', { ...draft, gstin: GSTIN }, { asksGstin: true }), 'gstAddress')
  assert.equal(missingField('store', { ...draft, gstin: GSTIN, gstAddress: ADDRESS }, { asksGstin: true }), '')
  assert.equal(missingField('store', { ...draft, gstin: '29AB' }), '')
})
