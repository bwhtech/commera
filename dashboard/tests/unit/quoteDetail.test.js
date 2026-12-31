import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'
import { loadApiModule } from '../helpers/loadApiModule.js'

const { trySubmit } = await loadApiModule()
const settle = async () => { for (let i = 0; i < 5; i++) await Promise.resolve(); await Vue.nextTick() }
const stub = (tag) => ({ render() { return Vue.h(tag, this.$attrs, this.$slots.default?.()) } })

function renderQuote(quote, { failing = [], sendResult = null, confirmResult = true } = {}) {
  const calls = { reload: 0, toasts: [], warnings: [], confirms: [], guard: null, pushed: [] }
  const quoteRequest = Vue.reactive({ data: quote, error: null, loading: false, reload: async () => { calls.reload++ } })
  const action = (method) => {
    const state = Vue.reactive({
      loading: false,
      data: null,
      submit: async (params) => {
        if (failing.includes(method)) throw new Error('refused')
        calls[method] = params
        state.data = method === 'send_quote' && sendResult ? sendResult : { name: 'QUO-2' }
        return state.data
      },
    })
    return state
  }
  const actions = {}
  const dialogs = []
  const Dialog = {
    props: ['open', 'title', 'actions'],
    render() { dialogs.push(this); return Vue.h('dialog', { open: this.open }, this.$slots.default?.()) },
  }
  const translate = (text, args = []) =>
    String(text).replace(/\{(\d+)\}/g, (_, index) => String(args[Number(index)] ?? `{${index}}`))
  const QuoteDetail = loadComponent('pages/QuoteDetail', {
    Vue,
    useRoute: () => ({ params: { id: quote.name } }),
    useRouter: () => ({ push: (to) => calls.pushed.push(to) }),
    useDebounceFn: (fn) => fn,
    usePageQuery: () => Vue.ref(false),
    Alert: stub('alert'), Breadcrumbs: stub('nav'), Button: shell, DatePicker: stub('date'), Dialog,
    Dropdown: stub('menu'), ScrollArea: stub('scroll'), Skeleton: stub('skeleton'), Textarea: stub('textarea'),
    TextInput: stub('input'),
    toast: {
      success: (text) => calls.toasts.push(text),
      warning: (text) => calls.warnings.push(text),
    },
    AppPageHeader: shell, PageBody: stub('body'), StatusBadge: stub('badge'), EmptyState: stub('empty'),
    Thumb: stub('thumb'), QuoteRail: stub('rail'),
    trySubmit,
    useAdminAction: (path) => (actions[path] = action(path.split('.').pop())),
    useAdminRead: () => quoteRequest,
    errorMessage: (error) => error.message,
    discountMoney: String, longDate: String, moneyIn: String, quoteDisplayId: String, quoteStatusKey: String, symbolFor: () => '₹',
    orderRoute: (name) => `/orders/${name}`, quoteRoute: (name) => `/quotes/${name}`,
    __: translate,
    askConfirm: async (options) => { calls.confirms.push(options); return confirmResult },
    useIsMobile: () => Vue.ref(false),
    listRoute: (path) => path,
    useUnsavedGuard: (options) => { calls.guard = options },
  })
  const view = mount(QuoteDetail)
  const button = (label) => findNode(view.root, (node) => node.type === 'button' && node.children.some((child) => child.text === label))
  return { view, calls, button, dialog: () => dialogs.at(-1) }
}

const sendable = { name: 'QUO-1', status: 'Draft', contact_email: 'buyer@example.com', items: [], can_send: 1, can_decline: 1, can_edit: 0 }

test('sending a quote reloads it and toasts the emailed recipient when emailed', async () => {
  const { calls, button } = renderQuote(sendable, {
    sendResult: { name: 'QUO-1', contact_email: 'buyer@example.com', emailed: true },
  })
  button('Send quote').props.onClick()
  await settle()
  assert.equal(calls.send_quote.quote, 'QUO-1')
  assert.equal(calls.reload, 1)
  assert.deepEqual(calls.toasts, ['Quote sent and emailed to buyer@example.com'])
  assert.deepEqual(calls.warnings, [])
})

test('sending a quote warns when the email could not be sent', async () => {
  const { calls, button } = renderQuote(sendable, {
    sendResult: { name: 'QUO-1', contact_email: 'buyer@example.com', emailed: false },
  })
  button('Send quote').props.onClick()
  await settle()
  assert.equal(calls.reload, 1)
  assert.deepEqual(calls.toasts, [])
  assert.deepEqual(calls.warnings, [
    'Quote published. Email could not be sent — check email settings or share the quote with the buyer.',
  ])
})

test('a refused send neither reloads nor toasts success', async () => {
  const { calls, button } = renderQuote(sendable, { failing: ['send_quote'] })
  button('Send quote').props.onClick()
  await settle()
  assert.equal(calls.reload, 0)
  assert.deepEqual(calls.toasts, [])
})

test('the decline dialog uses v-model:open with top-level actions, and closes after the write', async () => {
  const { calls, dialog } = renderQuote(sendable)
  assert.equal(dialog().open, false)
  assert.equal(dialog().title, 'Withdraw quote')
  assert.equal(dialog().actions[0].label, 'Keep quote')
  const confirm = dialog().actions.at(-1)
  assert.equal(confirm.theme, 'red')
  await confirm.onClick()
  await settle()
  assert.equal(calls.decline_quote.quote, 'QUO-1')
  assert.equal(calls.reload, 1)
  assert.deepEqual(calls.toasts, ['Quote withdrawn'])
})

test('revising a live Quoted quote confirms first and opens the new revision when accepted', async () => {
  const cancelled = renderQuote({ ...sendable, status: 'Quoted', can_send: 0, can_revise: 1 }, { confirmResult: false })
  cancelled.button('Revise quote').props.onClick()
  await settle()
  assert.equal(cancelled.calls.confirms.length, 1)
  assert.equal(cancelled.calls.confirms[0].title, 'Cancel QUO-1 and create a revision?')
  assert.equal(cancelled.calls.confirms[0].cancelLabel, 'Keep current quote')
  assert.equal(cancelled.calls.confirms[0].confirmLabel, 'Cancel and revise')
  assert.deepEqual(cancelled.calls.pushed, [])

  const accepted = renderQuote({ ...sendable, status: 'Quoted', can_send: 0, can_revise: 1 }, { confirmResult: true })
  accepted.button('Revise quote').props.onClick()
  await settle()
  assert.equal(accepted.calls.confirms.length, 1)
  assert.deepEqual(accepted.calls.pushed, ['/quotes/QUO-2'])
})

test('revising an Expired quote labels the button Create revised draft and skips confirmation', async () => {
  const { calls, button } = renderQuote({ ...sendable, status: 'Expired', can_send: 0, can_revise: 1 })
  button('Create revised draft').props.onClick()
  await settle()
  assert.equal(calls.confirms.length, 0)
  assert.deepEqual(calls.pushed, ['/quotes/QUO-2'])
})

test('unsaved edits are guarded by useUnsavedGuard, which also covers revision switches', () => {
  const { calls } = renderQuote(sendable)
  assert.equal(Vue.toValue(calls.guard.dirty), false)
  assert.equal(calls.guard.title, 'Discard unsaved changes?')
})
