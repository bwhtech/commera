<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { findCustomPlugin } from '../ia/plugins'
import CustomPluginFrame from '../components/CustomPluginFrame.vue'
import NotFound from './NotFound.vue'

const route = useRoute()
const plugin = computed(() => findCustomPlugin(route.params.plugin))
const segments = computed(() => [route.params.path ?? []].flat().filter(Boolean))
</script>

<template>
  <NotFound v-if="!plugin" />
  <CustomPluginFrame v-else :key="plugin.app" :plugin="plugin" :segments="segments" :query="route.query" />
</template>
