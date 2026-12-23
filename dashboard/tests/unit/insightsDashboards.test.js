import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { INSIGHTS_DASHBOARDS, refundShare, toMenuOptions } from '../../src/data/analytics.js'
import { getAvailableReports, REPORTS } from '../../src/ia/navItems.js'

const WORKBOOK = new URL('../../../commera/commera_ecommerce/insights_workbook/commera/commera.json', import.meta.url)

test('every report opens a dashboard the workbook ships, and every shipped dashboard has a report', () => {
  const shipped = Object.keys(JSON.parse(readFileSync(WORKBOOK, 'utf8')).dashboards)
  assert.deepEqual(Object.values(INSIGHTS_DASHBOARDS).sort(), shipped.sort())
})

test('every report has a sidebar link', () => {
  const links = REPORTS.map(({ to }) => to.replace('/analytics/', ''))
  assert.deepEqual(links.sort(), Object.keys(INSIGHTS_DASHBOARDS).sort())
})

test('a store without Insights sees only the reports Commera draws itself', () => {
  const paths = (insightsInstalled) => getAvailableReports(insightsInstalled).map(({ to }) => to)
  assert.deepEqual(paths(false), ['/analytics/sales', '/analytics/storefront'])
  assert.equal(paths(true).length, 4)
})

test('the refund share is a percent of order value, and zero for a period without orders', () => {
  const share = (revenue, refunds) => refundShare({ revenue: { value: revenue }, refunds: { value: refunds } })
  assert.equal(share(30000, 1000), 3.3)
  assert.equal(share(5000, 5000), 100)
  assert.equal(share(0, 0), 0)
})

test('a dashboard action keeps its handler and gets a lucide icon', () => {
  const refresh = () => {}
  assert.deepEqual(toMenuOptions([{ label: 'Refresh', icon: 'refresh-ccw', onClick: refresh }]), [
    { label: 'Refresh', icon: 'lucide-refresh-ccw', onClick: refresh },
  ])
})

test('a dashboard link opens in a new tab', (t) => {
  const open = t.mock.fn()
  globalThis.window = { open }
  t.after(() => delete globalThis.window)
  toMenuOptions([{ label: 'Open in Insights', icon: 'pencil', href: '/insights' }])[0].onClick()
  assert.deepEqual(open.mock.calls[0].arguments, ['/insights', '_blank', 'noopener'])
})
