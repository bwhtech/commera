import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createWriteQueue } from '../../src/utils/sequence.js'

const deferred = () => {
  let resolve, reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

test('a second write waits until the first settles, so a shared request is never aborted', async () => {
  const queue = createWriteQueue()
  const first = deferred()
  const started = []
  const one = queue(() => { started.push('one'); return first.promise })
  const two = queue(() => { started.push('two'); return 'second' })
  await Promise.resolve()
  assert.deepEqual(started, ['one'])
  first.resolve('first')
  assert.equal(await one, 'first')
  assert.equal(await two, 'second')
  assert.deepEqual(started, ['one', 'two'])
})

test('a refused write rejects its own caller and does not block the next one', async () => {
  const queue = createWriteQueue()
  const refused = queue(() => Promise.reject(new Error('refused')))
  const next = queue(() => 'ok')
  await assert.rejects(refused, /refused/)
  assert.equal(await next, 'ok')
})
