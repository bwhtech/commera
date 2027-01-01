import { useSessionStorage, useStorage } from '@vueuse/core'
import { currentUser } from '../data/boot.js'

export const dismissedTasks = useStorage('commera:home-dismissed-tasks', [])

// The shape Home's task section last settled into, 'cards', 'caught-up' or 'none', so the next load
// reserves that shape while the read is in flight. A first visit expects cards, as most stores have tasks.
export const lastTaskLayout = useStorage('commera:home-task-layout', 'cards')

// Home consumes the hand-off once, even when a currency change reloads the dashboard on the way.
export const homeArrival = useSessionStorage(`commera:home-arrival:${currentUser}`, 'load', {
  flush: 'sync',
  writeDefaults: false,
  listenToStorageChanges: false,
})

export function dismissTask(key) {
  if (!dismissedTasks.value.includes(key)) dismissedTasks.value = [...dismissedTasks.value, key]
}

export function restoreTasks() {
  dismissedTasks.value = []
}
