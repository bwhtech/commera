import { telemetryPlugin, useTelemetry } from '@framework/ui/telemetry/index.ts'
import { bootValue } from './data/boot'

export function installTelemetry(app, router) {
  if (bootValue('user', 'Guest') === 'Guest') return
  app.use(telemetryPlugin, { app_name: 'commera', router })
}

export function captureEvent(event, properties = {}) {
  useTelemetry().capture(event, { app_version: bootValue('app_version', ''), entry: 'dashboard', ...properties })
}
