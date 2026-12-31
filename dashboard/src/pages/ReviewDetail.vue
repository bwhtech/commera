<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Avatar, Badge, Breadcrumbs, Button, Rating, Skeleton, Textarea, dayjs, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import PageBody from '../components/PageBody.vue'
import EmptyState from '../components/EmptyState.vue'
import { useAdminAction, useAdminRead, trySubmit } from '../data/api'
import { erpnextLink } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import { initialOf } from '../data/format'
import { productRoute } from '../ia/routes'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'

const route = useRoute()

const reviewRequest = useAdminRead('reviews.get_review', {
  params: () => ({ name: route.params.id }),
  refetch: true,
})

const review = computed(() => reviewRequest.data)

// A deleted review, a typo'd id, and a refusal all end with no review, so the wording comes
// from whether the request also kept an error, as in CustomerDetail.
const loadFailure = computed(() =>
  reviewRequest.error
    ? {
        icon: 'lucide-triangle-alert',
        title: __('Could not load this review'),
        description: errorMessage(reviewRequest.error),
      }
    : {
        icon: 'lucide-search-x',
        title: __('Review not found'),
        description: __('No review matches {0}. It may have been deleted.', [route.params.id]),
      },
)

const publishAction = useAdminAction('reviews.set_published', { quiet: true })

// `reviewRequest.data` is a computed with no setter, so a write reloads the request
// instead of assigning the action's response onto it.
async function togglePublished() {
  const nextValue = !review.value.is_published
  try {
    await publishAction.submit({ name: review.value.name, published: nextValue })
  } catch (error) {
    toast.error(errorMessage(error))
    return
  }
  toast.success(nextValue ? __('Review published on storefront') : __('Review hidden from storefront'))
  reviewRequest.reload()
}

const isMobile = useIsMobile()
const breadcrumbs = computed(() => [
  ...(isMobile.value ? [] : [{ label: __('Reviews'), route: '/reviews' }]),
  { label: review.value.review_title || review.value.name },
])

const replyDraft = ref('')

// A refetch of the same review keeps what the merchant is typing; another review
// replaces it, so a draft for one review never shows on the next.
watch(
  () => [review.value?.name, review.value?.seller_reply],
  ([name, sellerReply], [previousName] = []) => {
    if (name !== previousName || !replyDraft.value) replyDraft.value = sellerReply ?? ''
  },
  { immediate: true },
)

const replyAction = useAdminAction('reviews.save_reply')

async function saveReply() {
  const wasUpdate = Boolean(review.value.seller_reply)
  const posted = await trySubmit(replyAction, { name: review.value.name, reply: replyDraft.value })
  if (!posted) return
  const isPublished = Boolean(replyAction.data?.is_published ?? review.value.is_published)
  toast.success(
    isPublished
      ? wasUpdate
        ? __('Reply updated on storefront')
        : __('Reply posted on storefront')
      : __('Reply saved. Publish the review for buyers to see it.'),
  )
  reviewRequest.reload()
}
</script>

