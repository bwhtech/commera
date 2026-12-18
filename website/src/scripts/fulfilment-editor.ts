import '../styles/fulfilment-editor.css';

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
const key = 'commera:copy:/features/order-fulfilment/';
let draft: Draft = {};
try {
	draft = JSON.parse(localStorage.getItem(key) || '{}') ?? {};
} catch {
	// Editing and export also work with browser storage disabled.
}

const fields = new Map<HTMLElement, { label: string; original: string }>();
function field(label: string, element: HTMLElement) {
	const original = element.textContent!.trim();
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
	element.addEventListener('keydown', (event) => {
		if (event.isComposing || !['Enter', 'Escape'].includes(event.key)) return;
		event.preventDefault();
		if (event.key === 'Escape') element.textContent = previous;
		element.blur();
	});
	element.addEventListener('blur', () => {
		element.textContent = element.textContent!.replace(/\s+/g, ' ').trim() || previous || original;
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

function section(name: string, parent: Element) {
	field(name + ' heading', parent.querySelector('h2')!);
	field(name + ' text', parent.querySelector('p')!);
}
field('Order reference', document.querySelector<HTMLElement>('.order-reference')!);
field('Workflow heading', document.querySelector<HTMLElement>('#packing h2')!);
for (const stage of document.querySelectorAll<HTMLElement>('[data-stage]')) {
	const name = stage.dataset.stage!;
	field(name + ' label', stage.querySelector<HTMLElement>('.stage-name')!);
	field(name + ' heading', stage.querySelector('h3')!);
	field(name + ' text', stage.querySelector('p')!);
}
section('Closing call to action', document.querySelector('.pricing')!);

// Keep icons and disclosure controls outside the editable region.
function caption(label: string, parent: HTMLElement) {
	const text = document.createElement('span');
	text.textContent = parent.firstChild!.textContent!.trim();
	parent.firstChild!.replaceWith(text);
	field(label, text);
	text.addEventListener('click', (event) => {
		if (text.isContentEditable) event.preventDefault();
	});
}

field('FAQ heading', document.querySelector<HTMLElement>('.faq h2')!);
document.querySelectorAll('.faq details').forEach((item, index) => {
	caption('Question ' + (index + 1), item.querySelector('summary')!);
	field('Answer ' + (index + 1), item.querySelector('p')!);
});
caption('FAQ link', document.querySelector<HTMLElement>('.faq a')!);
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
	const message = 'Apply these copy changes to /features/order-fulfilment/\n' + JSON.stringify(draft, null, 2);
	try {
		await navigator.clipboard.writeText(message);
		copy.textContent = 'Copied! Paste in chat';
	} catch {
		const link = document.createElement('a');
		link.href = URL.createObjectURL(new Blob([message], { type: 'text/plain' }));
		link.download = 'order-fulfilment-edits.txt';
		link.click();
		setTimeout(() => URL.revokeObjectURL(link.href), 5000);
		copy.textContent = 'Attach file in chat';
	}
	setTimeout(() => { copy.textContent = 'Copy changes'; }, 3000);
};

edit(true);
save();
