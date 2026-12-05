import { useStorage } from '@vueuse/core'

export const dismissedTasks = useStorage('commera:home-dismissed-tasks', [])

// The shape Home's task section last settled into, 'cards', 'caught-up' or 'none', so the next load
// reserves that shape while the read is in flight. A first visit expects cards, as most stores have tasks.
export const lastTaskLayout = useStorage('commera:home-task-layout', 'cards')

// Home clears this on mount. `load` plays the short entrance; onboarding's hand-off sets `onboarding`.
export const homeArrival = { entrance: 'load' }

export function dismissTask(key) {
  if (!dismissedTasks.value.includes(key)) dismissedTasks.value = [...dismissedTasks.value, key]
}

export function restoreTasks() {
  dismissedTasks.value = []
}
