// Line icons (24px, stroke) for the add-product preview. Headphones come before phone, because
// "headphone" contains "phone". Lucide has no trousers, so pants are drawn to match its strokes.
const ICONS = [
  {
    name: 'headphones',
    words: ['headphone', 'earphone', 'earbud', 'buds'],
    paths: ['M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3'],
  },
  {
    name: 'phone',
    words: ['phone'],
    paths: ['M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z', 'M12 18h.01'],
  },
  {
    name: 'shirt',
    words: ['shirt'],
    paths: [
      'M20.38 3.46 16 2a4 4 0 0 1-8 0L3.62 3.46a2 2 0 0 0-1.34 2.23l.58 3.47a1 1 0 0 0 .99.84H6v10c0 1.1.9 2 2 2h8a2 2 0 0 0 2-2V10h2.15a1 1 0 0 0 .99-.84l.58-3.47a2 2 0 0 0-1.34-2.23z',
    ],
  },
  {
    name: 'pants',
    words: ['pant', 'jeans', 'trouser'],
    paths: ['M6 2h12l2 19a1 1 0 0 1-1 1h-4.2L12 10.5 9.2 22H5a1 1 0 0 1-1-1z', 'M5.6 6h12.8', 'M12 2v4'],
  },
  {
    name: 'shoe',
    words: ['shoe', 'sneaker', 'boot'],
    paths: [
      'm15 10.42 4.8-5.07',
      'M19 18h3',
      'M9.5 22 21.414 9.415A2 2 0 0 0 21.2 6.4l-5.61-4.208A1 1 0 0 0 14 3v2a2 2 0 0 1-1.394 1.906L8.677 8.053A1 1 0 0 0 8 9c-.155 6.393-2.082 9-4 9a2 2 0 0 0 0 4h14',
    ],
  },
  {
    name: 'watch',
    words: ['watch'],
    paths: [
      'M12 10v2.2l1.6 1',
      'm16.13 7.66-.81-4.05a2 2 0 0 0-2-1.61h-2.68a2 2 0 0 0-2 1.61l-.78 4.05',
      'm7.88 16.36.8 4a2 2 0 0 0 2 1.61h2.72a2 2 0 0 0 2-1.61l.81-4.05',
      'M18 12a6 6 0 1 1-12 0 6 6 0 0 1 12 0z',
    ],
  },
  {
    name: 'laptop',
    words: ['laptop'],
    paths: [
      'M18 5a2 2 0 0 1 2 2v8.526a2 2 0 0 0 .212.897l1.068 2.127a1 1 0 0 1-.9 1.45H3.62a1 1 0 0 1-.9-1.45l1.068-2.127A2 2 0 0 0 4 15.526V7a2 2 0 0 1 2-2z',
      'M20.054 15.987H3.946',
    ],
  },
  {
    name: 'bag',
    words: ['bag', 'purse', 'tote'],
    paths: [
      'M2.048 18.566A2 2 0 0 0 4 21h16a2 2 0 0 0 1.952-2.434l-2-9A2 2 0 0 0 18 8H6a2 2 0 0 0-1.952 1.566z',
      'M8 11V6a4 4 0 0 1 8 0v5',
    ],
  },
  {
    name: 'perfume',
    words: ['perfume', 'fragrance'],
    paths: [
      'M5 22h6.072',
      'M15 5c8-1 8.328 7.676 5 9.536',
      'M15.802 10.308C14.776 9.465 14 8.496 14 7',
      'M8.127 22A8 8 0 0 1 4 15a3 3 0 0 1 .879-2.121C6.879 10.879 10 10 10 7',
      'M22 18a4 4 0 1 1-8 0 4 4 0 0 1 8 0z',
      'M10 2h4a1 1 0 0 1 1 1v3a1 1 0 0 1-1 1h-4a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1z',
    ],
  },
]

export const PHOTO_ICON = {
  name: 'photo',
  paths: [
    'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z',
    'M11 9a2 2 0 1 1-4 0 2 2 0 0 1 4 0z',
    'm21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21',
  ],
}

const matchIcon = (text) => {
  const lower = (text ?? '').toLowerCase()
  return ICONS.find((icon) => icon.words.some((word) => lower.includes(word)))
}

// The title wins; a title that names nothing known falls back to its collection.
export function productIcon(title, collection) {
  return matchIcon(title) ?? matchIcon(collection) ?? PHOTO_ICON
}
