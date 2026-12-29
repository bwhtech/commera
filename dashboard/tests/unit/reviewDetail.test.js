import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'

const box = (tag) => ({ render() { return Vue.h(tag, this.$attrs, this.$slots.default?.()) } })

function renderReview(first) {
  const request = Vue.reactive({ data: first, error: null, loading: false, reload() {} })
  const ReviewDetail = loadComponent('pages/ReviewDetail', {
    Vue,
    useRoute: () => ({ params: { id: first.name } }),
    Avatar: box('avatar'), Badge: box('badge'), Breadcrumbs: box('nav'), Button: shell, Rating: box('rating'),
    Skeleton: box('skeleton'), Textarea: { props: ['modelValue'], render() { return Vue.h('textarea', { value: this.modelValue }) } },
    dayjs: () => ({ fromNow: () => 'today' }), toast: { success() {}, error() {} },
    AppPageHeader: shell, StatusBadge: box('status'), PageBody: box('body'), EmptyState: box('empty'),
    useAdminAction: () => Vue.reactive({ loading: false, submit: async () => ({}) }),
    useAdminRead: () => request,
    trySubmit: async () => true, erpnextLink: String, errorMessage: String, initialOf: String,
    productRoute: String, __: (text) => text, useIsMobile: () => Vue.ref(false),
  })
  const view = mount(ReviewDetail)
  const draft = () => findNode(view.root, (node) => node.type === 'textarea')?.props.value
  return { request, draft, typeDraft: (text) => { findNode(view.root, (node) => node.type === 'textarea').props.value = text } }
}

const review = (name, sellerReply = '') => ({
  name, review_title: name, seller_reply: sellerReply, creation: '2026-01-01',
  shopper: { name: 'Asha', email: 'asha@example.com' }, product: { name: 'Shirt', item_style: 'SHIRT' },
})

test('opening another review replaces the draft with that review\'s own reply', async () => {
  const { request, draft } = renderReview(review('REV-A', 'Thanks!'))
  assert.equal(draft(), 'Thanks!')
  request.data = review('REV-B')
  await Vue.nextTick()
  assert.equal(draft(), '')
})

test('a refetch of the same review keeps the draft', async () => {
  const { request, draft } = renderReview(review('REV-A', 'Thanks!'))
  request.data = { ...review('REV-A', 'Thanks!'), is_published: 1 }
  await Vue.nextTick()
  assert.equal(draft(), 'Thanks!')
})
