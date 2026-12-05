<script setup>
/**
 * A skeleton for one line of text that is exactly as tall as that line will be.
 *
 * It holds a non-breaking space in the font it inherits and draws the bar over it, so the line box
 * comes from the same font size and line height as the real text: swapping the text in moves nothing.
 * A fixed-height block cannot promise that, because it drifts as soon as the type scale does.
 * Give it the real line's font class and the bar's width, e.g. `class="w-24 text-2xl"`.
 */
import { Skeleton } from 'frappe-ui'
</script>

<template>
  <!-- inset-y in em: the bar keeps the same share of the line at any font size. -->
  <span class="relative block max-w-full" aria-hidden="true">&nbsp;<Skeleton class="absolute inset-x-0 inset-y-[0.2em] rounded-4" /></span>
</template>
