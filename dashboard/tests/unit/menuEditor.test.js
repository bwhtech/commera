import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'
import { errorMessage } from '../../src/data/errors.js'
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

test('NavigationEditor delete confirmation reflects live menu status and nested entry count', async () => {
  const dialogs = []
  const menuLive = Vue.ref(true)
  let preview = { label: 'Shop', count: 0 }
  let removeTrigger = null
  const component = loadComponent('components/storefront/NavigationEditor', {
    onBeforeRouteLeave() {},
    onBeforeRouteUpdate() {},
    onKeyStroke() {},
    useElementSize: () => ({ width: Vue.ref(1280) }),
    useMediaQuery: () => Vue.ref(false),
    useWindowSize: () => ({ width: Vue.ref(1280) }),
    usePageQuery: () => Vue.ref(true),
    useIsMobile: () => Vue.ref(false),
    useMenuList: () => ({ menus: Vue.ref([]) }),
    errorMessage: String,
    Button: shell, Dropdown: shell, Skeleton: shell, Tooltip: shell, Tree: shell,
    EmptyState: shell, AddMenuEntryDialog: shell, MenuSettings: shell, MenuTreeSkeleton: shell,
    NavInspector: {
      emits: ['remove'],
      render() {
        removeTrigger = (node) => this.$emit('remove', node)
        return Vue.h('div')
      },
    },
    dialog: { danger: (options) => dialogs.push(options) },
    toast: { success() {} },
    __: (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index]),
    useNavMenu: () => ({
      menu: Vue.ref([{ name: 'entry-1', label: 'Shop', visible: 1, children: [] }]),
      menuName: Vue.ref('main'),
      menuType: Vue.ref('Header'),
      menuLive,
      expandedKeys: Vue.ref([]),
      loaded: Vue.ref(true),
      ready: Vue.ref(true),
      panelOpen: Vue.ref(true),
      loadError: Vue.ref(null),
      selected: Vue.ref({ name: 'entry-1', label: 'Shop' }),
      selectedName: Vue.ref('entry-1'),
      settingsOpen: Vue.ref(false),
      addingUnder: Vue.ref(''),
      addingOpen: Vue.ref(false),
      savedTreeScrollTop: Vue.ref(0),
      findNode: () => ({ name: 'entry-1', label: 'Shop', children: [] }),
      loading: Vue.ref(false),
      load: async () => {},
      call: async () => preview,
      mutate: async () => ({}),
      depthOf: () => 1,
      canNest: () => true,
      canAddChild: () => true,
      validParentsFor: () => [],
      guardDirty: async () => true,
      openAddDialog() {},
    }),
  })
  const fixture = mount({ render: () => Vue.h(component, { menuId: 'main' }) })
  try {
    await Vue.nextTick()
    await removeTrigger({ name: 'entry-1' })
    assert.equal(dialogs.at(-1).confirmLabel, 'Delete entry')
    assert.equal(
      dialogs.at(-1).message,
      'Removes this entry from the menu on your store straight away. Linked collections, products, and pages are not deleted.',
    )

    preview = { label: 'Shop', count: 1 }
    await removeTrigger({ name: 'entry-1' })
    assert.equal(dialogs.at(-1).confirmLabel, 'Delete entries')
    assert.equal(
      dialogs.at(-1).message,
      'Removes this entry and 1 nested entry from your store straight away. Linked collections, products, and pages are not deleted.',
    )

    menuLive.value = false
    preview = { label: 'Shop', count: 3 }
    await removeTrigger({ name: 'entry-1' })
    assert.equal(dialogs.at(-1).confirmLabel, 'Delete entries')
    assert.equal(
      dialogs.at(-1).message,
      'Removes this entry and 3 nested entries. Linked collections, products, and pages are not deleted.',
    )
  } finally {
    fixture.unmount()
  }
})

test('NavigationEditor shows a helpful fallback description when loading fails without a server message', async () => {
  const loadError = Vue.ref(new Error('ConnectionError (Traceback)'))
  const component = loadComponent('components/storefront/NavigationEditor', {
    onBeforeRouteLeave() {},
    onBeforeRouteUpdate() {},
    onKeyStroke() {},
    useElementSize: () => ({ width: Vue.ref(1280) }),
    useMediaQuery: () => Vue.ref(false),
    useWindowSize: () => ({ width: Vue.ref(1280) }),
    usePageQuery: () => Vue.ref(true),
    useIsMobile: () => Vue.ref(false),
    useMenuList: () => ({ menus: Vue.ref([]) }),
    errorMessage,
    Button: shell, Dropdown: shell, Skeleton: shell, Tooltip: shell, Tree: shell,
    EmptyState: {
      props: ['title', 'description'],
      render() {
        return Vue.h('empty-state', { title: this.title, description: this.description }, this.$slots.actions?.())
      },
    },
    AddMenuEntryDialog: shell, MenuSettings: shell, MenuTreeSkeleton: shell, NavInspector: shell,
    dialog: { danger() {} },
    toast: { success() {} },
    __: (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index]),
    useNavMenu: () => ({
      menu: Vue.ref([]),
      menuName: Vue.ref('main'),
      menuType: Vue.ref('Header'),
      menuLive: Vue.ref(false),
      expandedKeys: Vue.ref([]),
      loaded: Vue.ref(true),
      ready: Vue.ref(false),
      panelOpen: Vue.ref(false),
      loadError,
      selected: Vue.ref(null),
      selectedName: Vue.ref(null),
      settingsOpen: Vue.ref(false),
      addingUnder: Vue.ref(''),
      addingOpen: Vue.ref(false),
      savedTreeScrollTop: Vue.ref(0),
      findNode: () => null,
      loading: Vue.ref(false),
      load: async () => {},
      call: async () => null,
      mutate: async () => null,
      depthOf: () => 0,
      canNest: () => true,
      canAddChild: () => true,
      validParentsFor: () => [],
      guardDirty: async () => true,
      openAddDialog() {},
    }),
  })
  const fixture = mount({ render: () => Vue.h(component, { menuId: 'main' }) })
  try {
    await Vue.nextTick()
    const emptyState = findNode(fixture.root, (node) => node.type === 'empty-state')
    assert.equal(emptyState.props.title, 'Could not load this menu')
    assert.equal(emptyState.props.description, 'Check your connection and try again.')
  } finally {
    fixture.unmount()
  }
})
