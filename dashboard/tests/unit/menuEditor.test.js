import assert from 'node:assert/strict'
import { test } from 'node:test'
import { emptyEntryForm, linkTarget } from '../../src/components/storefront/menuEntryForm.js'

test('emptyEntryForm defaults missing fields to empty values', () => {
  const form = emptyEntryForm()
  assert.equal(form.label, '')
  assert.equal(form.link_type, '')
  assert.deepEqual(form.item_groups, [])
  assert.equal(linkTarget(form), null)
})

test('emptyEntryForm clones item_groups without mutating the source entry', () => {
  const source = { label: 'Women', link_type: 'Item Group', item_groups: ['Tops', 'Dresses'] }
  const form = emptyEntryForm(source)
  form.item_groups.push('Shoes')
  assert.deepEqual(source.item_groups, ['Tops', 'Dresses'])
  assert.deepEqual(linkTarget(form), ['Tops', 'Dresses', 'Shoes'])
})

test('linkTarget resolves the active target field for each link type', () => {
  assert.equal(linkTarget({ link_type: 'Collection', collection: 'summer' }), 'summer')
  assert.equal(linkTarget({ link_type: 'Product', product: 'tee' }), 'tee')
  assert.equal(linkTarget({ link_type: 'Page', page: 'about' }), 'about')
  assert.equal(linkTarget({ link_type: 'Brand', brand: 'Acme' }), 'Acme')
  assert.equal(linkTarget({ link_type: 'URL', url: '/sale' }), '/sale')
  assert.equal(linkTarget({ link_type: '' }), null)
})