<template>
  <template v-if="review">
    <AppPageHeader :title="review.review_title || __('Review', null, 'Product review')" back-to="/reviews">
      <template #title>
        <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
        <StatusBadge class="ms-1 shrink-0" :status="review.is_published ? 'published' : 'unpublished'" />
      </template>
      <template #actions>
        <Button
          :label="review.is_published ? __('Unpublish review') : __('Publish review')"
          :variant="review.is_published ? 'subtle' : 'solid'"
          theme="gray"
          :loading="publishAction.loading"
          @click="togglePublished"
        />
      </template>
    </AppPageHeader>

    <PageBody width="narrow">
      <section class="rounded-5 border border-outline-gray-1 p-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2.5">
            <Avatar :label="review.shopper.name" size="md">
              <span class="flex size-full items-center justify-center">{{ initialOf(review.shopper.name) }}</span>
            </Avatar>
            <div>
              <p class="text-base text-ink-gray-8">{{ review.shopper.name }}</p>
              <p class="text-sm text-ink-gray-5">{{ review.shopper.email }}</p>
            </div>
          </div>
          <Badge v-if="review.verified_purchase" :label="__('Verified purchase')" theme="green" variant="subtle" />
        </div>

        <div class="mt-4 flex items-center gap-2">
          <Rating :model-value="review.rating" disabled size="sm" />
          <span class="text-sm text-ink-gray-5">{{ dayjs(review.creation).fromNow() }}</span>
        </div>

        <p v-if="review.review_title" class="mt-3 text-base-medium text-ink-gray-8">{{ review.review_title }}</p>
        <!-- Shopper-authored text, rendered as text — never as HTML. -->
        <p class="mt-1 whitespace-pre-wrap text-base text-ink-gray-7">{{ review.comment }}</p>

        <div class="mt-4 flex flex-wrap items-center gap-3 border-t border-outline-gray-1 pt-3 text-sm">
          <router-link
            v-if="review.product"
            :to="productRoute(review.product.item_style, review.variant)"
            class="inline-flex items-center gap-1 text-sm-medium text-ink-gray-8 hover:underline"
          >
            {{ review.product.name }}
            <span class="lucide-chevron-right size-3.5 text-ink-gray-5 rtl:-scale-x-100" aria-hidden="true" />
          </router-link>
          <a
            v-if="review.sales_order"
            :href="erpnextLink('Sales Order', review.sales_order)"
            target="_blank"
            rel="noopener"
            class="inline-flex items-center gap-1 text-sm-medium text-ink-gray-8 hover:underline"
          >
            {{ review.sales_order }}
            <span class="lucide-external-link size-3.5 text-ink-gray-5" aria-hidden="true" />
          </a>
        </div>
      </section>

      <section class="mt-6">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Seller reply') }}</h2>
        <p class="mt-1 text-sm text-ink-gray-6">
          {{
            review.is_published
              ? __('Shown publicly under your store name. The shopper is not emailed.')
              : __('This review is unpublished. Your reply stays hidden until you publish the review. The shopper is not emailed.')
          }}
        </p>
        <p v-if="review.replied_on" class="mt-1 text-sm text-ink-gray-5">
          {{ __('Last replied {0} by {1}', [dayjs(review.replied_on).fromNow(), review.replied_by]) }}
        </p>
        <Textarea
          v-model="replyDraft"
          class="mt-2"
          :placeholder="
            review.is_published
              ? __('Write a reply the shopper and other buyers will see under this review…')
              : __('Write a reply to show under this review once published…')
          "
          :rows="4"
        />
        <Button
          class="mt-2"
          :label="
            review.seller_reply
              ? __('Update reply')
              : review.is_published
                ? __('Post reply')
                : __('Save reply')
          "
          :loading="replyAction.loading"
          :disabled="!replyDraft.trim()"
          @click="saveReply"
        />
      </section>
    </PageBody>
  </template>

  <template v-else-if="reviewRequest.loading">
    <AppPageHeader :title="route.params.id" back-to="/reviews" :breadcrumbs="[{ label: __('Reviews'), route: '/reviews' }, { label: route.params.id }]" />
    <PageBody width="narrow">
      <div class="rounded-5 border border-outline-gray-1 p-4">
        <div class="flex items-center gap-2.5">
          <Skeleton class="size-9 rounded-full" />
          <div class="space-y-2">
            <Skeleton class="h-4 w-32 rounded-4" />
            <Skeleton class="h-3.5 w-44 rounded-4" />
          </div>
        </div>
        <Skeleton class="mt-4 h-4 w-24 rounded-4" />
        <Skeleton class="mt-3 h-4 w-full rounded-4" />
        <Skeleton class="mt-2 h-4 w-2/3 rounded-4" />
      </div>
    </PageBody>
  </template>

  <!-- The request has settled with nothing to show. Without this branch a bad id
       or a refusal falls through every branch above and paints an empty screen. -->
  <template v-else>
    <AppPageHeader :title="route.params.id" back-to="/reviews" :breadcrumbs="[{ label: __('Reviews'), route: '/reviews' }, { label: route.params.id }]" />
    <PageBody width="narrow">
      <EmptyState :icon="loadFailure.icon" :title="loadFailure.title" :description="loadFailure.description">
        <Button :label="__('Back to reviews')" variant="subtle" theme="gray" route="/reviews" />
      </EmptyState>
    </PageBody>
  </template>
</template>
