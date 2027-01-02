import { execFileSync, execSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { buildCommandOf, readPluginApps } from './pluginApps.js'

// Runs after the dashboard build, because each plugin checks its classes and imports against what that build wrote.
const failed = []
for (const app of readPluginApps()) {
  const { command, args, cwd } = buildCommandOf(app)
  if (!existsSync(join(cwd, 'package.json'))) {
    console.warn(`Skipping Commera plugin ${app}: no package.json in ${cwd} (run \`bench commera init\` in apps/${app}).`)
    continue
  }
  console.log(`\nBuilding Commera plugin ${app}`)
  try {
    if (!existsSync(join(cwd, 'node_modules'))) execSync('yarn install --frozen-lockfile', { cwd, stdio: 'inherit' })
    execFileSync(command, args, { cwd, stdio: 'inherit' })
  } catch (error) {
    const detail = error?.status != null ? `exit ${error.status}` : (error?.message || 'build failed')
    failed.push(`${app} (${detail})`)
  }
}

if (failed.length) {
  console.error(`\nCommera plugins that failed to build: ${failed.join(', ')}`)
  process.exit(1)
}
