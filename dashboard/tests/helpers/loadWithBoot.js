import { readFile } from 'node:fs/promises'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`

let loads = 0

/** A fresh copy of a source module that sees `boot`, with each import replaced by a stub's source. */
export async function loadWithBoot(path, boot, stubs) {
  const flags = Object.entries(boot).map(([name, value]) => `export const ${name} = ${JSON.stringify(value)}`)
  const sources = { boot: flags.join('\n'), translation: 'export const __ = (text) => text', ...stubs }
  let source = await readFile(new URL(`../../src/${path}`, import.meta.url), 'utf8')
  source = source.replace("'vue'", `'${import.meta.resolve('vue')}'`)
  source = source.replace("'vue-router'", `'${import.meta.resolve('vue-router')}'`)
  for (const [name, stub] of Object.entries(sources)) {
    source = source.replace(new RegExp(`'[^']*/${name}(\\.js)?'`, 'g'), `'${moduleUrl(stub)}'`)
  }
  return import(moduleUrl(`${source}\n// ${++loads}`))
}
