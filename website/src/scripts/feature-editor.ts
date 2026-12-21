import '../styles/feature-editor.css';

const bar = document.createElement('aside');
bar.id = 'copy-editor';
bar.setAttribute('aria-label', 'Edit page copy');
bar.innerHTML = `
	<output aria-live="polite"></output>
	<button type="button" class="reset">Reset</button>
	<button type="button" class="preview">Preview</button>
	<button type="button" class="copy">Copy changes</button>
`;
document.body.append(bar);
const status = bar.querySelector('output')!;
const reset = bar.querySelector<HTMLButtonElement>('.reset')!;
const preview = bar.querySelector<HTMLButtonElement>('.preview')!;
const copy = bar.querySelector<HTMLButtonElement>('.copy')!;

type Draft = Record<string, { before: string; after: string }>;
const route = location.pathname.replace(/\/?$/, '/');
const key = 'commera:copy:' + route;
let draft: Draft = {};
try {
	draft = JSON.parse(localStorage.getItem(key) || '{}') ?? {};
} catch {
	// Editing and export also work with browser storage disabled.
}

const fields = new Map<HTMLElement, { label: string; original: string }>();
function normalize(text: string | null) {
	return (text ?? '').replace(/\s+/g, ' ').trim();
}
function field(label: string, element: HTMLElement) {
	const original = normalize(element.textContent);
	const change = draft[label];
	if (change?.before === original && typeof change.after === 'string' && change.after.trim()) {
		element.textContent = change.after;
	}
	fields.set(element, { label, original });
	element.dataset.copy = label;
	let previous = '';
	element.addEventListener('focus', () => { previous = element.textContent!; });
	element.addEventListener('input', () => {
		if (element.textContent?.trim()) save();
	});
	// Prevent native <button> and <summary> wrappers from swallowing clicks or Space/Enter.
	if (element.closest('button, summary')) {
		element.addEventListener('click', (event) => {
			if (!element.isContentEditable) return;
			event.preventDefault();
			event.stopPropagation();
		});
		element.addEventListener('keyup', (event) => {
			if (element.isContentEditable && event.key === ' ') event.preventDefault();
		});
	}
	element.addEventListener('keydown', (event) => {
		if (event.isComposing) return;
		if (event.key === ' ' && element.closest('button, summary')) event.stopPropagation();
		if (!['Enter', 'Escape'].includes(event.key)) return;
		event.preventDefault();
		event.stopPropagation();
		if (event.key === 'Escape') element.textContent = previous;
		element.blur();
	});
	element.addEventListener('blur', () => {
		element.textContent = normalize(element.textContent) || previous || original;
		if (element === second) underline();
		save();
	});
}

// Keep the brush stroke separate from the editable copy and follow the new last word.
const heading = document.querySelector('.hero h1')!;
const accent = heading.querySelector('span')!;
const brush = accent.querySelector('svg')!;
const first = document.createElement('div');
const second = document.createElement('div');
first.textContent = heading.firstChild!.textContent;
second.textContent = heading.querySelector('br')!.nextSibling!.textContent! + accent.textContent;
heading.replaceChildren(first, second);
function underline() {
	const text = second.textContent!;
	const split = text.lastIndexOf(' ') + 1;
	accent.replaceChildren(text.slice(split), brush);
	second.replaceChildren(text.slice(0, split), accent);
}
field('Headline 1', first);
field('Headline 2', second);
underline();
field('Intro', document.querySelector<HTMLElement>('.hero p')!);

for (const element of document.querySelectorAll<HTMLElement>('[data-copy-field]')) {
	field(element.dataset.copyField!, element);
}
field('Closing call to action heading', document.querySelector<HTMLElement>('.pricing h2')!);
field('Closing call to action text', document.querySelector<HTMLElement>('.pricing p')!);

// Keep icons and disclosure controls outside the editable region.
function caption(label: string, parent: HTMLElement) {
	const text = document.createElement('span');
	text.textContent = normalize(parent.firstChild!.textContent);
	parent.firstChild!.replaceWith(text);
	field(label, text);
	text.addEventListener('click', (event) => {
		if (text.isContentEditable) event.preventDefault();
	});
}

