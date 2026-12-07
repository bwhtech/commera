import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  buildCategoryIndex,
  findNamedCategory,
  findTitleCategory,
  findTitleChoices,
  findTitleCollection,
  getAmericanKey,
  getCollectionPosition,
  getShelfName,
  searchCategoryIndex,
  searchKey,
} from '../../src/data/categoryIndex.js'

const readJson = (path) => JSON.parse(readFileSync(new URL(`../../../commera/${path}`, import.meta.url), 'utf8'))
const apparel = readJson('public/taxonomy/v2026-11/aa.json')
const vehicles = readJson('public/taxonomy/v2026-11/vp.json')
const britishWords = readJson('data/british_words.json')

test('paths are rebuilt from the parents', () => {
  const index = buildCategoryIndex([
    ['aa', 'Apparel & Accessories', ''],
    ['aa-1', 'Clothing', 'aa'],
    ['aa-1-4', 'Dresses', 'aa-1'],
  ])

  assert.deepEqual(
    index.categories.map((category) => [category.path, category.level]),
    [
      ['Apparel & Accessories', 0],
      ['Apparel & Accessories > Clothing', 1],
      ['Apparel & Accessories > Clothing > Dresses', 2],
    ],
  )
  assert.deepEqual(index.verticals, ['aa'])
})

test('search keys drop case and punctuation like the server', () => {
  assert.equal(searchKey('T-Shirts & Tops'), 'tshirtstops')
})

test('an exact name ranks first, then shallower and shorter names', () => {
  const results = searchCategoryIndex(buildCategoryIndex(apparel.categories), 'T-Shirts', 5)

  assert.equal(results[0].path, 'Apparel & Accessories > Clothing > Clothing Tops > T-Shirts')
  assert.ok(results.slice(0, 4).every((category) => category.name === 'T-Shirts'))
})

test('every word must appear in the path', () => {
  const index = buildCategoryIndex(apparel.categories)

  assert.ok(searchCategoryIndex(index, 'clothing dresses', 5).some((category) => category.name === 'Dresses'))
  assert.deepEqual(searchCategoryIndex(index, 'dresses smartphone', 5), [])
  assert.deepEqual(searchCategoryIndex(index, '   ', 5), [])
})

test('the title picks the category its product-type word names', () => {
  const index = buildCategoryIndex(apparel.categories)

  assert.equal(findTitleCategory(index, 'Cotton crew neck T-Shirts')?.name, 'T-Shirts')
  assert.equal(findTitleCategory(index, 'Summer floral dress')?.name, 'Dresses')
  assert.equal(findTitleCategory(index, 'Gift for him'), null)
  assert.equal(findTitleCategory(index, ''), null)
})

test('the title picks a collection whose every word it contains', () => {
  const collections = ['Phones', 'Running Shoes', 'Sale']

  assert.equal(findTitleCollection(collections, 'Nike running shoe'), 'Running Shoes')
  assert.equal(findTitleCollection(collections, 'iPhone 15 phone'), 'Phones')
  assert.equal(findTitleCollection(collections, 'Leather shoe'), '')
  assert.equal(findTitleCollection(collections, ''), '')
})

test('a collection name finds the category named with the same words', () => {
  const categories = [
    { id: 'el-1', name: 'Microphones', path: 'Electronics > Microphones', level: 1 },
    { id: 'el-3', name: 'Mobile Phone & Tablet Tripods', path: 'Electronics > Mobile Phone & Tablet Tripods', level: 1 },
    { id: 'el-2', name: 'Mobile Phones', path: 'Electronics > Mobile Phones', level: 2 },
    { id: 'aa-1', name: 'Shoes', path: 'Apparel > Shoes', level: 1 },
  ]

  assert.equal(findNamedCategory(categories, 'Phones')?.name, 'Mobile Phones')
  assert.equal(findNamedCategory(categories, 'Shoe')?.name, 'Shoes')
  assert.equal(findNamedCategory(categories, 'Sale'), null)
})

test('a category deeper than a shelf is offered as its ancestor at the shelf level', () => {
  const path = 'Electronics > Electronics Accessories > Electronics Films & Shields > Privacy Filters'
  assert.equal(getShelfName({ path: `${path} > Tablet Computer Privacy Filters` }), 'Privacy Filters')
  assert.equal(getShelfName({ path }), 'Privacy Filters')
  assert.equal(getShelfName({ path: 'Apparel & Accessories > Shoes' }), 'Shoes')
})

test('the title says where it names a collection, so a later word can outrank it', () => {
  assert.equal(getCollectionPosition('Chairs', 'Office chair'), 1)
  assert.equal(getCollectionPosition('Tablets', 'Tablet privacy filter'), 0)
  assert.equal(getCollectionPosition('Sale', 'Office chair'), -1)
})

test('the title offers the categories its product word names, best first', () => {
  const index = buildCategoryIndex([
    ['aa-1', 'Apparel', null],
    ['aa-1-1', 'Shoes', 'aa-1'],
    ['aa-1-2', 'Shoe Accessories', 'aa-1'],
    ['aa-1-2-1', 'Shoelaces', 'aa-1-2'],
    ['aa-1-3', 'Running Gear', 'aa-1'],
  ])

  assert.deepEqual(
    findTitleChoices(index, 'Nike running shoes').map(({ name }) => name),
    ['Shoes', 'Shoe Accessories', 'Shoelaces'],
  )
  assert.deepEqual(findTitleChoices(index, 'Gift card'), [])
})

test('a British word searches like its American one', () => {
  const index = buildCategoryIndex([...apparel.categories, ...vehicles.categories], britishWords)
  const names = (query) => searchCategoryIndex(index, query, 5).map(({ name }) => name)

  for (const [british, american] of [
    ['tyres', 'tires'],
    ['tyre', 'tire'],
    ['jewellery', 'jewelry'],
    ['body jewellery', 'body jewelry'],
  ]) {
    assert.ok(names(american).length, american)
    assert.deepEqual(names(british), names(american), british)
  }
  assert.equal(findTitleCategory(index, 'Gold jewellery')?.name, 'Jewelry')
  assert.equal(findNamedCategory(index.categories, 'Jewellery', britishWords)?.name, 'Jewelry')
})

test('a British word becomes its American one, plural kept, any other word stays', () => {
  assert.equal(getAmericanKey('tyre', britishWords), 'tire')
  assert.equal(getAmericanKey('tyres', britishWords), 'tires')
  assert.equal(getAmericanKey('shoes', britishWords), 'shoes')
  assert.equal(getAmericanKey('constructor', britishWords), 'constructor')
  assert.equal(getAmericanKey('tostrings', britishWords), 'tostrings')
})

test('a title word named like an object property does not break the match', () => {
  const index = buildCategoryIndex(apparel.categories, britishWords)

  assert.equal(findTitleCategory(index, 'Constructor valueOf toString dresses')?.name, 'Dresses')
})
