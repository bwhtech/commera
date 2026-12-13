const scheduleIdle =
	window.requestIdleCallback ??
	((fn) => setTimeout(() => fn({ didTimeout: false, timeRemaining: () => 50 }), 200));

function canPrefetch() {
	return !navigator.connection?.saveData;
}

function afterPageLoad(fn) {
	if (document.readyState === 'complete') fn();
	else window.addEventListener('load', fn, { once: true });
}

// Native lazy loading can fetch several screens ahead on a fast connection.
function loadPreview(image, priority = 'auto') {
	if (!image.dataset.srcset) return;
	image.fetchPriority = priority;
	// Eager loading lets hidden tab panels fetch in the background once triggered.
	image.loading = 'eager';
	const source = image.parentElement.querySelector('source[data-srcset]');
	if (source) {
		source.srcset = source.dataset.srcset;
		source.removeAttribute('data-srcset');
	}
	image.srcset = image.dataset.srcset;
	image.removeAttribute('data-srcset');
	trackImage(image);
}

function settleImage(image) {
	const frame = image.closest('[data-frame]');
	const failed = !image.naturalWidth;
	frame.dataset.state = failed ? 'failed' : 'ready';
	const notice = frame.parentElement.querySelector('.load-failed');
	if (notice) notice.hidden = !failed;
}

// Cached images can finish before this runs, so check `complete` first.
function trackImage(image) {
	if (image.complete && image.currentSrc) settleImage(image);
	else image.closest('[data-frame]').dataset.state = 'loading';
}

function retryImage(image) {
	const source = image.currentSrc || image.src;
	if (!source) return;
	const url = new URL(source, location.href);
	url.searchParams.set('retry', Date.now());
	image.closest('[data-frame]').dataset.state = 'loading';
	// A matching phone source wins over the image's own src.
	const phone = image.parentElement.querySelector('source');
	if (phone && matchMedia(phone.media).matches) {
		phone.srcset = url;
		return;
	}
	image.removeAttribute('srcset');
	image.src = url;
}

const framed = document.querySelectorAll('[data-frame] img');
for (const image of framed) {
	image.addEventListener('load', () => settleImage(image));
	image.addEventListener('error', () => settleImage(image));
	if (!image.dataset.srcset && !image.dataset.src) trackImage(image);
}
window.addEventListener('online', () => {
	for (const image of framed) {
		if (image.closest('[data-state=failed]')) retryImage(image);
	}
});

const previews = document.querySelectorAll('img[data-srcset]');
let previewObserver = null;
if ('IntersectionObserver' in window) {
	previewObserver = new IntersectionObserver(
		(entries) => {
			for (const { target, isIntersecting } of entries) {
				if (!isIntersecting) continue;
				previewObserver.unobserve(target);
				loadPreview(target);
			}
		},
		{ rootMargin: '400px 0px' },
	);
	for (const image of previews) previewObserver.observe(image);
} else {
	for (const image of previews) loadPreview(image);
}

const dashboard = document.getElementById('dashboard');
const featureList = document.querySelector('.feature-list');
const features = [...document.querySelectorAll('.feature-list button')];
let tabPill = null;
if (featureList && features.length) {
	tabPill = document.createElement('span');
	tabPill.className = 'tab-pill';
	tabPill.setAttribute('aria-hidden', 'true');
	featureList.prepend(tabPill);
	featureList.classList.add('has-pill');
}

function positionTabPill(button, instant = false) {
	if (!tabPill || !button) return;
	if (instant) tabPill.style.transition = 'none';
	tabPill.style.width = `${button.offsetWidth}px`;
	tabPill.style.height = `${button.offsetHeight}px`;
	tabPill.style.transform = `translate3d(${button.offsetLeft}px, ${button.offsetTop}px, 0)`;
	if (instant) {
		tabPill.getBoundingClientRect();
		tabPill.style.removeProperty('transition');
	}
}

function selectFeature(selected, animate = false) {
	if (animate && dashboard) dashboard.dataset.switched = 'true';
	for (const button of features) {
		const active = button === selected;
		button.setAttribute('aria-pressed', active);
		const panel = document.getElementById(button.getAttribute('aria-controls'));
		panel.hidden = !active;
		if (active) {
			const pending = panel.querySelector('img[data-srcset]');
			if (pending) {
				previewObserver?.unobserve(pending);
				loadPreview(pending, 'high');
			}
		}
	}
	positionTabPill(selected, !animate);
}

