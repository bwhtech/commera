import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupMenus, pickDefaultMenu } from '../../src/utils/menuGroups.js'

const TYPES = [
  { label: 'Header', value: 'Header' },
  { label: 'Footer', value: 'Footer' },
]
const MENUS = [
  { name: 'a', title: 'Campaign footer', menu_type: 'Footer', in_use: false },
  { name: 'b', title: 'Footer', menu_type: 'Footer', in_use: true },
  { name: 'c', title: 'Holiday sale', menu_type: 'Header', in_use: false },
  { name: 'd', title: 'Main menu', menu_type: 'Header', in_use: true },
]
const names = (groups) => groups.map((group) => [group.type, group.menus.map((menu) => menu.name)])

test('menus are grouped by type, headers first', () => {
  assert.deepEqual(names(groupMenus(MENUS, TYPES)), [['Header', ['c', 'd']], ['Footer', ['a', 'b']]])
})

test('a search ignores case and drops the groups it empties', () => {
  assert.deepEqual(names(groupMenus(MENUS, TYPES, ' FOOTER ')), [['Footer', ['a', 'b']]])
  assert.deepEqual(groupMenus(MENUS, TYPES, 'nothing'), [])
})

test('the last opened menu is the default while it is still listed', () => {
  assert.equal(pickDefaultMenu(MENUS, TYPES, 'a').name, 'a')
  assert.equal(pickDefaultMenu(MENUS, TYPES, 'deleted').name, 'd')
})

test('without a live menu the first one listed is the default', () => {
  const drafts = MENUS.map((menu) => ({ ...menu, in_use: false }))
  assert.equal(pickDefaultMenu(drafts, TYPES, null).name, 'c')
  assert.equal(pickDefaultMenu([], TYPES, null), null)
})
