// Plays the Flow recordings and MCP entrance animations in #agents.
// Without JS, each clip renders its final frame as a <noscript> image.

const HOLD_MS = 1600;
const FADE_MS = 170;
const READY_TIMEOUT_MS = 1500;
const PRELOAD_BEFORE_END_S = 2.5;
const TYPING_RATE = 2.5;

const scheduleIdle =
	window.requestIdleCallback ??
	((fn) => setTimeout(() => fn({ didTimeout: false, timeRemaining: () => 50 }), 250));

function canPrefetch() {
	return !navigator.connection?.saveData;
}

class FlowPlayer {
	constructor(section, door, motion) {
		this.section = section;
		this.tabs = [...door.querySelectorAll('[data-chat-tab]')];
		this.chats = [...door.querySelectorAll('[data-chat]')];
		this.videos = this.chats.map((chat) => chat.querySelector('video'));
		this.playButton = door.querySelector('[data-play-once]');
		this.playLabel = door.querySelector('[data-play-label]');

		this.current = 0;
		this.shown = 0;
		this.visible = false;
		this.started = false;
		this.autoplay = motion;
		this.token = 0;
		this.timer = 0;
		this.phase = 'idle';
		this.holdLeft = HOLD_MS;
		this.holdStarted = 0;
		this.frame = 0;
		this.preloadedPeers = false;

		this.bindEvents();
	}

	warm() {
		if (this.autoplay) this.load(this.videos[this.current]);
		this.schedulePeerPreload();
	}

	setVisible(isVisible) {
		if (this.visible === isVisible) return;
		this.visible = isVisible;
		if (!this.autoplay) return;

		const video = this.videos[this.current];
		if (!isVisible) {
			if (this.phase === 'hold') {
				this.holdLeft = Math.max(0, this.holdLeft - (performance.now() - this.holdStarted));
			}
			clearTimeout(this.timer);
			this.stopTick();
			video.pause();
			return;
		}

		if (!this.started) {
			this.started = true;
			this.load(video);
			this.play(video);
		} else if (this.phase === 'hold') {
			this.hold(this.holdLeft);
		} else {
			this.play(video);
		}
	}

	async switchTo(index) {
		const my = ++this.token;
		const from = this.shown;
		clearTimeout(this.timer);

		this.chats.forEach((chat, i) => {
			if (i !== index && chat.hasAttribute('data-in')) {
				chat.removeAttribute('data-in');
				this.videos[i].pause();
			}
		});

		this.current = index;
		this.markTab(index);
		this.setProgress(index, 0);

		if (!this.autoplay) {
			this.stopTick();
			this.swap(from, index);
			this.updatePlayButton();
			return;
		}

		const video = this.videos[index];
		this.load(video);
		if (video.readyState > 0) video.currentTime = 0;

		if (!this.visible) {
			this.chats[from].removeAttribute('data-on');
			this.chats[index].setAttribute('data-on', '');
			this.shown = index;
			if (from !== index) this.videos[from].pause();
			this.phase = 'delay';
			return;
		}

		if (from === index) {
			this.play(video);
			return;
		}

		this.chats[index].setAttribute('data-in', '');
		this.play(video);
		await this.painted(video);
		if (my !== this.token) return;
		this.crossfade(from, index);
	}

	bindEvents() {
		this.videos.forEach((video, i) => {
			video.addEventListener('ended', () => this.onEnded(i));
			video.addEventListener('play', () => i === this.current && this.updatePlayButton());
			video.addEventListener('pause', () => i === this.current && this.updatePlayButton());
		});

		this.playButton.addEventListener('click', () => {
			const video = this.videos[this.current];
			if (!video.paused && !video.ended) {
				video.pause();
				this.stopTick();
				return;
			}
			this.load(video);
			if (video.ended || video.readyState === 0) video.currentTime = 0;
			this.syncRate(video);
			this.tick();
			video.play().catch(() => {});
		});

		this.tabs.forEach((tab, i) => tab.addEventListener('click', () => this.switchTo(i)));
	}

