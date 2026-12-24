<script setup>
import { useRoute } from 'vue-router'
import ThemeLayoutEditor from './ThemeLayoutEditor.vue'

const route = useRoute()
</script>

<template>
  <!-- The editor is built for one theme, so a link to another theme mounts a fresh one. -->
  <ThemeLayoutEditor :key="String(route.params.theme)" />
</template>
