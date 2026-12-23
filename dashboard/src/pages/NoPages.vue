<script setup>
import { Button } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import EmptyState from '../components/EmptyState.vue'
import { canBuildCustomPlugins } from '../data/boot'
import { openSettings } from '../ia/settingsRoute'
</script>

<template>
  <AppPageHeader title="Commera" />

  <PageBody>
    <EmptyState
      icon="lucide-lock"
      :title="__('No pages are available to you yet')"
      :description="__('Ask your store admin to give you access to an app.')"
    >
      <template v-if="canBuildCustomPlugins" #actions>
        <Button :label="__('Open plugin settings')" icon-left="lucide-blocks" @click="openSettings('plugins')" />
      </template>
    </EmptyState>
  </PageBody>
</template>
