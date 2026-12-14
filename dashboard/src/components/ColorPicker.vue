<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { clamp, useEyeDropper } from '@vueuse/core'
import { Button, TextInput } from 'frappe-ui'
import { __ } from '../data/translation'

const color = defineModel({ type: String, default: '' })

const HEX_PATTERN = /^#?([0-9a-fA-F]{3}){1,2}$/
const KEY_STEPS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }

const colorMap = ref(null)
const hexInput = ref(null)
const hueMap = ref(null)
const colorSelectorPosition = ref({ x: 0, y: 0 })
const hueSelectorPosition = ref({ x: 0 })
let currentColor = ''

const { isSupported: canPickFromScreen, sRGBHex, open: pickFromScreen } = useEyeDropper()

function isHex(value) {
  return HEX_PATTERN.test((value ?? '').trim())
}

function normaliseHex(value) {
  const typed = (value ?? '').trim()
  if (!typed) return ''
  return typed.startsWith('#') ? typed : `#${typed}`
}

function hexToHsv(hex) {
  if (!isHex(hex)) return { hue: 0, saturation: 0, value: 0 }
  let digits = hex.trim().replace('#', '')
  if (digits.length === 3) {
    digits = digits
      .split('')
      .map((digit) => digit + digit)
      .join('')
  }

  const red = Number.parseInt(digits.slice(0, 2), 16)
  const green = Number.parseInt(digits.slice(2, 4), 16)
  const blue = Number.parseInt(digits.slice(4, 6), 16)
  const max = Math.max(red, green, blue)
  const spread = max - Math.min(red, green, blue)

  let hue = 0
  if (spread) {
    if (max === red) hue = (green - blue) / spread + (green < blue ? 6 : 0)
    else if (max === green) hue = (blue - red) / spread + 2
    else hue = (red - green) / spread + 4
    hue *= 60
  }
  return { hue, saturation: max ? spread / max : 0, value: max / 255 }
}

function hsvToHex(hue, saturation, value) {
  const high = value / 100
  const sector = Math.floor((hue / 360) * 6)
  const fraction = (hue / 360) * 6 - sector
  const low = high * (1 - saturation / 100)
  const falling = high * (1 - (fraction * saturation) / 100)
  const rising = high * (1 - ((1 - fraction) * saturation) / 100)
  const channels = [
    [high, rising, low],
    [falling, high, low],
    [low, high, rising],
    [low, falling, high],
    [rising, low, high],
    [high, low, falling],
  ][sector % 6]
  return `#${channels.map((channel) => Math.round(channel * 255).toString(16).padStart(2, '0')).join('')}`
}

const hue = computed(() => {
  const width = hueMap.value?.getBoundingClientRect().width || 1
  return Math.round(((hueSelectorPosition.value.x || 0) / width) * 360)
})

const saturationAndBrightness = computed(() => {
  const bounds = colorMap.value?.getBoundingClientRect()
  if (!bounds?.width || !bounds?.height) return { saturation: 0, brightness: 0 }
  return {
    saturation: Math.round((colorSelectorPosition.value.x / bounds.width) * 100),
    brightness: 100 - Math.round((colorSelectorPosition.value.y / bounds.height) * 100),
  }
})

const colorMapStyle = computed(() => ({
  background: `linear-gradient(0deg, black, transparent), linear-gradient(90deg, white, transparent), hsl(${hue.value}, 100%, 50%)`,
}))

const colorSelectorStyle = computed(() => ({
  left: `${colorSelectorPosition.value.x}px`,
  top: `${colorSelectorPosition.value.y}px`,
  backgroundColor: color.value || 'transparent',
}))

const hueSelectorStyle = computed(() => ({
  left: `${hueSelectorPosition.value.x}px`,
  backgroundColor: `hsl(${hue.value}, 100%, 50%)`,
}))

function setSelectorPosition(hex) {
  if (!hex) {
    colorSelectorPosition.value = { x: 0, y: 0 }
    hueSelectorPosition.value = { x: 0 }
    return
  }
  nextTick(() => {
    const { hue: hexHue, saturation, value } = hexToHsv(hex)
    const mapBounds = colorMap.value?.getBoundingClientRect()
    if (mapBounds?.width && mapBounds?.height) {
      colorSelectorPosition.value = {
        x: clamp(saturation * mapBounds.width, 0, mapBounds.width),
        y: clamp((1 - value) * mapBounds.height, 0, mapBounds.height),
      }
    }
    const hueWidth = hueMap.value?.getBoundingClientRect().width
    if (hueWidth) hueSelectorPosition.value = { x: (hexHue / 360) * hueWidth }
    currentColor = hex
  })
}

