import { PUBLIC_IMAGE } from './publicUploads.js'

export async function uploadTranslationImage(upload, file, key, field, apply) {
  const originalField = { ...field }
  const uploaded = await upload(file, PUBLIC_IMAGE)
  apply(key, originalField, uploaded.file_url)
}
