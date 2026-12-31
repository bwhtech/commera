import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadWithBoot } from '../helpers/loadWithBoot.js'

const { blankDiscount, dateLine, discountHeading, listLine, storeToday, summaryLines, toPayload, validateDiscount } = await loadWithBoot(
  'data/discounts.js',
  { language: 'en' },
  {
    boot: "export const language = 'en'; export const bootValue = (key) => (key === 'system_time_zone' ? 'Asia/Kolkata' : undefined)",
    translation: 'export const __ = (text, args = []) => text.replace(/\\{(\\d)\\}/g, (_, index) => args[index])',
    format: 'export const count = String; export const moneyIn = (value) => `₹${value}`; export const shortDate = (date) => date; export const dateRange = (start, end) => `${start} – ${end}`',
    adminCaller: 'export const createAdminCaller = () => ({})',
    api: 'export const methodUrl = String; export const useAdminRead = () => ({})',
    core: 'export const refDebounced = (value) => value',
  },
)

const discount = (type, values = {}) => ({ ...blankDiscount(type, 'INR'), code: 'HELLO', ...values })
const problems = (...args) => Object.keys(validateDiscount(discount(...args)))

test("a discount starts on the store's day, not UTC's", () => {
  assert.equal(storeToday(new Date('2026-12-28T20:00:00Z')), '2026-12-29')
})

test('a new discount of each type needs only its code, and Buy X get Y its products', () => {
  assert.deepEqual(problems('Amount Off Products'), [])
  assert.deepEqual(problems('Amount Off Order'), [])
  assert.deepEqual(problems('Free Shipping'), [])
  assert.deepEqual(problems('Buy X Get Y'), ['buys', 'gets'])
  assert.deepEqual(problems('Amount Off Order', { code: ' ' }), ['code'])
  assert.deepEqual(problems('Amount Off Order', { method: 'Automatic' }), ['title'])
})

test('each rule switched on without its value is a problem on its own field', () => {
  assert.deepEqual(problems('Amount Off Order', { value: 120 }), ['value'])
  assert.deepEqual(problems('Amount Off Order', { value_type: 'Fixed Amount', value: 120 }), [])
  assert.deepEqual(problems('Amount Off Products', { applies_to: 'Specific Brands' }), ['targets'])
  assert.deepEqual(problems('Free Shipping', { minimum_requirement: 'Subtotal' }), ['minimum'])
  assert.deepEqual(problems('Free Shipping', { eligibility: 'Customer Groups' }), ['customer_groups'])
  assert.deepEqual(problems('Free Shipping', { starts_on: '2026-12-10', ends_on: '2026-12-01' }), ['ends_on'])
})

test('a bad tier is a problem on its own row only', () => {
  const tiers = [{ minimum_subtotal: 0, value: 5 }, { minimum_subtotal: 5000, value: 101 }]
  const { tiers: rows } = validateDiscount(discount('Amount Off Order', { tiered: 1, tiers }))
  assert.deepEqual(rows, [null, 'Enter a percentage from 1 to 100.'])
})

test('an end date asked for and not picked is a problem, not a discount that never ends', () => {
  assert.deepEqual(problems('Free Shipping', { ends_on: '' }), ['ends_on'])
})

test('codes made in bulk stand in for a typed code', () => {
  assert.deepEqual(problems('Amount Off Order', { code: null, generated_codes: 5 }), [])
})

test('an automatic discount is sent without the code typed before the switch', () => {
  assert.equal(toPayload(discount('Amount Off Order', { method: 'Automatic' })).code, null)
  assert.equal(toPayload(discount('Amount Off Order')).code, 'HELLO')
  assert.deepEqual(toPayload({ name: 'DISC-1', enabled: 0 }), { name: 'DISC-1', enabled: 0 })
})

test('dates are told from today', () => {
  const on = (starts_on, ends_on) => dateLine({ starts_on, ends_on }, '2026-12-28')
  assert.equal(on('2026-12-01', null), null)
  assert.equal(on('2026-12-01', '2026-12-28'), 'Ends 2026-12-28')
  assert.equal(on('2026-12-01', '2026-12-27'), 'Ended 2026-12-27')
  assert.equal(on('2027-01-01', null), 'Starts 2027-01-01')
  assert.equal(on('2027-01-01', '2027-01-05'), '2027-01-01 – 2027-01-05')
})

test('the summary says each rule once and leaves out what is not set', () => {
  assert.deepEqual(summaryLines(discount('Free Shipping')), [
    'Free shipping',
    'Combines with product, order, and shipping discounts',
    'No end date',
  ])
  assert.deepEqual(summaryLines(discount('Buy X Get Y', { targets: [{ role: 'Buys', target_type: 'Item', target: 'TEE', title: 'Tee' }] })).slice(0, 2), [
    'Buy 2, get 1 free',
    'Buys: Tee',
  ])
  const tiers = [{ minimum_subtotal: 2000, value: 5 }, { minimum_subtotal: 5000, value: 10 }]
  const tiered = discount('Amount Off Order', { tiered: 1, tiers })
  assert.deepEqual(summaryLines(tiered).slice(0, 2), ['5% off from ₹2000', '10% off from ₹5000'])
  assert.equal(listLine(tiered), 'Up to 10% off, by spend')
  assert.equal(listLine(discount('Amount Off Products', { eligibility: 'First Order' })), '10% off all products · First order only')
})