// Forward taps on single-label demo buttons to their editable caption while editing.
for (const button of document.querySelectorAll<HTMLButtonElement>('button.collection-next, button.try-order')) {
	button.addEventListener(
		'click',
		(event) => {
			if (!document.body.classList.contains('editing-copy')) return;
			event.preventDefault();
			event.stopImmediatePropagation();
			button.querySelector<HTMLElement>('[data-copy]')?.focus();
		},
		true,
	);
}

field('FAQ heading', document.querySelector<HTMLElement>('.faq h2')!);
document.querySelectorAll('.faq details').forEach((item, index) => {
	caption('Question ' + (index + 1), item.querySelector('summary')!);
	field('Answer ' + (index + 1), item.querySelector('p')!);
});
const faqLink = document.querySelector<HTMLElement>('.faq a');
if (faqLink) caption('FAQ link', faqLink);
for (const [area, label] of [['.hero', 'Hero'], ['.pricing', 'Closing']]) {
	for (const kind of ['primary', 'secondary']) {
		caption(label + ' ' + kind + ' button', document.querySelector<HTMLElement>(area + ' .cta .' + kind)!);
	}
}

function save() {
	draft = {};
	for (const [element, { label, original }] of fields) {
		const after = element.textContent!.replace(/\s+/g, ' ').trim();
		if (after !== original) draft[label] = { before: original, after };
		element.toggleAttribute('data-edited', after !== original);
	}
	const count = Object.keys(draft).length;
	copy.disabled = reset.disabled = !count;
	status.textContent = count ? `${count} ${count === 1 ? 'edit' : 'edits'} saved here` : 'Tap text to edit';
	try {
		if (count) localStorage.setItem(key, JSON.stringify(draft));
		else localStorage.removeItem(key);
	} catch {
		if (count) status.textContent = 'Unsaved · copy now';
	}
}

const detailsState = new Map<HTMLDetailsElement, { name: string | null; open: boolean }>();

function edit(enabled: boolean) {
	document.body.classList.toggle('editing-copy', enabled);
	preview.textContent = enabled ? 'Preview' : 'Edit copy';
	for (const [element, { label }] of fields) {
		if (enabled) {
			element.contentEditable = 'plaintext-only';
			element.setAttribute('aria-label', label);
		} else {
			element.removeAttribute('contenteditable');
			element.removeAttribute('aria-label');
		}
	}
	// Expand all <details> (FAQs and connect guide) while editing so every answer is directly editable.
	for (const details of document.querySelectorAll<HTMLDetailsElement>('.faq details, details#connect')) {
		if (enabled) {
			if (!detailsState.has(details)) {
				detailsState.set(details, { name: details.getAttribute('name'), open: details.open });
			}
			details.removeAttribute('name');
			details.open = true;
		} else {
			const saved = detailsState.get(details);
			if (saved) {
				if (saved.name) details.setAttribute('name', saved.name);
				details.open = saved.open;
			}
		}
	}
	for (const link of document.querySelectorAll<HTMLAnchorElement>('main .cta a, .faq a')) {
		if (enabled) {
			link.dataset.destination = link.getAttribute('href')!;
			link.removeAttribute('href');
		} else {
			link.setAttribute('href', link.dataset.destination!);
			delete link.dataset.destination;
		}
	}
}

preview.onclick = () => edit(!document.body.classList.contains('editing-copy'));
reset.onclick = () => {
	if (!confirm('Discard all your edits and restore the original page copy?')) return;
	for (const [element, { original }] of fields) element.textContent = original;
	underline();
	save();
};
copy.onclick = async () => {
	const message = `Apply these copy changes to ${route}\n` + JSON.stringify(draft, null, 2);
	try {
		await navigator.clipboard.writeText(message);
		copy.textContent = 'Copied! Paste in chat';
	} catch {
		const link = document.createElement('a');
		link.href = URL.createObjectURL(new Blob([message], { type: 'text/plain' }));
		link.download = route.split('/').at(-2) + '-edits.txt';
		link.click();
		setTimeout(() => URL.revokeObjectURL(link.href), 5000);
		copy.textContent = 'Attach file in chat';
	}
	setTimeout(() => { copy.textContent = 'Copy changes'; }, 3000);
};

edit(true);
save();
