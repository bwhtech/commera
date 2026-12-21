// Plays the Flow recordings and MCP entrance animations in #agents.
// Without JS, each clip renders its final frame as a <noscript> image.

const HOLD_MS = 1600;
const FADE_MS = 380;
const READY_TIMEOUT_MS = 1500;
const PRELOAD_BEFORE_END_S = 2.5;
const TYPING_RATE = 2.5;

const scheduleIdle =
	window.requestIdleCallback ??
	((fn) => setTimeout(() => fn({ didTimeout: false, timeRemaining: () => 50 }), 250));

function canPrefetch() {
	return !navigator.connection?.saveData;
}

// isIntersecting fires on any sliver, so require minRatio; fall back to viewport
// share when a stage is taller than the viewport (e.g. landscape phones).
function isSufficientlyVisible(entry, minRatio = 0.35) {
	if (!entry.isIntersecting) return false;
	if (entry.intersectionRatio >= minRatio) return true;
	if (entry.boundingClientRect.height > window.innerHeight) {
		return entry.intersectionRect.height >= window.innerHeight * minRatio;
	}
	return false;
}

const VISIBILITY_THRESHOLDS = [0, 0.2, 0.35];

class FlowPlayer {
	constructor(door, motion) {
		this.tabs = [...door.querySelectorAll('[data-chat-tab]')];
		this.chats = [...door.querySelectorAll('[data-chat]')];
		this.videos = this.chats.map((chat) => chat.querySelector('video'));
		this.playButton = door.querySelector('[data-play-toggle]');

		this.current = 0;
		this.shown = 0;
		this.visible = false;
		this.running = motion;
		this.needsGesture = !motion;
		this.token = 0;
		this.timer = 0;
		this.holdLeft = null;
		this.holdStarted = 0;
		this.frame = 0;
		this.preloadedPeers = false;
		this.pausedByReducedMotion = false;

		this.bindEvents();
		this.updatePlayButton();
	}

	warm() {
		if (this.running) this.load(this.videos[this.current]);
		this.schedulePeerPreload();
	}

	setVisible(isVisible) {
		if (this.visible === isVisible) return;
		this.visible = isVisible;
		this.syncPlayback();
	}

	// Only the toggle changes the visitor's preference. Leaving the viewport
	// suspends both the recording and the short hold on its final frame.
	syncPlayback() {
		const video = this.videos[this.current];
		if (!this.running || !this.visible) {
			if (this.timer) {
				this.holdLeft = Math.max(0, this.holdLeft - (performance.now() - this.holdStarted));
				clearTimeout(this.timer);
				this.timer = 0;
			}
			this.stopTick();
			video.pause();
		} else if (this.holdLeft !== null) {
			this.holdStarted = performance.now();
			this.timer = setTimeout(() => this.switchTo(this.nextIndex()), this.holdLeft);
		} else {
			this.load(video);
			this.play(video);
			this.schedulePeerPreload();
		}
	}

	async switchTo(index) {
		if (!this.running && index === this.current) return;
		const my = ++this.token;
		const from = this.shown;
		clearTimeout(this.timer);
		this.timer = 0;
		this.holdLeft = null;
		this.stopTick();
		this.videos[from].pause();

		this.chats.forEach((chat, i) => {
			if (i !== index && chat.hasAttribute('data-in')) {
				chat.removeAttribute('data-in');
				this.videos[i].pause();
			}
		});

		this.current = index;
		this.markTab(index);
		this.setProgress(index, 0);

		const video = this.videos[index];
		if (!this.running) {
			this.showPoster(video);
			if (from !== index) this.crossfade(from, index);
			return;
		}

		if (video.readyState > 0) video.currentTime = 0;
		if (from !== index) {
			this.chats[index].dataset.pos = index > from ? 'after' : 'before';
			this.chats[index].setAttribute('data-in', '');
		}
		this.syncPlayback();
		if (from === index) return;
		await this.painted(video);
		if (my !== this.token) return;
		this.crossfade(from, index);
	}