	// Preload remaining clips one by one during idle time once the active clip has buffered.
	schedulePeerPreload() {
		if (this.preloadedPeers || !this.autoplay || !canPrefetch()) return;
		this.preloadedPeers = true;

		const first = this.videos[this.current];
		const queueOthers = () => {
			const rest = this.videos.filter((_, i) => i !== this.current);
			const nextClip = () => {
				const video = rest.shift();
				if (!video || !this.autoplay) return;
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
				if (this.autoplay && video.duration - video.currentTime < PRELOAD_BEFORE_END_S) {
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

	later(ms, fn) {
		clearTimeout(this.timer);
		this.timer = setTimeout(fn, ms);
	}

	hold(ms = HOLD_MS) {
		this.phase = 'hold';
		this.holdLeft = ms;
		this.holdStarted = performance.now();
		this.later(ms, () => this.switchTo(this.nextIndex()));
	}

	play(video) {
		this.phase = 'playing';
		this.syncRate(video);
		this.tick();
		return video.play().catch((error) => {
			if (error.name === 'NotAllowedError') this.refuse();
		});
	}

	// Browser refused autoplay without a gesture: show final frames and the Play button.
	refuse() {
		this.autoplay = false;
		this.phase = 'idle';
		clearTimeout(this.timer);
		this.stopTick();
		this.section.setAttribute('data-blocked', '');
		this.videos.forEach((video) => {
			video.poster = video.dataset.last;
			video.load();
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
		this.chats.forEach((chat, i) => {
			if (i !== from && i !== to) chat.removeAttribute('data-out');
		});
		outgoing.removeAttribute('data-on');
		outgoing.setAttribute('data-out', '');
		this.chats[to].removeAttribute('data-in');
		this.chats[to].setAttribute('data-on', '');
		this.shown = to;
		setTimeout(() => {
			if (from === this.shown) return;
			outgoing.removeAttribute('data-out');
			const video = this.videos[from];
			video.pause();
			if (video.readyState > 0) video.currentTime = 0;
		}, FADE_MS + 40);
	}

	swap(from, to) {
		this.chats[from].removeAttribute('data-on');
		this.chats[to].setAttribute('data-on', '');
		this.shown = to;
		const video = this.videos[from];
		if (from !== to && video.readyState > 0) {
			video.pause();
			video.load();
		}
	}

	onEnded(index) {
		if (index !== this.current) return;
		this.setProgress(index, 1);
		this.stopTick();
		if (this.autoplay) {
			this.hold();
		} else {
			this.phase = 'idle';
			this.updatePlayButton();
		}
	}

	updatePlayButton() {
		const video = this.videos[this.current];
		const playing = !video.paused && !video.ended;
		this.playLabel.textContent = playing ? 'Pause' : video.ended ? 'Play again' : 'Play';
		this.playButton.toggleAttribute('data-playing', playing);
		this.playButton.setAttribute(
			'aria-label',
			`${this.playLabel.textContent}: ${this.tabs[this.current].textContent.trim()}`,
		);
	}
}

function initAgents(section) {
	const motion = document.documentElement.classList.contains('fd-armed');
	const flow = new FlowPlayer(section, section.querySelector('.fd-flow'), motion);

	const doors = new IntersectionObserver(
		(entries) => {
			for (const entry of entries) {
				const door = entry.target.closest('.fd-door');
				door.toggleAttribute('data-live', entry.isIntersecting);
				if (entry.isIntersecting) door.setAttribute('data-play', '');
			}
		},
		{ threshold: 0.35 },
	);
	section.querySelectorAll('[data-stage]').forEach((stage) => doors.observe(stage));

	const stage = section.querySelector('[data-flow-stage]');
	let onScreen = false;
	const update = () => flow.setVisible(onScreen && !document.hidden);
	new IntersectionObserver(
		([entry]) => {
			onScreen = entry.isIntersecting;
			update();
		},
		{ threshold: 0.35 },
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
