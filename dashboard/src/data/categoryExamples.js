import { reactive, watch } from 'vue'
import { storeCategory } from './boot.js'
import { __ } from './translation.js'

const EXAMPLES = {
  Fashion: {
    productTitle: __('Cotton oversized tee'),
    optionName: __('Material', null, 'Product option'),
    collections: [__('Shirts'), __('Jackets')],
    photoProduct: 'Oversized Tee',
    photoColor: 'Black',
    photoFile: 'oversized-tee-black',
  },
  Beauty: {
    productTitle: __('Rose face serum'),
    optionName: __('Scent', null, 'Product option'),
    collections: [__('Skincare'), __('Lipsticks')],
    photoProduct: 'Matte Lipstick',
    photoColor: 'Red',
    photoFile: 'matte-lipstick-red',
  },
  Home: {
    productTitle: __('Ceramic table lamp'),
    optionName: __('Finish', null, 'Product option'),
    collections: [__('Lamps'), __('Candles')],
    photoProduct: 'Linen Cushion',
    photoColor: 'Beige',
    photoFile: 'linen-cushion-beige',
  },
  Food: {
    productTitle: __('Dark roast coffee beans'),
    optionName: __('Weight', null, 'Product option'),
    collections: [__('Coffee'), __('Snacks')],
    photoProduct: 'Gift Tin',
    photoColor: 'Red',
    photoFile: 'gift-tin-red',
  },
  Electronics: {
    productTitle: __('Wireless earbuds'),
    optionName: __('Storage', null, 'Product option'),
    collections: [__('Headphones'), __('Chargers')],
    photoProduct: 'Phone Case',
    photoColor: 'Blue',
    photoFile: 'phone-case-blue',
  },
  Other: {
    productTitle: __('Handmade gift box'),
    optionName: __('Material', null, 'Product option'),
    collections: [__('New arrivals'), __('Gifts')],
    photoProduct: 'Gift Box',
    photoColor: 'Blue',
    photoFile: 'gift-box-blue',
  },
}

export function categoryExamples(category) {
  return EXAMPLES[category] ?? EXAMPLES.Other
}

export const storeExamples = reactive({ ...categoryExamples(storeCategory.value) })

watch(storeCategory, (category) => Object.assign(storeExamples, categoryExamples(category)))