	bindEvents() {
		this.videos.forEach((video, i) => {
			video.addEventListener('ended', () => this.onEnded(i));
		});

		this.playButton.addEventListener('click', () => {
			// An explicit choice wins over a later reduced-motion resume.
			this.pausedByReducedMotion = false;
			this.running = !this.running;
			if (this.running && this.needsGesture) {
				// Some browsers grant playback per element. Include the other
				// recordings in this tap so the next task needs no extra tap.
				this.needsGesture = false;
				for (const video of this.videos) {
					if (video === this.videos[this.current]) continue;
					video.play().catch(() => {});
					video.pause();
				}
			}
			this.updatePlayButton();
			this.syncPlayback();
		});

		this.tabs.forEach((tab, i) => tab.addEventListener('click', () => this.switchTo(i)));
	}

	// Preload remaining clips one by one during idle time once the active clip has buffered.
	schedulePeerPreload() {
		if (this.preloadedPeers || !this.running || !canPrefetch()) return;
		this.preloadedPeers = true;

		const first = this.videos[this.current];
		const queueOthers = () => {
			const rest = this.videos.filter((_, i) => i !== this.current);
			const nextClip = () => {
				const video = rest.shift();
				if (!video) return;
				scheduleIdle(() => {
					this.load(video);
					if (video.readyState >= 3) nextClip();
					else video.addEventListener('canplaythrough', nextClip, { once: true });
				});
			};
			nextClip();
		};

		if (first.readyState >= 3) queueOthers();
		else first.addEventListener('canplay', queueOthers, { once: true });
	}

	load(video) {
		if (video.preload !== 'auto') video.preload = 'auto';
		if (video.readyState === 0 && video.networkState !== HTMLMediaElement.NETWORK_LOADING) {
			video.load();
		}
	}

	setProgress(index, value) {
		this.tabs[index].style.setProperty('--p', Math.min(Math.max(value, 0), 1).toFixed(4));
	}

	markTab(index) {
		this.tabs.forEach((tab, i) => {
			tab.setAttribute('aria-pressed', String(i === index));
			if (i !== index) this.setProgress(i, 0);
		});
	}

	nextIndex() {
		return (this.current + 1) % this.chats.length;
	}

	syncRate(video) {
		const typingEnd = Number(video.dataset.typingEnd) || 0;
		const target = typingEnd > 0 && video.currentTime < typingEnd ? TYPING_RATE : 1;
		if (video.playbackRate !== target) video.playbackRate = target;
	}

	effectiveProgress(video) {
		const { currentTime, duration } = video;
		if (!duration) return 0;
		const typingEnd = Math.min(Number(video.dataset.typingEnd) || 0, duration);
		if (!typingEnd) return currentTime / duration;
		const elapsed =
			currentTime < typingEnd
				? currentTime / TYPING_RATE
				: typingEnd / TYPING_RATE + (currentTime - typingEnd);
		const total = typingEnd / TYPING_RATE + (duration - typingEnd);
		return elapsed / total;
	}

	tick() {
		cancelAnimationFrame(this.frame);
		const step = () => {
			const video = this.videos[this.current];
			this.syncRate(video);
			if (video.duration) {
				this.setProgress(this.current, this.effectiveProgress(video));
				// Some mobile players stop on the last frame without emitting ended.
				if (video.duration - video.currentTime <= 0.05) {
					this.onEnded(this.current);
					return;
				}
				if (video.duration - video.currentTime < PRELOAD_BEFORE_END_S) {
					this.load(this.videos[this.nextIndex()]);
				}
			}
			this.frame = requestAnimationFrame(step);
		};
		this.frame = requestAnimationFrame(step);
	}

	stopTick() {
		cancelAnimationFrame(this.frame);
	}

	play(video) {
		const token = this.token;
		this.syncRate(video);
		this.tick();
		video.play().catch((error) => {
			if (token !== this.token || error.name !== 'NotAllowedError') return;
			// A user gesture can start the same loop even if autoplay was blocked.
			this.running = false;
			this.needsGesture = true;
			this.syncPlayback();
			this.updatePlayButton();
			this.showPoster(video);
		});
	}

