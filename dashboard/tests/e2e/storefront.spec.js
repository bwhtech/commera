// Write lane over the Navigation screen: the list of menus and the editor of one menu.
import assert from 'node:assert/strict'
import { describe } from 'node:test'
import {
  PREFIX,
  adminGet,
  adminPost,
  clickByText,
  goto,
  onCleanup,
  realProblems,
  text,
  uiTest,
  useSession,
  wait,
} from './harness.js'

const HEADER_MENU = `${PREFIX} Header`
const FOOTER_MENU = `${PREFIX} Footer`
const NAV_ENTRY = `${PREFIX} Nav`
const NAV_CHILD = `${PREFIX} Nav Child`
const FOOTER_COLUMN = `${PREFIX} Column`

const created = { menus: [] }

async function createMenu(page, title, menuType) {
  const menu = await adminPost(page, 'menus.create_menu', { title, menu_type: menuType })
  created.menus.push(menu.name)
  return menu.name
}

function menuRoute(name) {
  return `/storefront/menus/${encodeURIComponent(name)}`
}

// The ellipsis button lives inside the row, so it is found by the row's own label
// rather than by position — rows move as soon as anything is added above them.
async function openRowMenu(page, label, ariaLabel) {
  const handle = await page.evaluateHandle(
    (needle, aria) => {
      const buttons = Array.from(document.querySelectorAll(`button[aria-label="${aria}"]`))
      return buttons.find((button) => {
        const row = button.closest('div, li')
        const container = row?.parentElement?.closest('div') ?? row
        return (container?.innerText || '').trim().split('\n')[0] === needle
      })
    },
    label,
    ariaLabel,
  )
  const element = handle.asElement()
  if (!element) throw new Error(`no "${ariaLabel}" menu for row "${label}"`)
  await element.click()
  await wait(700)
}

async function typeIntoDialog(page, value) {
  const input = await page.$('[role="dialog"] input')
  if (!input) throw new Error('the dialog has no text field')
  await input.click({ clickCount: 3 })
  await page.keyboard.type(value, { delay: 15 })
}

