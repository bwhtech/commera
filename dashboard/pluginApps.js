import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

export const BENCH = fileURLToPath(new URL('../../..', import.meta.url))
// Outside the emptied outDir: bench builds apps in parallel, and the plugin kit reads these while commera rebuilds.
export const PLUGIN_HOST_DIR = fileURLToPath(new URL('../commera/public/plugin-host', import.meta.url))
export const CORE_DIR = fileURLToPath(new URL('../core_plugins', import.meta.url))
const CORE_OUT_DIR = fileURLToPath(new URL('../commera/public/core_plugins', import.meta.url))

export function readPluginApps() {
  const appsFile = join(BENCH, 'sites', 'apps.txt')
  const benchApps = existsSync(appsFile) ? readFileSync(appsFile, 'utf8').split('\n') : []
  const coreApps = readdirSync(CORE_DIR, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name !== 'node_modules')
    .map((entry) => entry.name)
  return [...new Set([...benchApps, ...coreApps].map((app) => app.trim()))].filter(
    (app) => app && app !== 'commera' && existsSync(sourceDirOf(app)),
  )
}

function ownSourceDirOf(app) {
  return join(BENCH, 'apps', app, 'commera')
}

// An app's own commera/ folder wins, so an app that ships its own plugin replaces the one Commera ships for it.
export function isCorePlugin(app) {
  return !existsSync(ownSourceDirOf(app)) && existsSync(join(CORE_DIR, app))
}

export function sourceDirOf(app) {
  return isCorePlugin(app) ? join(CORE_DIR, app) : ownSourceDirOf(app)
}

export function outDirOf(app) {
  return isCorePlugin(app) ? join(CORE_OUT_DIR, app) : join(BENCH, 'apps', app, app, 'public', 'commera')
}

export function buildCommandOf(app) {
  return isCorePlugin(app)
    ? { command: 'node', args: ['build.js', app], cwd: CORE_DIR }
    : { command: 'yarn', args: ['build'], cwd: join(BENCH, 'apps', app) }
}
