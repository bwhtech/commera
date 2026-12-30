import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'

const box = (tag) => ({ render() { return Vue.h(tag, this.$attrs, this.$slots.default?.()) } })

function renderReview(first) {
  const toasts = []
  const request = Vue.reactive({ data: first, error: null, loading: false, reload() {} })
  const ReviewDetail = loadComponent('pages/ReviewDetail', {
    Vue,
    useRoute: () => ({ params: { id: first.name } }),
    Avatar: box('avatar'), Badge: box('badge'), Breadcrumbs: box('nav'), Button: shell, Rating: box('rating'),
    Skeleton: box('skeleton'),
    Textarea: {
      props: ['modelValue', 'placeholder'],
      render() { return Vue.h('textarea', { value: this.modelValue, placeholder: this.placeholder }) },
    },
    dayjs: () => ({ fromNow: () => 'today' }),
    toast: { success: (text) => toasts.push(text), error() {} },
    AppPageHeader: shell, StatusBadge: box('status'), PageBody: box('body'), EmptyState: box('empty'),
    useAdminAction: () => Vue.reactive({ loading: false, data: null, submit: async () => ({}) }),
    useAdminRead: () => request,
    trySubmit: async () => true, erpnextLink: String, errorMessage: String, initialOf: String,
    productRoute: String, __: (text) => text, useIsMobile: () => Vue.ref(false),
  })
  const view = mount(ReviewDetail)
  const draft = () => findNode(view.root, (node) => node.type === 'textarea')?.props.value
  const button = (label) =>
    findNode(view.root, (node) => node.type === 'button' && node.children.some((child) => child.text === label))
  const textOf = (node) => [node.text, ...node.children.map(textOf)].filter(Boolean).join(' ')
  return {
    view,
    request,
    toasts,
    draft,
    button,
    text: () => textOf(view.root),
    placeholder: () => findNode(view.root, (node) => node.type === 'textarea')?.props.placeholder,
    typeDraft: (text) => { findNode(view.root, (node) => node.type === 'textarea').props.value = text },
  }
}

const review = (name, sellerReply = '', extra = {}) => ({
  name, review_title: name, seller_reply: sellerReply, is_published: false, creation: '2026-01-01',
  shopper: { name: 'Asha', email: 'asha@example.com' }, product: { name: 'Shirt', item_style: 'SHIRT' },
  ...extra,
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

test('unpublished vs published reviews adapt publish button, reply copy, and toasts', async () => {
  const unpublished = renderReview(review('REV-U', '', { is_published: false }))
  assert.ok(unpublished.button('Publish review'))
  assert.ok(unpublished.button('Save reply'))
  assert.match(unpublished.text(), /This review is unpublished\. Your reply stays hidden until you publish the review\. The shopper is not emailed\./)
  assert.equal(unpublished.placeholder(), 'Write a reply to show under this review once published…')
  await unpublished.button('Publish review').props.onClick()
  assert.deepEqual(unpublished.toasts, ['Review published on storefront'])

  const published = renderReview(review('REV-P', 'Thanks', { is_published: true }))
  assert.ok(published.button('Unpublish review'))
  assert.ok(published.button('Update reply'))
  assert.match(published.text(), /Shown publicly under your store name\. The shopper is not emailed\./)
  await published.button('Update reply').props.onClick()
  await published.button('Unpublish review').props.onClick()
  assert.deepEqual(published.toasts, ['Reply updated on storefront', 'Review hidden from storefront'])
})