function updateColor() {
  nextTick(() => {
    if (!colorMap.value) return
    const { saturation, brightness } = saturationAndBrightness.value
    currentColor = hsvToHex(hue.value, saturation, brightness)
    color.value = currentColor
  })
}

function setColor(event) {
  const bounds = event.currentTarget.getBoundingClientRect()
  colorSelectorPosition.value = {
    x: clamp(event.clientX - bounds.left, 0, bounds.width),
    y: clamp(event.clientY - bounds.top, 0, bounds.height),
  }
  updateColor()
}

function setHue(event) {
  const bounds = event.currentTarget.getBoundingClientRect()
  hueSelectorPosition.value = { x: clamp(event.clientX - bounds.left, 0, bounds.width) }
  updateColor()
}

function startDrag(event, move) {
  event.currentTarget.setPointerCapture(event.pointerId)
  move(event)
}

function continueDrag(event, move) {
  if (event.currentTarget.hasPointerCapture(event.pointerId)) move(event)
}

function moveColorByKey(event) {
  const step = KEY_STEPS[event.key]
  if (!step) return
  event.preventDefault()
  const bounds = event.currentTarget.getBoundingClientRect()
  const distance = event.shiftKey ? 10 : 1
  colorSelectorPosition.value = {
    x: clamp(colorSelectorPosition.value.x + (step[0] * distance * bounds.width) / 100, 0, bounds.width),
    y: clamp(colorSelectorPosition.value.y + (step[1] * distance * bounds.height) / 100, 0, bounds.height),
  }
  updateColor()
}

function moveHueByKey(event) {
  const step = KEY_STEPS[event.key]
  if (!step) return
  event.preventDefault()
  const width = event.currentTarget.getBoundingClientRect().width
  const degrees = (step[0] || -step[1]) * (event.shiftKey ? 10 : 1)
  hueSelectorPosition.value = { x: clamp(hueSelectorPosition.value.x + (degrees / 360) * width, 0, width) }
  updateColor()
}

function setHex(typed) {
  const hex = normaliseHex(typed)
  if (!hex) {
    color.value = ''
    return
  }
  if (!isHex(hex)) return
  setSelectorPosition(hex)
  color.value = hex
}

async function pickColorFromScreen() {
  try {
    await pickFromScreen()
  } catch {
  }
}

watch(sRGBHex, (hex) => {
  if (hex) setHex(hex)
})

watch(
  color,
  (hex) => {
    if (hex === currentColor || (hex && !isHex(hex))) return
    setSelectorPosition(normaliseHex(hex))
  },
  { immediate: true },
)

defineExpose({ focus: () => hexInput.value?.focus() })
</script>

<template>
  <div class="flex w-full flex-col gap-3">
    <div
      ref="colorMap"
      class="relative h-28 w-full touch-none rounded-4 focus-visible:focus-ring"
      :style="colorMapStyle"
      role="slider"
      tabindex="0"
      :aria-label="__('Saturation and brightness')"
      :aria-valuenow="saturationAndBrightness.saturation"
      :aria-valuetext="__('Saturation {0}%, brightness {1}%', [saturationAndBrightness.saturation, saturationAndBrightness.brightness])"
      @pointerdown.prevent="startDrag($event, setColor)"
      @pointermove="continueDrag($event, setColor)"
      @keydown="moveColorByKey"
    >
      <span
        class="pointer-events-none absolute size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white shadow"
        :style="colorSelectorStyle"
      />
    </div>
    <div
      ref="hueMap"
      class="relative h-3 w-full touch-none rounded-full bg-[linear-gradient(90deg,hsl(0_100%_50%),hsl(60_100%_50%),hsl(120_100%_50%),hsl(180_100%_50%),hsl(240_100%_50%),hsl(300_100%_50%),hsl(360_100%_50%))] focus-visible:focus-ring"
      role="slider"
      tabindex="0"
      aria-valuemin="0"
      aria-valuemax="360"
      :aria-valuenow="hue"
      :aria-label="__('Hue')"
      @pointerdown.prevent="startDrag($event, setHue)"
      @pointermove="continueDrag($event, setHue)"
      @keydown="moveHueByKey"
    >
      <span
        class="pointer-events-none absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white shadow"
        :style="hueSelectorStyle"
      />
    </div>
    <div class="flex items-center gap-2">
      <TextInput
        ref="hexInput"
        :model-value="color"
        class="min-w-0 flex-1"
        placeholder="#000000"
        :aria-label="__('Hex')"
        @update:model-value="setHex"
      />
      <Button
        v-if="canPickFromScreen"
        icon="lucide-pipette"
        variant="subtle"
        :aria-label="__('Pick a colour from the screen')"
        @click="pickColorFromScreen"
      />
    </div>
  </div>
</template>
