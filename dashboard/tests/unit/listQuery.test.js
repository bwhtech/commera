import { describe, expect, it, vi, beforeEach } from 'vitest'
import { nextTick, reactive } from 'vue'

const route = reactive({ query: {} })
const router = { replace: vi.fn(({ query }) => (route.query = query)) }
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => router }))

const { useListQuery } = await import('../../src/utils/useListQuery.js')

describe('useListQuery', () => {
  beforeEach(() => {
    route.query = {}
    router.replace.mockClear()
  })

  it('reads the view back from the URL', () => {
    route.query = { tab: 'open', page: '3', filters: '{"customer":"Ananya"}' }
    const state = useListQuery({ tab: 'all', page: 1, search: '', filters: {} })
    expect(state.tab.value).toBe('open')
    expect(state.page.value).toBe(3)
    expect(state.search.value).toBe('')
    expect(state.filters.value).toEqual({ customer: 'Ananya' })
  })

  it('keeps defaults out of the URL and writes changed values', async () => {
    const state = useListQuery({ tab: 'all', page: 1, filters: {} })
    state.tab.value = 'closed'
    state.filters.value = { total: 5 }
    await nextTick()
    expect(route.query).toEqual({ tab: 'closed', filters: '{"total":5}' })
    state.tab.value = 'all'
    await nextTick()
    expect(route.query).toEqual({ filters: '{"total":5}' })
  })

  it('falls back to the default on a broken value', () => {
    route.query = { page: 'abc', filters: '{oops' }
    const state = useListQuery({ page: 1, filters: {} })
    expect(state.page.value).toBe(1)
    expect(state.filters.value).toEqual({})
  })
})
