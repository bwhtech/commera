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
		{ rootMargin: '1200px 0px' },
	);
	for (const image of previews) {
		if (!image.closest('[aria-hidden="true"]')) previewObserver.observe(image);
	}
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

const featureCaptions = dashboard ? [...dashboard.querySelectorAll('.feature-caption')] : [];

function selectFeature(selected, animate = false) {
	if (animate && dashboard) dashboard.dataset.switched = 'true';
	const selectedIndex = features.indexOf(selected);
	for (let i = 0; i < features.length; i++) {
		const button = features[i];
		const active = i === selectedIndex;
		const pos = i < selectedIndex ? 'before' : i > selectedIndex ? 'after' : 'active';
		button.setAttribute('aria-pressed', active);
		const panel = document.getElementById(button.getAttribute('aria-controls'));
		panel.dataset.pos = pos;
		panel.setAttribute('aria-hidden', String(!active));
		panel.inert = !active;
		const caption = featureCaptions[i];
		if (caption) {
			caption.dataset.pos = pos;
			caption.setAttribute('aria-hidden', String(!active));
		}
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

for (const button of features) {
	const panel = document.getElementById(button.getAttribute('aria-controls'));
	if (panel) panel.inert = button.getAttribute('aria-pressed') !== 'true';
}

// Warm deferred page screenshots (Discounts, Helpdesk, Themes) and hidden dashboard tabs
// one by one during idle time after load so scrolling or switching tabs shows them immediately.
function preloadDeferredPreviews() {
	if (!canPrefetch()) return;
	const visible = [...document.querySelectorAll('img[data-srcset]')].filter(
		(image) => !image.closest('[hidden], [aria-hidden="true"]'),
	);
	const hiddenTabs = dashboard
		? [...dashboard.querySelectorAll('.feature[aria-hidden="true"] img[data-srcset]')]
		: [];
	const queue = [...visible, ...hiddenTabs];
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

afterPageLoad(preloadDeferredPreviews);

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
	const buttons = [...stage.querySelectorAll('[data-locale]')];
	const panels = [...stage.querySelectorAll('[data-locale-panel]')];
	panels.forEach((panel) => {
		panel.inert = panel.dataset.localePanel !== stage.dataset.active;
	});
	buttons.forEach((button, index) => {
		button.addEventListener('click', () => {
			const next = button.dataset.locale;
			if (!next || stage.dataset.active === next) return;
			stage.dataset.switched = 'true';
			stage.dataset.active = next;
			buttons.forEach((b, i) => {
				b.setAttribute('aria-pressed', String(i === index));
			});
			panels.forEach((panel, i) => {
				const active = i === index;
				panel.dataset.pos = i < index ? 'before' : i > index ? 'after' : 'active';
				panel.setAttribute('aria-hidden', String(!active));
				panel.inert = !active;
			});
		});
	});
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
const nextButton = tour.querySelector('[data-next]');
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
let step = 0;
let zoomAnimation = null;

function setButtonLabel(button, activeKey) {
	for (const label of button.querySelectorAll('[data-label]')) {
		const hidden = label.dataset.label !== activeKey;
		label.toggleAttribute('data-hidden', hidden);
		if (hidden) label.setAttribute('aria-hidden', 'true');
		else label.removeAttribute('aria-hidden');
	}
}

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

// Pointer navigation slides between screens. Keyboard navigation switches at once.
function showStep(index, animate = true) {
	if (index === slides.length) {
		tour.close();
		return;
	}
	if (index < 0) return;
	zoomAnimation?.cancel();
	if (animate && tour.open && index !== step) {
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
	setButtonLabel(zoomToggle, 'in');
	slides.forEach((slide, i) => {
		slide.hidden = i !== step;
		slide.querySelector('[data-zoom]').setAttribute('aria-pressed', false);
	});
	tour.querySelector('[data-back]').disabled = step === 0;
	setButtonLabel(nextButton, step === slides.length - 1 ? 'done' : 'next');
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

// The fitted screen uses object-fit: contain, so measure the picture, not its letterboxed box.
function pictureRect(image) {
	const box = image.getBoundingClientRect();
	const ratio = image.naturalWidth / image.naturalHeight;
	if (!ratio || !box.width || !box.height) return box;
	const width = Math.min(box.width, box.height * ratio);
	const height = width / ratio;
	return {
		left: box.left + (box.width - width) / 2,
		top: box.top + (box.height - height) / 2,
		width,
		height,
		box,
	};
}

// Play the size change as a transform from the old picture to the new one, toward the clicked point.
function flipZoom(image, first, frame, enlarge) {
	// Hide the frame's scrollbars while the large picture shrinks back inside it.
	if (!enlarge) frame.dataset.zooming = '';
	const last = pictureRect(image);
	if (!first.width || !first.height || !last.width || !last.height) {
		delete frame.dataset.zooming;
		return;
	}
	const scale = first.width / last.width;
	const box = last.box ?? last;
	const dx = first.left - box.left - scale * (last.left - box.left);
	const dy = first.top - box.top - scale * (last.top - box.top);
	zoomAnimation = image.animate(
		[
			{ transformOrigin: '0 0', transform: `translate(${dx}px, ${dy}px) scale(${scale})` },
			{ transformOrigin: '0 0', transform: 'translate(0, 0) scale(1)' },
		],
		{ duration: 240, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
	);
	const animation = zoomAnimation;
	const clear = () => {
		if (zoomAnimation === animation) zoomAnimation = null;
		delete frame.dataset.zooming;
	};
	animation.addEventListener('finish', clear);
	animation.addEventListener('cancel', clear);
}

for (const zoom of tour.querySelectorAll('[data-zoom]')) {
	zoom.addEventListener('click', (event) => {
		const frame = zoom.parentElement;
		const image = zoom.querySelector('img');
		// Mid-flight this reads the moving picture, so a second click reverses from where it is.
		const first = pictureRect(image);
		const clamp = (value) => Math.min(Math.max(value, 0), 1);
		const x = event.detail && first.width ? clamp((event.clientX - first.left) / first.width) : 0.5;
		const y = event.detail && first.height ? clamp((event.clientY - first.top) / first.height) : 0.5;
		zoomAnimation?.cancel();
		const enlarge = zoom.getAttribute('aria-pressed') !== 'true';
		zoom.setAttribute('aria-pressed', enlarge);
		setButtonLabel(zoomToggle, enlarge ? 'out' : 'in');
		frame.scrollLeft = zoom.offsetWidth * x - frame.clientWidth / 2;
		frame.scrollTop = zoom.offsetHeight * y - frame.clientHeight / 2;
		if (reduceMotion.matches || !image.animate) return;
		flipZoom(image, first, frame, enlarge);
	});
}

tour.addEventListener('keydown', (event) => {
	if (tour.querySelector('[data-zoom][aria-pressed=true]')) return;
	if (event.key === 'ArrowLeft') showStep(step - 1, false);
	if (event.key === 'ArrowRight' && step < slides.length - 1)
		showStep(step + 1, false);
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
// A keyboard press on a button reports detail 0, so it switches screens without the slide.
tour
	.querySelector('[data-next]')
	.addEventListener('click', (event) => showStep(step + 1, event.detail !== 0));
tour
	.querySelector('[data-back]')
	.addEventListener('click', (event) => showStep(step - 1, event.detail !== 0));

window.addEventListener('hashchange', showLinkedFeature);
showLinkedFeature();

// Play each illustration once comfortably in view and pause it offscreen or in background tabs.
// Without --demo-play the final values show, so reduced motion and disabled scripts see the end state.
const motion = matchMedia('(prefers-reduced-motion: no-preference)');
const START_SHARE = 0.6;
const RESUME_SHARE = 0.4;
const PAUSE_SHARE = 0.15;

// Share of the demo inside the active viewport zone, measured against the zone for tall demos.
function visibleShare(entry) {
	if (!entry.isIntersecting) return 0;
	const height = entry.boundingClientRect.height;
	const viewport = entry.rootBounds?.height || window.innerHeight;
	if (!height) return 0;
	if (height <= viewport) return entry.intersectionRatio;
	return entry.intersectionRect.height / viewport;
}

function setUpDemos() {
	const demos = [...document.querySelectorAll('[data-demo]')].map((element) => ({
		element,
		started: false,
		decoded: false,
		visible: false,
	}));
	const byElement = new Map(demos.map((demo) => [demo.element, demo]));

	function applyPlay(demo) {
		const running = demo.decoded && demo.visible && !document.hidden && motion.matches;
		demo.element.style.setProperty('--demo-play', running ? 'running' : 'paused');
	}

	function start(demo) {
		demo.started = true;
		// A direct link or fast scroll can reach the demo before its lazy screenshot starts loading.
		for (const pending of demo.element.querySelectorAll('img[data-srcset]')) {
			previewObserver?.unobserve(pending);
			loadPreview(pending, 'high');
		}
		const images = Array.from(demo.element.querySelectorAll('img'), (image) => image.decode());
		Promise.allSettled(images).then(() => {
			if (!motion.matches) return;
			demo.decoded = true;
			applyPlay(demo);
		});
	}

	const observer = new IntersectionObserver((entries) => {
		for (const entry of entries) {
			const demo = byElement.get(entry.target);
			const share = visibleShare(entry);
			if (!demo.started) {
				if (share < START_SHARE) continue;
				demo.visible = true;
				start(demo);
				continue;
			}
			if (share < PAUSE_SHARE) demo.visible = false;
			else if (share >= RESUME_SHARE) demo.visible = true;
			applyPlay(demo);
		}
	}, {
		// Trim the bottom 15% so demos don't start and finish at the bottom edge while reading copy above.
		rootMargin: '0px 0px -15% 0px',
		threshold: [0, PAUSE_SHARE, 0.25, RESUME_SHARE, START_SHARE, 0.8, 1],
	});

	function onVisibilityChange() {
		for (const demo of demos) if (demo.started) applyPlay(demo);
	}

	for (const demo of demos) {
		demo.element.style.setProperty('--demo-play', 'paused');
		observer.observe(demo.element);
	}
	document.addEventListener('visibilitychange', onVisibilityChange);

	// Reduced motion turned on mid-visit: settle every demo on its final state.
	motion.addEventListener('change', () => {
		if (motion.matches) return;
		observer.disconnect();
		document.removeEventListener('visibilitychange', onVisibilityChange);
		delete document.documentElement.dataset.demosArmed;
		for (const demo of demos) demo.element.style.removeProperty('--demo-play');
	}, { once: true });
}

if (motion.matches && 'IntersectionObserver' in window) setUpDemos();
