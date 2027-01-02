// Options for frappe-ui's upload(). The server checks each file before it puts it on a public address.
const publicUpload = (method) => ({ private: false, method: `commera.api.admin.files.${method}` })

export const PUBLIC_IMAGE = publicUpload('upload_image')
export const PUBLIC_MEDIA = publicUpload('upload_media')
export const PUBLIC_FILE = publicUpload('upload_public_file')
