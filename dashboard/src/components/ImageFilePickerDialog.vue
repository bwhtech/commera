<script setup>
/** Picks photos for one option from the images already on the site, and adds them. */
import { ref, watch } from 'vue'
import FormDialog from './FormDialog.vue'
import ImageFilePicker from './ImageFilePicker.vue'
import { addPhotosLabel, useAddVariantPhotos } from '../data/variantPhotos'
import { __ } from '../data/translation'

const props = defineProps({
  variant: { type: Object, required: true },
  title: { type: String, required: true },
  returnFocus: { type: Function, default: null },
})
const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['saved'])

const picked = ref([])
watch(open, () => (picked.value = []))

const { addAction, addPhotos } = useAddVariantPhotos(() => props.variant)

async function add() {
  if (addAction.loading || !picked.value.length) return
  if (!(await addPhotos(picked.value))) return
  open.value = false
  emit('saved')
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    size="2xl"
    :title="title"
    :primary-label="addPhotosLabel(picked.length)"
    :primary-disabled="!picked.length"
    :reason="picked.length ? '' : __('Choose at least one photo.')"
    :loading="addAction.loading"
    :return-focus="returnFocus"
    @submit="add"
  >
    <ImageFilePicker v-model:picked="picked" :added="variant.images" />
  </FormDialog>
</template>
