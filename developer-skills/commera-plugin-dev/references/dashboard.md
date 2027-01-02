# Dashboard pages, cards, and actions

Read `apps/commera/packages/plugin-kit/README.md` first. It has every folder, `plugin` field, and build check. This file has the working pattern and the traps.

Commera draws the frame: page header, card title, dialog, and settings heading. Your file fills only the content.

## The two script blocks

```vue
<script>
export const plugin = { label: 'Print jobs', icon: 'printer', requires: 'Print Job' }
</script>

<script setup>
import { computed } from 'vue'
import { Button } from 'frappe-ui'
import { __, EmptyState, ListSkeleton, useMethodAction, useMethodRead, usePage, usePlugin } from '@commera/admin'

const { navigate, toast } = usePlugin()
const jobsRequest = useMethodRead('my_app.api.get_jobs')
const jobs = computed(() => jobsRequest.data ?? [])
const retryJob = useMethodAction('my_app.api.retry_job')

usePage().setActions([{ label: __('Refresh'), icon: 'refresh-cw', onClick: () => jobsRequest.reload() }])

async function retry(job) {
	try {
		await retryJob.submit({ name: job.name })
	} catch {
		return
	}
	toast.success(__('Job sent again'))
	jobsRequest.reload()
}
</script>

<template>
	<ListSkeleton v-if="jobsRequest.loading && !jobsRequest.data" />
	<EmptyState v-else-if="!jobs.length" :title="__('No print jobs yet')" />
	<ul v-else class="divide-y divide-outline-gray-1">
		<li v-for="job in jobs" :key="job.name" class="flex items-center justify-between gap-3 py-3">
			<button class="text-base text-ink-gray-8" @click="navigate(`/orders/${job.sales_order}`)">
				{{ job.sales_order }}
			</button>
			<Button :label="__('Send again')" :loading="retryJob.loading" @click="retry(job)" />
		</li>
	</ul>
</template>
```

- The first block is one literal object: no imports, variables, `__()`, or spreads.
- `icon` must be a name in `apps/commera/commera/sdk/plugin_icons.json`.
- `label` is plain text. Write every other string as a literal inside `__()`, or it is not translated.

## Data

- `useMethodRead` sends a GET when the component mounts. A read never throws: check `.error`. When its `params` are refs, pass `params: () => ({ ... })`. It loads again on a change only with `refetch: true`.
- `useMethodAction` sends a POST on `submit(params)`. **`submit` rejects on an error**, after it shows a toast. Put it in `try`, and do nothing in `catch`.
- `quiet: true` stops the toast. Use it in a card that hides itself on an error.
- `record` from `usePlugin()` is a ref: `record.value.name` in the script, `record.name` in the template.
- `money(amount)` shows no decimals. For an exact amount, format it on the server with `format.money(amount, currency)` from `commera.sdk`.
- frappe-ui's `createResource`, `useCall`, `useList`, `useDoc`, and `call` fail the build.

## Cards

Prefer a `condition` to a card that hides itself. It runs on the server before the card loads, on each view of a record, so keep it to one cheap query.

```python
def has_print_jobs(doctype: str, name: str) -> bool:
	return bool(frappe.db.exists("Print Job", {"sales_order": name}))
```

A page, command, or settings `condition` takes no arguments.

## Actions

An action has a template or a `method`, never both.

With a `method`, Commera calls `method(name=<record name>)`, so the parameter must be called `name`. A returned string shows as the success toast.

With a template, Commera draws the dialog. Set its button, and let an error reach it:

```vue
<script>
export const plugin = { label: 'Add a note', icon: 'message-square' }
</script>

<script setup>
import { ref } from 'vue'
import { FormControl } from 'frappe-ui'
import { __, useAction, useMethodAction, usePlugin } from '@commera/admin'

const { record } = usePlugin()
const action = useAction()
const note = ref('')
const addNote = useMethodAction('my_app.api.add_note')

action.setPrimary({ label: __('Add note'), disabled: () => !note.value.trim() })
action.onSubmit(async () => {
	await addNote.submit({ name: record.value.name, note: note.value })
	return { reload: true }
})
</script>

<template>
	<FormControl v-model="note" type="textarea" :label="__('Note')" />
</template>
```

Here, do not catch the error: the dialog shows it under the form and stays open.

## Settings

For a plain list of fields, make a Single DocType and declare it. Commera draws each field as a row that saves itself:

```vue
<script>
export const plugin = { label: 'Printer', icon: 'settings', doctype: 'Print Settings For Orders' }
</script>
```

Each row saves alone, so `validate` must accept other fields that are still empty. Check the values where you use them.

## Record pages

`pages/jobs/[...id].vue` shows one record, at `navigate('jobs/' + name)`. It gets the `id` prop. The name `[id].vue` is reserved. Pass getters to `usePage`, so that the header follows `id`:

```js
const props = defineProps({ id: String })
const page = usePage()
page.setTitle(() => props.id)
page.setBreadcrumbs(() => [{ label: __('Print jobs'), to: 'jobs' }, { label: props.id }])
```

## Style

- Use frappe-ui components and its color classes: `bg-surface-*`, `text-ink-*`, `border-outline-*`. A hex color breaks dark mode.
- `<style>` blocks and CSS imports fail the build.
- Corners are `rounded-0` to `rounded-9` and `rounded-full`. Cards use `rounded-6`, and inputs use `rounded-4`. Plain `rounded`, `rounded-md`, and `rounded-lg` show square corners.
- Write each class in full. Tailwind does not find `'h-' + size`. The build also does not check classes inside `:class`, so look at those on screen.
- Use `ms-*`, `me-*`, `ps-*`, and `pe-*`, not `ml-*` or `pr-*`. The dashboard also runs right to left.
- On a phone, make each control at least 44px high.
- Do not open a dialog from inside an action. Change what the open dialog shows.
