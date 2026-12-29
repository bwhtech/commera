<template>
  <!-- Each pane of the split owns a header as tall as the page header, so their rules meet in one line. -->
  <header class="flex h-12 shrink-0 items-center gap-2 border-b px-5">
    <slot />
  </header>
</template>
