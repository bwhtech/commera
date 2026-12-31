import { onScopeDispose, ref } from 'vue'

// Counts from a deadline, because a phone stops timers while the merchant reads the email.
export function useCountdown() {
  const seconds = ref(0)
  let deadline = 0
  let timer

  function tick() {
    seconds.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
    if (!seconds.value) clearInterval(timer)
  }

  function start(duration) {
    clearInterval(timer)
    deadline = Date.now() + duration * 1000
    timer = setInterval(tick, 250)
    tick()
  }

  onScopeDispose(() => clearInterval(timer))
  return { seconds, start }
}
