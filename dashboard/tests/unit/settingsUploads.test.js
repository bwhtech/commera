import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'
import { test } from 'node:test'
import * as Vue from 'vue'
import { PUBLIC_FILE, PUBLIC_IMAGE } from '../../src/data/publicUploads.js'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'

const source = new URL('../../src/', import.meta.url)

async function uploadInto(field) {
  const uploads = []
  const Control = loadComponent('components/settings/SettingsFieldControl', {
    ...Object.fromEntries(
      ['Button', 'Select', 'Switch', 'Textarea', 'TextInput', 'Thumb'].map((name) => [name, shell]),
    ),
    SettingsCollectionControl: shell,
    SettingsLinkControl: shell,
    SettingsProductsControl: shell,
    PUBLIC_FILE,
    PUBLIC_IMAGE,
    toast: { error() {} },
    errorMessage: String,
    useFileUpload: () => ({
      isUploading: Vue.ref(false),
      upload: async (file, options) => {
        uploads.push(options)
        return { file_url: '/files/a' }
      },
    }),
    __: (text) => text,
  })
  const view = mount({ render: () => Vue.h(Control, { field: { fieldname: 'file', label: 'File', ...field } }) })
  const input = findNode(view.root, (node) => node.type === 'input')
  await input.props.onChange({ target: { files: [{ name: 'a' }], value: 'a' } })
  view.unmount()
  return uploads[0]
}

test('a settings file is private unless shoppers see it', async () => {
  assert.deepEqual(await uploadInto({ fieldtype: 'Attach' }), { private: true })
  assert.deepEqual(await uploadInto({ fieldtype: 'Attach', is_public_file: true }), PUBLIC_FILE)
  assert.deepEqual(await uploadInto({ fieldtype: 'Attach Image' }), PUBLIC_IMAGE)
})

test('no screen turns data into markup, or uploads a public file the server does not check', async () => {
  const files = (await readdir(source, { recursive: true })).filter((path) => /\.(vue|js)$/.test(path))
  for (const path of files) {
    const code = await readFile(new URL(path, source), 'utf8')
    assert.doesNotMatch(code, /\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML/, path)
    if (path !== 'data/publicUploads.js') assert.doesNotMatch(code, /private:\s*false/, path)
  }
})
