import { io } from 'socket.io-client'
import { bootValue } from './data/boot'
import { hostMount, isMounted } from './data/host'

let sharedSocket = null

/** The site's realtime connection; shared across timeline and background job listeners. */
export function createSocket() {
  const { protocol, hostname, port } = window.location
  const site = bootValue('site_name', hostname)
  // When mounted behind a Control plane, the edge proxies socket.io under the mount prefix.
  if (isMounted) {
    return io(`${window.location.origin}/${site}`, {
      path: `${hostMount}/socket.io`,
      withCredentials: true,
      reconnectionDelay: 2000,
      reconnectionDelayMax: 30000,
      randomizationFactor: 0.5,
    })
  }
  // A dev server runs on its own port, and realtime on the bench's; behind a proxy both share the origin.
  const origin = port ? `${protocol}//${hostname}:${bootValue('socketio_port', 9000)}` : window.location.origin
  return io(`${origin}/${site}`, {
    withCredentials: true,
    reconnectionDelay: 2000,
    reconnectionDelayMax: 30000,
    randomizationFactor: 0.5,
  })
}

export function getSocket() {
  if (!sharedSocket) sharedSocket = createSocket()
  return sharedSocket
}
