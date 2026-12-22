import { readFile } from 'node:fs/promises'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`

export async function loadApiModule() {
  const source = await readFile(new URL('../../src/data/api.js', import.meta.url), 'utf8')
  const vueUrl = import.meta.resolve('vue')
  const errorsUrl = import.meta.resolve('../../src/data/errors.js')
  const frappeUiStub = moduleUrl('export const toast = { error() {} }; export const useCall = () => ({})')
  const transformed = source
    .replace("'vue'", `'${vueUrl}'`)
    .replace("'frappe-ui'", `'${frappeUiStub}'`)
    .replace("'./errors'", `'${errorsUrl}'`)
  return import(moduleUrl(transformed))
}
