<script setup>
import { computed, ref } from 'vue'
import { Avatar, Button, SettingsBody, SettingsRow, Skeleton, toast, useFileUpload } from 'frappe-ui'
import EditName from './EditName.vue'
import EmptyState from '../../EmptyState.vue'
import SettingsPanelHeader from '../SettingsPanelHeader.vue'
import { useAdminAction } from '../../../data/api'
import { errorMessage } from '../../../data/errors'
import { PUBLIC_IMAGE } from '../../../data/publicUploads'
import { __ } from '../../../data/translation'
import { onSettingsClose } from '../../../ia/settings'
import { personName } from '../../../data/users'

const props = defineProps({
  request: { type: Object, required: true },
})

const emit = defineEmits(['changePassword'])

const profile = computed(() => props.request.data)
const name = computed(() => personName(profile.value))

const isEditingName = ref(false)
onSettingsClose(() => (isEditingName.value = false))

const save = useAdminAction('settings.save_profile')
const { upload, isUploading } = useFileUpload()
const fileInput = ref(null)
const isSavingPhoto = computed(() => isUploading.value || save.loading)

function onNameSaved() {
  isEditingName.value = false
  props.request.reload()
}

async function savePhoto(url, message) {
  try {
    await save.submit({ user_image: url })
  } catch {
    return
  }
  toast.success(message)
  props.request.reload()
}

async function uploadPhoto(event) {
  const [file] = event.target.files
  event.target.value = ''
  if (!file) return
  if (!file.type.startsWith('image/')) {
    toast.error(__('Choose an image file'))
    return
  }
  let uploaded
  try {
    uploaded = await upload(file, PUBLIC_IMAGE)
  } catch (error) {
    toast.error(__('Could not upload {0}', [file.name]), { description: errorMessage(error) })
    return
  }
  await savePhoto(uploaded.file_url, __('Photo saved'))
}
</script>

<template>
  <SettingsPanelHeader :title="__('Profile')" />

  <SettingsBody v-scroll-fade>
    <EmptyState
      v-if="request.error && !profile"
      compact
      icon="lucide-triangle-alert"
      :title="__('This could not be loaded')"
    >
      <Button :label="__('Try again')" @click="request.reload()" />
    </EmptyState>

    <div v-else-if="!profile" class="flex items-center gap-3 pb-6 pt-1.5">
      <Skeleton class="size-14 rounded-full" />
      <div class="space-y-2">
        <Skeleton class="h-5 w-36 rounded-4" />
        <Skeleton class="h-4 w-44 rounded-4" />
      </div>
    </div>

    <div v-else class="divide-y divide-outline-gray-1">
      <div class="flex flex-wrap items-center gap-x-3 gap-y-4 pb-6 pt-1.5">
        <Avatar class="!size-14 [&>div]:text-2xl" :image="profile.user_image" :label="name" />

        <EditName v-if="isEditingName" :profile="profile" @cancel="isEditingName = false" @saved="onNameSaved" />

        <template v-else>
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-1">
              <p class="truncate text-xl-semibold text-ink-gray-9">{{ name }}</p>
              <Button
                variant="ghost"
                icon="lucide-pencil"
                :aria-label="__('Edit name')"
                @click="isEditingName = true"
              />
            </div>
            <p class="truncate text-base text-ink-gray-6">{{ profile.email }}</p>
          </div>

          <div class="flex items-center gap-2 max-sm:w-full">
            <input ref="fileInput" type="file" accept="image/*" class="hidden" @change="uploadPhoto" />
            <Button
              :label="profile.user_image ? __('Change photo') : __('Upload photo')"
              :loading="isSavingPhoto"
              @click="fileInput.click()"
            />
            <Button
              v-if="profile.user_image && !isSavingPhoto"
              variant="ghost"
              :label="__('Remove')"
              :aria-label="__('Remove photo')"
              @click="savePhoto('', __('Photo removed'))"
            />
          </div>
        </template>
      </div>

      <SettingsRow v-if="profile.password_action" :title="__('Password')">
        <Button
          :label="profile.password_action === 'set' ? __('Set password') : __('Change password')"
          @click="emit('changePassword')"
        />
      </SettingsRow>
    </div>
  </SettingsBody>
</template>
