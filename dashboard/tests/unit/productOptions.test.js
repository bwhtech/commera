import assert from 'node:assert/strict'
import { test } from 'node:test'
import { optionRowChanges } from '../../src/data/optionSizes.js'
import { newProductTitleLimit, productOptions, titleLengthError, useProductStats } from '../../src/data/product.js'

const variant = (option, sizes) => ({ option, sizes: sizes.map((size) => ({ size })) })

test('a product created without options has none to show', () => {
  const product = { variants: [variant('Standard', ['One Size'])] }
  assert.deepEqual(productOptions(product), { options: [], sizes: [] })
})

test('colors and sizes are listed once each, in variant order', () => {
  const product = { variants: [variant('Indigo', ['S', 'M']), variant('Sand', ['M', 'L'])] }
  assert.deepEqual(productOptions(product), { options: ['Indigo', 'Sand'], sizes: ['S', 'M', 'L'] })
})

test('sizes without a color drop the placeholder color only', () => {
  const product = { variants: [variant('Standard', ['S', 'M'])] }
  assert.deepEqual(productOptions(product), { options: [], sizes: ['S', 'M'] })
})

test('colors without sizes drop the placeholder size only', () => {
  const product = { variants: [variant('Indigo', ['One Size']), variant('Sand', ['One Size'])] }
  assert.deepEqual(productOptions(product), { options: ['Indigo', 'Sand'], sizes: [] })
})

const option = (attribute, values) => ({ attribute, values })

test('a first option replaces the hidden single item', () => {
  const changes = optionRowChanges({ current: [], live: [[]], rows: [option('Color', ['Red', 'Blue'])] })
  assert.deepEqual(changes, { replaces: true, added: 2, removed: 1 })
})

test('an untouched product without options changes nothing', () => {
  assert.deepEqual(optionRowChanges({ current: [], live: [[]], rows: [] }), { replaces: false, added: 0, removed: 0 })
})

test('a new value adds every combination it makes', () => {
  const current = [option('Color', ['Red']), option('Size', ['S', 'M'])]
  const live = [['Red', 'S'], ['Red', 'M']]
  const rows = [option('Color', ['Red', 'Blue']), option('Size', ['S', 'M'])]
  assert.deepEqual(optionRowChanges({ current, live, rows }), { replaces: false, added: 2, removed: 0 })
})

test('a removed value takes its variants out, compared without case', () => {
  const current = [option('Color', ['Red', 'Blue']), option('Size', ['S'])]
  const live = [['Red', 'S'], ['Blue', 'S']]
  const rows = [option('Color', ['red']), option('Size', ['S'])]
  assert.deepEqual(optionRowChanges({ current, live, rows }), { replaces: false, added: 0, removed: 1 })
})

test('another option replaces every variant on sale', () => {
  const current = [option('Color', ['Red'])]
  const rows = [option('Color', ['Red']), option('Storage', ['64 GB', '128 GB'])]
  assert.deepEqual(optionRowChanges({ current, live: [['Red']], rows }), { replaces: true, added: 2, removed: 1 })
})

test('a sparse product fills in the combinations it skipped', () => {
  const current = [option('Color', ['Red', 'Blue']), option('Size', ['S', 'M'])]
  const live = [['Red', 'S'], ['Blue', 'M']]
  assert.deepEqual(optionRowChanges({ current, live, rows: current }), { replaces: false, added: 2, removed: 0 })
})

test('a color that skips sizes does not reorder them', () => {
  const product = { variants: [variant('Black', ['M', 'L']), variant('White', ['S', 'M', 'L'])] }
  assert.deepEqual(productOptions(product).sizes, ['S', 'M', 'L'])
})

test('the store size order wins over what sparse colors imply', () => {
  const product = {
    size_order: ['S', 'M', 'L'],
    variants: [variant('Red', ['S', 'M']), variant('Blue', ['S', 'L'])],
  }
  assert.deepEqual(productOptions(product).sizes, ['S', 'M', 'L'])
})

test('the store size order drops the placeholder size', () => {
  const product = { size_order: ['One Size'], variants: [variant('Indigo', ['One Size'])] }
  assert.deepEqual(productOptions(product).sizes, [])
})

test('the price range leaves out a size with no price, so it never reads ₹0', () => {
  const sized = (option, rates) => ({ option, sizes: rates.map((sale_rate, index) => ({ size: `S${index}`, sale_rate })) })
  const stats = useProductStats({ variants: [sized('Black', [null, 0]), sized('White', [999, 1299])] })
  assert.equal(stats.value.priceLow, 999)
  assert.equal(stats.value.priceHigh, 1299)
  const unpriced = useProductStats({ variants: [sized('Black', [null, 0])] })
  assert.equal(unpriced.value.priceLow, null)
})

test('a new product title leaves room for the names made from it', () => {
  // "<title> - Standard" is the longest name a product with no option makes.
  assert.equal(newProductTitleLimit('Title', ['Standard']), 129)
  assert.equal(newProductTitleLimit('Color', ['Black', 'Navy']), 132)
  assert.equal(titleLengthError('T'.repeat(129), 129), '')
  assert.equal(titleLengthError('T'.repeat(130), 129), 'Use 129 characters or fewer for the title.')
})
