import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  buildHomeTasks,
  describeDomains,
  describePublishWarning,
  describeStoreStatus,
  storeSlug,
} from '../../src/data/home.js'

const home = (fields) => ({
  cod_enabled: false,
  tasks: { products: false, payments: false, shipping: false, brand: false },
  ...fields,
})
const keys = (tasks) => tasks.map((task) => task.key)
const find = (tasks, key) => tasks.find((task) => task.key === key)

test('the cards run products, payments, shipping, brand, then domain', () => {
  const tasks = buildHomeTasks(home(), { status: 'none', name: null }, 'shop.frappe.cloud')
  assert.deepEqual(keys(tasks), ['products', 'payments', 'shipping', 'brand', 'domain'])
  assert.equal(find(tasks, 'products').route, undefined)
})

test('off Frappe Cloud there is no domain card', () => {
  assert.deepEqual(keys(buildHomeTasks(home(), null, 'shop.example')), ['products', 'payments', 'shipping', 'brand'])
})

test('cash on delivery makes online payments optional', () => {
  const withCod = find(buildHomeTasks(home({ cod_enabled: true }), null, 'shop.example'), 'payments')
  assert.equal(withCod.title, 'Take online payments')
  assert.equal(withCod.required, false)

  const withoutCod = find(buildHomeTasks(home(), null, 'shop.example'), 'payments')
  assert.equal(withoutCod.title, 'Set up payments')
  assert.equal(withoutCod.required, true)
})

test('a task is done when the server says so', () => {
  const tasks = buildHomeTasks(home({ tasks: { products: true, payments: false, shipping: true, brand: false } }), null, 'x')
  assert.deepEqual(tasks.filter((task) => task.done).map((task) => task.key), ['products', 'shipping'])
})

test('the domain card names the site address, then the domain being set up', () => {
  const none = find(buildHomeTasks(home(), { status: 'none', name: null }, 'shop.frappe.cloud'), 'domain')
  assert.equal(none.title, 'Add custom domain')
  assert.match(none.description, /shop\.frappe\.cloud/)
  assert.equal(none.done, false)

  const pending = find(buildHomeTasks(home(), { status: 'pending', name: 'shop.com' }, 'shop.frappe.cloud'), 'domain')
  assert.equal(pending.title, 'Finishing your domain')
  assert.match(pending.description, /shop\.com/)

  const connected = find(buildHomeTasks(home(), { status: 'connected', name: 'shop.com' }, 'shop.frappe.cloud'), 'domain')
  assert.equal(connected.done, true)
})

test('a custom domain is connected only once it is primary and has a certificate', () => {
  const site = { domain: 'shop.frappe.cloud', is_primary: false, is_default: true, tls: true }
  const internal = { domain: 'site.local', is_primary: false, is_default: false, tls: false }
  const custom = (fields) => ({ domain: 'shop.com', is_primary: false, is_default: false, tls: false, ...fields })

  assert.equal(describeDomains(null), null)
  assert.deepEqual(describeDomains({ domains: [{ ...site, is_primary: true }] }), { status: 'none', name: null })
  assert.deepEqual(describeDomains({ domains: [{ ...site, is_primary: true }, internal] }), { status: 'none', name: null })
  assert.deepEqual(describeDomains({ domains: [site, internal, custom()] }), { status: 'pending', name: 'shop.com' })
  assert.deepEqual(describeDomains({ domains: [site, custom()] }), { status: 'pending', name: 'shop.com' })
  assert.deepEqual(describeDomains({ domains: [site, custom({ is_primary: true })] }), { status: 'pending', name: 'shop.com' })
  assert.deepEqual(describeDomains({ domains: [site, custom({ tls: true })] }), { status: 'ready', name: 'shop.com' })
  assert.deepEqual(describeDomains({ domains: [site, custom({ is_primary: true, tls: true })] }), {
    status: 'connected',
    name: 'shop.com',
  })
})

test('the publish warning branches on missing products, missing payments, or both', () => {
  const blockers = buildHomeTasks(home(), null, 'x').filter((task) => task.required)
  const both = describePublishWarning(blockers)
  assert.equal(both.title, 'Publish before you can sell?')
  assert.match(both.message, /no published products and no payment method/)

  const productsOnly = describePublishWarning(blockers.slice(0, 1))
  assert.equal(productsOnly.title, 'Publish an empty store?')
  assert.match(productsOnly.message, /not published any products/)

  const paymentsOnly = describePublishWarning(blockers.slice(1))
  assert.equal(paymentsOnly.title, 'Publish without payments?')
  assert.match(paymentsOnly.message, /not turned on a payment method/)

  assert.equal(describePublishWarning([]), null)
})

test('an unconfigured shipping card stays available without blocking a store that takes COD', () => {
  const store = home({ cod_enabled: true, tasks: { products: true, payments: false, shipping: false, brand: true } })
  const open = buildHomeTasks(store, null, 'shop.example').filter((task) => !task.done)
  assert.equal(find(open, 'shipping').route, '/settings/shipping')
  assert.deepEqual(open.filter((task) => task.required), [])
})

test('the slug keeps letters and digits, and falls back when there is no name', () => {
  assert.equal(storeSlug('Indigo Loom & Co.'), 'indigoloomco')
  assert.equal(storeSlug(''), 'yourstore')
  assert.equal(storeSlug(null), 'yourstore')
})

test('the hero copy follows the store from blocked, to ready, to live', () => {
  assert.equal(describeStoreStatus(false, 2).label, null)
  assert.equal(describeStoreStatus(false, 1).label, null)
  assert.equal(describeStoreStatus(false, 0).label, null)
  assert.equal(describeStoreStatus(false, 0).headline, 'Your store is ready')
  assert.equal(describeStoreStatus(true, 2).headline, 'Your store is live')
  assert.equal(describeStoreStatus(true, 2).label, null)
})
