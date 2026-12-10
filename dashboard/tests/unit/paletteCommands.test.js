import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFileSync } from 'node:fs'
import { CREATE_COMMANDS, EXTRA_DESTINATIONS, navigationCommands } from '../../src/ia/commands.js'
import { CORE_SECTIONS } from '../../src/ia/navItems.js'

const commands = navigationCommands(CORE_SECTIONS)
const commandTargets = commands.map((command) => command.to)

function sidebarTargets(sections) {
  return sections.flatMap((section) =>
    section.items.flatMap((item) => (item.children ? item.children.map((child) => child.to) : [item.to])),
  )
}

test('every sidebar destination has a palette command', () => {
  const targets = sidebarTargets(CORE_SECTIONS)
  assert.ok(targets.includes('/storefront/menus'))
  for (const to of targets) assert.ok(commandTargets.includes(to), `no command for ${to}`)
})

test('a disclosure parent is not a command, its reports are, under its name', () => {
  assert.ok(!commandTargets.includes('/analytics'))
  const revenue = commands.find((command) => command.to === '/analytics/revenue')
  assert.equal(revenue.suffix, 'Analytics')
})

test('tools reached from a section are commands too, filed under that section', () => {
  for (const { to } of EXTRA_DESTINATIONS) {
    assert.equal(commands.find((command) => command.to === to)?.suffix, 'Catalog')
  }
})

test('a store without core sections gets no core destinations', () => {
  assert.deepEqual(navigationCommands([{ id: 'plugins', label: 'Plugins', items: [{ label: 'Jobs', to: '/plugins/jobs' }] }]), [])
})

test('command ids are unique', () => {
  const ids = [...commands, ...CREATE_COMMANDS].map((command) => command.id)
  assert.equal(new Set(ids).size, ids.length)
})

test('Navigation is found by the words merchants type', () => {
  const navigation = commands.find((command) => command.to === '/storefront/menus')
  for (const word of ['menu', 'header', 'footer']) assert.ok(navigation.keywords.includes(word))
})

test('every record a merchant creates from the dashboard has an "add new" command', () => {
  const ids = CREATE_COMMANDS.map((command) => command.id)
  for (const id of ['new-product', 'new-collection', 'new-discount', 'new-attribute', 'new-menu', 'new-page', 'new-theme']) {
    assert.ok(ids.includes(id), `missing ${id}`)
  }
  for (const command of CREATE_COMMANDS) {
    assert.ok(typeof command.run === 'function' || command.to, `${command.id} does nothing`)
    assert.ok(command.keywords.includes('add') && command.keywords.includes('new'))
  }
})

// A create command that routes with ?new=1 only works if the page it lands on listens for it.
test('every ?new=1 target page opens its dialog from the query', () => {
  const pages = {
    '/collections': 'pages/Collections.vue',
    '/discounts': 'pages/Discounts.vue',
    '/attributes': 'pages/Attributes.vue',
    '/storefront/theme': 'pages/storefront/Themes.vue',
    '/storefront/menus': 'pages/storefront/Navigation.vue',
  }
  for (const command of CREATE_COMMANDS.filter((each) => each.to?.query?.new)) {
    const file = pages[command.to.path]
    assert.ok(file, `no page mapped for ${command.to.path}`)
    const source = readFileSync(new URL(`../../src/${file}`, import.meta.url), 'utf8')
    assert.match(source, /useCreateQuery\(/, `${file} ignores ?new=1`)
  }
})