	painted(video) {
		return new Promise((resolve) => {
			const done = () => {
				clearTimeout(fallback);
				resolve();
			};
			const fallback = setTimeout(done, READY_TIMEOUT_MS);
			const onPlaying = () => {
				if ('requestVideoFrameCallback' in video) video.requestVideoFrameCallback(() => done());
				else requestAnimationFrame(() => done());
			};
			if (!video.paused && video.readyState >= 3) onPlaying();
			else video.addEventListener('playing', onPlaying, { once: true });
		});
	}

	crossfade(from, to) {
		if (from === to) return;
		const outgoing = this.chats[from];
		const incoming = this.chats[to];
		this.chats.forEach((chat, i) => {
			if (i !== from && i !== to) {
				chat.removeAttribute('data-out');
				chat.dataset.pos = i < to ? 'before' : 'after';
			}
		});
		outgoing.removeAttribute('data-on');
		outgoing.dataset.pos = from < to ? 'before' : 'after';
		outgoing.setAttribute('data-out', '');
		incoming.removeAttribute('data-in');
		incoming.dataset.pos = 'active';
		incoming.setAttribute('data-on', '');
		this.shown = to;
		setTimeout(() => {
			if (from === this.shown || from === this.current) return;
			outgoing.removeAttribute('data-out');
			const video = this.videos[from];
			video.pause();
			if (video.readyState > 0) video.currentTime = 0;
		}, FADE_MS + 40);
	}

	showPoster(video) {
		video.poster = video.dataset.last;
		video.preload = 'none';
		video.load();
	}

	onEnded(index) {
		if (index !== this.current || this.holdLeft !== null) return;
		this.setProgress(index, 1);
		this.stopTick();
		this.holdLeft = HOLD_MS;
		this.syncPlayback();
	}

	updatePlayButton() {
		this.playButton.toggleAttribute('data-playing', this.running);
		this.playButton.setAttribute('aria-label', this.running ? 'Pause Flow demos' : 'Play Flow demos');
	}

	// Follows the OS setting at runtime: stop on the static poster at once,
	// and resume only if reduced motion (not the visitor) paused playback.
	setReducedMotion(reduced) {
		const html = document.documentElement;
		if (reduced) {
			html.classList.remove('fd-armed');
			this.token++;
			this.pausedByReducedMotion = this.running;
			this.running = false;
			this.needsGesture = true;
			clearTimeout(this.timer);
			this.timer = 0;
			this.holdLeft = null;
			this.stopTick();
			for (const video of this.videos) video.pause();
			this.showPoster(this.videos[this.current]);
			this.updatePlayButton();
			this.syncPlayback();
			return;
		}

		html.classList.add('fd-armed');
		if (!this.pausedByReducedMotion) return;
		this.pausedByReducedMotion = false;
		this.running = true;
		this.updatePlayButton();
		this.syncPlayback();
	}
}

function initAgents(section) {
	const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
	const motion = !reducedMotion.matches && document.documentElement.classList.contains('fd-armed');
	const flow = new FlowPlayer(section.querySelector('.fd-flow'), motion);
	reducedMotion.addEventListener('change', (event) => flow.setReducedMotion(event.matches));

	const doors = new IntersectionObserver(
		(entries) => {
			for (const entry of entries) {
				const door = entry.target.closest('.fd-door');
				const visible = isSufficientlyVisible(entry, 0.35);
				door.toggleAttribute('data-live', visible);
				if (visible) door.setAttribute('data-play', '');
			}
		},
		{ threshold: VISIBILITY_THRESHOLDS },
	);
	section.querySelectorAll('[data-stage]').forEach((stage) => doors.observe(stage));

	const stage = section.querySelector('[data-flow-stage]');
	let onScreen = false;
	const update = () => flow.setVisible(onScreen && !document.hidden);
	new IntersectionObserver(
		([entry]) => {
			onScreen = isSufficientlyVisible(entry, 0.35);
			update();
		},
		{ threshold: VISIBILITY_THRESHOLDS },
	).observe(stage);
	document.addEventListener('visibilitychange', update);

	const warm = new IntersectionObserver(
		([entry]) => {
			if (!entry.isIntersecting) return;
			flow.warm();
			warm.disconnect();
		},
		{ rootMargin: '400px 0px' },
	);
	warm.observe(stage);
}

const root = document.querySelector('#agents.fd');
if (root) initAgents(root);