describe('storefront', () => {
  const session = useSession()

  onCleanup(session, async ({ page }) => {
    for (const name of created.menus) {
      await adminPost(page, 'menus.delete_menu', { name }).catch(() => {})
    }
  })

  uiTest(session, 'lists a new menu with its type', async () => {
    const { page } = session
    await createMenu(page, FOOTER_MENU, 'Footer')

    await goto(page, '/storefront/menus')
    const screen = await text(page)
    assert.ok(screen.includes(FOOTER_MENU), 'the new menu is not in the list')
    assert.deepEqual(realProblems(session.problems), [], 'the menu list reported browser problems')
  })

  uiTest(session, 'adds and deletes a navigation section', async () => {
    const { page } = session
    const menu = await createMenu(page, HEADER_MENU, 'Header')
    await goto(page, menuRoute(menu))

    await clickByText(page, 'button', 'Add section', { pause: 900 })
    await typeIntoDialog(page, NAV_ENTRY)
    await clickByText(page, '[role="dialog"] button', 'Add', { pause: 2000 })

    // Reload before asserting: an entry that only exists in the client's copy of the
    // tree looks identical on screen to one the server accepted.
    await goto(page, menuRoute(menu))
    assert.ok((await text(page)).includes(NAV_ENTRY), 'the new section did not survive a reload')
    const tree = await adminGet(page, 'menus.get_editor_data', { menu })
    assert.ok(tree.menu.some((row) => row.label === NAV_ENTRY), 'the new section is not persisted')

    await openRowMenu(page, NAV_ENTRY, 'Entry actions')
    await clickByText(page, '[role="menuitem"]', 'Delete', { pause: 1200 })
    await clickByText(page, '[role="dialog"] button', 'Delete', { pause: 2000 })

    await goto(page, menuRoute(menu))
    assert.ok(!(await text(page)).includes(NAV_ENTRY), 'the deleted section came back after a reload')
    const after = await adminGet(page, 'menus.get_editor_data', { menu })
    assert.ok(!after.menu.some((row) => row.label === NAV_ENTRY), 'the section is still persisted')

    assert.deepEqual(realProblems(session.problems), [], 'the navigation editor reported browser problems')
  })

  uiTest(session, 'shows an entry added inside a section without expanding it', async () => {
    const { page } = session
    const menu = created.menus.find(Boolean) ?? (await createMenu(page, HEADER_MENU, 'Header'))
    const parent = await adminPost(page, 'menus.add_node', { menu, display_name: NAV_ENTRY })
    assert.ok(parent.menu.some((row) => row.label === NAV_ENTRY), 'the API did not create the section')

    await goto(page, menuRoute(menu))
    await openRowMenu(page, NAV_ENTRY, 'Entry actions')
    await clickByText(page, '[role="menuitem"]', 'Add entry inside', { pause: 900 })
    await typeIntoDialog(page, NAV_CHILD)
    await clickByText(page, '[role="dialog"] button', 'Add', { pause: 2000 })

    const child = (await adminGet(page, 'menus.get_editor_data', { menu })).menu
      .find((row) => row.label === NAV_ENTRY)?.children.find((row) => row.label === NAV_CHILD)
    assert.ok(child, 'the child entry is not persisted under its section')
    assert.ok((await text(page)).includes(NAV_CHILD), 'the new child is hidden inside a collapsed section')

    await goto(page, menuRoute(menu))
    assert.ok((await text(page)).includes(NAV_CHILD), 'top-level sections no longer open on load')
    assert.deepEqual(realProblems(session.problems), [], 'the navigation editor reported browser problems')
  })

  uiTest(session, 'draws an icon on every editor menu item', async () => {
    const { page } = session
    const menu = created.menus.find(Boolean) ?? (await createMenu(page, HEADER_MENU, 'Header'))
    await adminPost(page, 'menus.add_node', { menu, display_name: `${NAV_ENTRY} Icons` })
    const missing = []
    for (const aria of ['Entry actions', 'Menu actions']) {
      await goto(page, menuRoute(menu))
      const trigger = await page.$(`button[aria-label="${aria}"]`)
      assert.ok(trigger, `no "${aria}" menu on screen`)
      await trigger.click()
      await wait(700)
      const items = await page.$$eval('[role="menuitem"]', (nodes) =>
        nodes.map((node) => ({ label: node.innerText.trim(), icon: Boolean(node.querySelector('svg, [class*="lucide-"]')) })),
      )
      assert.ok(items.length, `the "${aria}" menu opened empty`)
      missing.push(...items.filter((item) => !item.icon).map((item) => `${aria}: ${item.label}`))
      await page.keyboard.press('Escape')
    }
    assert.deepEqual(missing, [], 'menu items without an icon')
  })

  uiTest(session, 'adds a footer column and deletes the menu', async () => {
    const { page } = session
    const menu = await createMenu(page, `${FOOTER_MENU} Delete`, 'Footer')
    await goto(page, menuRoute(menu))

    await clickByText(page, 'button', 'Add column', { pause: 900 })
    await typeIntoDialog(page, FOOTER_COLUMN)
    await clickByText(page, '[role="dialog"] button', 'Add', { pause: 2000 })
    const tree = await adminGet(page, 'menus.get_editor_data', { menu })
    assert.ok(tree.menu.some((row) => row.label === FOOTER_COLUMN), 'the new column is not persisted')

    await page.click('button[aria-label="Menu actions"]')
    await wait(700)
    await clickByText(page, '[role="menuitem"]', 'Delete menu', { pause: 900 })
    await clickByText(page, '[role="dialog"] button', 'Delete menu', { pause: 2000 })

    const menus = await adminGet(page, 'menus.get_menus')
    assert.ok(!menus.some((row) => row.name === menu), 'the deleted menu is still persisted')
    assert.deepEqual(realProblems(session.problems), [], 'the footer editor reported browser problems')
  })
})