// Warm hidden dashboard tab screenshots one by one after load so switching tabs is instant.
function preloadHiddenTabs() {
	if (!dashboard || !canPrefetch()) return;
	const queue = [...dashboard.querySelectorAll('.feature[hidden] img[data-srcset]')];
	const loadNext = () => {
		const image = queue.shift();
		if (!image) return;
		if (!image.dataset.srcset) return loadNext();
		scheduleIdle(() => {
			if (!image.dataset.srcset) return loadNext();
			previewObserver?.unobserve(image);
			let done = false;
			const advance = () => {
				if (done) return;
				done = true;
				loadNext();
			};
			image.addEventListener('load', advance, { once: true });
			image.addEventListener('error', advance, { once: true });
			loadPreview(image, 'low');
			if (image.complete && image.currentSrc) advance();
		});
	};
	loadNext();
}

afterPageLoad(preloadHiddenTabs);

for (const button of features) {
	button.addEventListener('click', () => {
		selectFeature(button, true);
		history.replaceState(history.state, '', `#view-${button.dataset.view}`);
	});
}
if (featureList && 'ResizeObserver' in window) {
	new ResizeObserver(() => {
		const active = features.find(
			(button) => button.getAttribute('aria-pressed') === 'true',
		);
		positionTabPill(active, true);
	}).observe(featureList);
}
if (document.fonts?.ready) {
	document.fonts.ready.then(() => {
		const active = features.find(
			(button) => button.getAttribute('aria-pressed') === 'true',
		);
		positionTabPill(active, true);
	});
}
function showLinkedFeature() {
	const selected = features.find(
		(button) => `#view-${button.dataset.view}` === location.hash,
	);
	if (!selected) {
		// Older product and discount links still have a screen in the full tour.
		const slide = slides.findIndex((item) => `#view-${item.dataset.slide}` === location.hash);
		if (slide >= 0) {
			showStep(slide);
			tour.showModal();
			return;
		}
		const initial = features.find(
			(button) => button.getAttribute('aria-pressed') === 'true',
		);
		positionTabPill(initial, true);
		return;
	}
	selectFeature(selected);
	dashboard.scrollIntoView({ block: 'center', behavior: 'instant' });
}

for (const stage of document.querySelectorAll('[data-market-stage]')) {
	const buttons = stage.querySelectorAll('[data-locale]');
	const panels = stage.querySelectorAll('[data-locale-panel]');
	for (const button of buttons) {
		button.addEventListener('click', () => {
			const next = button.dataset.locale;
			if (!next || stage.dataset.active === next) return;
			stage.dataset.switched = 'true';
			stage.dataset.active = next;
			for (const b of buttons) {
				b.setAttribute('aria-pressed', String(b.dataset.locale === next));
			}
			for (const panel of panels) {
				panel.hidden = panel.dataset.localePanel !== next;
			}
		});
	}
}

for (const card of document.querySelectorAll('[data-review-card]')) {
	const toggle = card.querySelector('[data-review-toggle]');
	const statusText = card.querySelector('[data-review-status] span');
	if (!toggle || !statusText) continue;
	toggle.addEventListener('click', () => {
		const published = toggle.getAttribute('aria-checked') !== 'true';
		toggle.setAttribute('aria-checked', String(published));
		card.dataset.published = String(published);
		statusText.textContent = published
			? 'Published on store'
			: 'Hidden · waiting approval';
	});
}

const tour = document.querySelector('#tour');
const slides = [...tour.querySelectorAll('.slide')];
const zoomToggle = tour.querySelector('[data-toggle-zoom]');
let step = 0;

zoomToggle.addEventListener('click', () => {
	slides[step].querySelector('[data-zoom]').click();
});

function loadTourSlide(slide, priority = 'auto') {
	const image = slide?.querySelector('img[data-src]');
	if (!image) return null;
	image.fetchPriority = priority;
	image.src = image.dataset.src;
	image.removeAttribute('data-src');
	trackImage(image);
	return image;
}