test('spend tiers turned on without a tier cannot be saved', () => {
  assert.deepEqual(problems('Amount Off Order', { tiered: 1, tiers: [] }), ['tiers'])
})

test('an audience is summed up only once someone is chosen', () => {
  const summary = (values) => summaryLines(discount('Amount Off Order', { eligibility: 'Customer Groups', ...values }))
  assert.ok(!summary({}).some((line) => line.startsWith('Chosen')))
  assert.ok(summary({ customer_groups: [{ customer_group: 'Retail' }] }).includes('Only Retail'))
})

test('two spend tiers from the same amount are refused on the later one', () => {
  const tiers = [{ minimum_subtotal: 2000, value: 5 }, { minimum_subtotal: '2000', value: 10 }]
  const { tier_spends: spends, tiers: values } = validateDiscount(discount('Amount Off Order', { tiered: 1, tiers }))
  assert.deepEqual([spends[0], Boolean(spends[1]), values], [null, true, undefined])
})

test('the summary names the deliveries a shipping discount covers', () => {
  const summary = summaryLines(discount('Free Shipping', { delivery_options: 'Express\nSame day\n', maximum_shipping_rate: 80 }))
  assert.deepEqual(summary.slice(1, 3), ['Only on Express and Same day', 'Only when delivery costs up to ₹80'])
})

test('the summary says how often Buy X get Y applies to one order', () => {
  assert.ok(summaryLines(discount('Buy X Get Y', { uses_per_order: 2 })).includes('Up to 2 times per order'))
  assert.ok(!summaryLines(discount('Buy X Get Y')).some((line) => line.includes('per order')))
  assert.ok(summaryLines(discount('Buy X Get Y', { buy_requirement: 'Amount', buy_value: 5000 })).includes('Once per order'))
  assert.ok(
    summaryLines(discount('Buy X Get Y', { buy_requirement: 'Amount', buy_value: 5000, uses_per_order: 3 })).includes(
      'Once per order',
    ),
  )
})

test('a saved code can be replaced but not cleared, unique codes or not', () => {
  const cleared = discount('Amount Off Order', { code: ' ', generated_codes: 5 })
  assert.deepEqual([Boolean(validateDiscount(cleared, 'KEEP').code), validateDiscount(cleared).code], [true, undefined])
})

test('spend tiers read from the lowest spend, in the order Save keeps', () => {
  const tiers = [{ minimum_subtotal: 2000, value: 10 }, { minimum_subtotal: '500', value: 5 }]
  assert.deepEqual(summaryLines(discount('Amount Off Order', { tiered: 1, tiers })).slice(0, 2), ['5% off from ₹500', '10% off from ₹2000'])
  assert.equal(tiers[0].minimum_subtotal, 2000)
})

test('an amount to spend is not something to buy', () => {
  assert.equal(summaryLines(discount('Buy X Get Y', { buy_requirement: 'Amount', buy_value: 5000 }))[0], 'Spend ₹5000, get 1 free')
})

test('limits and quantities must be whole, and an empty limit is no limit', () => {
  const free = (values) => problems('Free Shipping', values)
  assert.deepEqual([free({ usage_limit: '0.5' }), free({ usage_limit: 0 }), free({ usage_limit: 5 })], [['usage_limit'], [], []])
  assert.deepEqual(free({ minimum_requirement: 'Quantity', minimum_quantity: '1.5' }), ['minimum'])
  assert.ok(problems('Buy X Get Y', { uses_per_order: '1.5' }).includes('uses_per_order'))
  assert.ok(!problems('Buy X Get Y', { buy_requirement: 'Amount', buy_value: 500, uses_per_order: '1.5' }).includes('uses_per_order'))
})

test('singular counts use singular nouns in discount headings and summaries', () => {
  assert.equal(discountHeading(discount('Amount Off Order', { code: '', generated_codes: 1 })), '1 unique code')
  assert.equal(discountHeading(discount('Amount Off Order', { code: '', generated_codes: 3 })), '3 unique codes')
  assert.ok(summaryLines(discount('Amount Off Order', { minimum_requirement: 'Quantity', minimum_quantity: 1 })).includes('At least 1 item'))
  assert.ok(summaryLines(discount('Amount Off Order', { minimum_requirement: 'Quantity', minimum_quantity: 3 })).includes('At least 3 items'))
  assert.ok(summaryLines(discount('Amount Off Order', { usage_limit: 1 })).includes('1 use in total'))
  assert.ok(summaryLines(discount('Amount Off Order', { usage_limit: 4 })).includes('4 uses in total'))
})
