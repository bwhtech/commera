import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')

test('every event a plugin can hear has a translated label', () => {
  const catalog = read('../../../commera/sdk/events.py')
  const names = ['WEBHOOK_EVENTS', 'INTERNAL_EVENTS'].flatMap((group) => {
    const [, body] = catalog.match(new RegExp(`${group}: tuple\\[str, \\.\\.\\.\\] = \\(([^)]*)\\)`))
    return [...body.matchAll(/"(\w+)"/g)].map(([, name]) => name)
  })
  const labels = read('../../src/data/pluginEvents.js').match(/EVENT_LABELS = \{([^}]*)\}/)[1]

  assert.ok(names.length > 10)
  assert.deepEqual(names.filter((name) => !labels.includes(`${name}: __('`)), [])
})