function prefetchAdjacentSlides(index) {
	if (!canPrefetch()) return;
	const neighbors = [slides[index + 1], slides[index - 1]].filter(Boolean);
	for (const slide of neighbors) {
		if (!slide.querySelector('img[data-src]')) continue;
		scheduleIdle(() => loadTourSlide(slide, 'low'));
	}
}

function showStep(index) {
	if (index === slides.length) {
		tour.close();
		return;
	}
	if (index < 0) return;
	if (tour.open && index !== step) {
		tour.dataset.dir = index < step ? 'prev' : 'next';
	} else {
		tour.removeAttribute('data-dir');
	}
	step = index;
	// Tour screens are 2000 px wide, so load the current slide now and warm neighbors on idle.
	const loaded = loadTourSlide(slides[step], 'high');
	if (loaded && !loaded.complete) {
		loaded.addEventListener('load', () => prefetchAdjacentSlides(step), { once: true });
	} else {
		prefetchAdjacentSlides(step);
	}
	zoomToggle.textContent = 'Zoom in';
	slides.forEach((slide, i) => {
		slide.hidden = i !== step;
		slide.querySelector('[data-zoom]').setAttribute('aria-pressed', false);
	});
	tour.querySelector('[data-back]').disabled = step === 0;
	tour.querySelector('[data-next]').textContent =
		step === slides.length - 1 ? 'Done' : 'Next';
	tour.querySelector('.controls span').textContent =
		`${step + 1} of ${slides.length}`;
	tour.scrollTop = 0;
}

for (const button of tour.querySelectorAll('[data-retry]')) {
	button.addEventListener('click', () => {
		const zoom = button.closest('.slide').querySelector('[data-zoom]');
		retryImage(zoom.querySelector('img'));
		zoom.focus();
	});
}

for (const zoom of tour.querySelectorAll('[data-zoom]')) {
	zoom.addEventListener('click', (event) => {
		const frame = zoom.parentElement;
		const bounds = zoom.getBoundingClientRect();
		const x = event.detail ? (event.clientX - bounds.left) / bounds.width : 0.5;
		const y = event.detail ? (event.clientY - bounds.top) / bounds.height : 0.5;
		const enlarge = zoom.getAttribute('aria-pressed') !== 'true';
		zoom.setAttribute('aria-pressed', enlarge);
		zoomToggle.textContent = enlarge ? 'Zoom out' : 'Zoom in';
		frame.scrollLeft = zoom.offsetWidth * x - frame.clientWidth / 2;
		frame.scrollTop = zoom.offsetHeight * y - frame.clientHeight / 2;
	});
}

tour.addEventListener('keydown', (event) => {
	if (tour.querySelector('[data-zoom][aria-pressed=true]')) return;
	if (event.key === 'ArrowLeft') showStep(step - 1);
	if (event.key === 'ArrowRight' && step < slides.length - 1)
		showStep(step + 1);
});

for (const trigger of document.querySelectorAll('[data-open]')) {
	trigger.addEventListener('click', () => {
		const dialog = document.getElementById(trigger.dataset.open);
		const preview = trigger.querySelector('[data-state=failed] img');
		if (preview) retryImage(preview);
		if (dialog === tour) {
			const index = slides.findIndex(
				(slide) => slide.dataset.slide === trigger.dataset.screen,
			);
			showStep(index < 0 ? 0 : index);
		}
		dialog.showModal();
		// Start on the title, not a focus ring around Close.
		dialog.querySelector('.slide:not([hidden]) > h3, :scope > h3').focus();
	});
}
for (const dialog of document.querySelectorAll('dialog')) {
	dialog
		.querySelector('[data-close]')
		.addEventListener('click', () => dialog.close());
	dialog.addEventListener('click', (event) => {
		if (event.target !== dialog) return;
		const rect = dialog.getBoundingClientRect();
		if (
			event.clientX < rect.left ||
			event.clientX > rect.right ||
			event.clientY < rect.top ||
			event.clientY > rect.bottom
		)
			dialog.close();
	});
}
tour
	.querySelector('[data-next]')
	.addEventListener('click', () => showStep(step + 1));
tour
	.querySelector('[data-back]')
	.addEventListener('click', () => showStep(step - 1));

window.addEventListener('hashchange', showLinkedFeature);
showLinkedFeature();
