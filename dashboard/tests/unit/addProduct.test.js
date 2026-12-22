import assert from 'node:assert/strict'
import { test } from 'node:test'
import { countVariants, sortBySize, variantLimitError } from '../../src/data/optionSizes.js'
import {
  isOriginalPriceValid,
  listedVariantCount,
  newProductPageOption,
  originalPriceError,
  priceInputRates,
  priceInputs,
} from '../../src/data/product.js'

test('every combination of the picked values is a variant', () => {
  assert.equal(countVariants([]), 0)
  assert.equal(countVariants([{ attribute: 'Color', values: ['Black', 'Blue'] }]), 2)
  assert.equal(
    countVariants([
      { attribute: 'Color', values: ['Black', 'Blue'] },
      { attribute: 'Storage', values: ['128 GB', '256 GB'] },
      { attribute: 'Finish', values: ['Matte', 'Gloss', 'Clear'] },
    ]),
    12,
  )
  assert.equal(countVariants([{ attribute: 'Color', values: ['Black'] }, { attribute: 'Storage', values: [] }]), 0)
})

test('price is what the customer pays, original price only when it is higher', () => {
  assert.deepEqual(priceInputs({ default_rate: 1299, sale_rate: 999 }), { price: 999, originalPrice: 1299 })
  assert.deepEqual(priceInputs({ default_rate: 999, sale_rate: 999 }), { price: 999, originalPrice: null })
  assert.deepEqual(priceInputs({ default_rate: 999, sale_rate: null }), { price: 999, originalPrice: null })
  assert.deepEqual(priceInputs(undefined), { price: null, originalPrice: null })
})

test('an empty original price writes the price to both lists', () => {
  assert.deepEqual(priceInputRates({ price: 999, originalPrice: null }), { default_rate: 999, sale_rate: 999 })
  assert.deepEqual(priceInputRates({ price: 999, originalPrice: 1299 }), { default_rate: 1299, sale_rate: 999 })
})

test('the original price must be higher than the price', () => {
  assert.equal(isOriginalPriceValid({ price: 999, originalPrice: '' }), true)
  assert.equal(isOriginalPriceValid({ price: 999, originalPrice: 1299 }), true)
  assert.equal(isOriginalPriceValid({ price: 999, originalPrice: 999 }), false)
  assert.equal(originalPriceError({ price: 999, originalPrice: 500 }), 'Must be lower than the price.')
  assert.equal(originalPriceError({ price: 999, originalPrice: null }), '')
})

test('the products list counts every color and size pair, and none for a single item', () => {
  const row = (option, sizeCount) => ({ option, size_count: sizeCount })
  assert.equal(listedVariantCount({ variants: [row('Standard', 1)] }), 0)
  assert.equal(listedVariantCount({ variants: [row('Standard', 3)] }), 3)
  assert.equal(listedVariantCount({ variants: [row('Black', 3), row('White', 2)] }), 5)
  assert.equal(listedVariantCount({ variants: [row('Black', 1), row('White', 1)] }), 2)
})

test('sizes alone sell on one hidden page, any other first option makes the pages', () => {
  const hidden = { attribute: 'Title', values: ['Standard'] }
  const color = { attribute: 'Color', values: ['Black'] }
  const size = { attribute: 'Size', values: ['S', 'M'] }
  assert.deepEqual(newProductPageOption([]), hidden)
  assert.deepEqual(newProductPageOption([size]), hidden)
  assert.deepEqual(newProductPageOption([{ attribute: 'Color', values: [] }]), hidden)
  assert.deepEqual(newProductPageOption([color, size]), color)
  assert.deepEqual(newProductPageOption([size, color]), size)
})

test('past 10000 variants the options are refused before the server sees them', () => {
  const values = (count) => Array.from({ length: count }, (_, index) => `V${index}`)
  assert.equal(variantLimitError([{ attribute: 'Color', values: values(100) }, { attribute: 'Size', values: values(100) }]), '')
  assert.equal(
    variantLimitError([{ attribute: 'Color', values: values(101) }, { attribute: 'Size', values: values(100) }]),
    'These options make 10100 variants. A product can have at most 10000.',
  )
})

test('sizes sort into size order and every other value sorts A to Z after them', () => {
  assert.deepEqual(sortBySize(['M', 'XL', '10', 'One', 'xs', '8', 'Free']), ['8', '10', 'xs', 'M', 'XL', 'Free', 'One'])
  assert.deepEqual(sortBySize(['Matte', 'Satin', 'Gloss']), ['Gloss', 'Matte', 'Satin'])
  assert.deepEqual(sortBySize(['Pack of 10', 'pack of 2', 'Pack of 1']), ['Pack of 1', 'pack of 2', 'Pack of 10'])
  assert.deepEqual(
    sortBySize([{ value: 'L' }, { value: 'S' }], (option) => option.value),
    [{ value: 'S' }, { value: 'L' }],
  )
})
