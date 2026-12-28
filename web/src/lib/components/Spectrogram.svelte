<script lang="ts" module>
	import { cssColor, fft, hann, onThemeChange } from '$lib/dsp';

	// Only one recording plays at a time across the whole app, through one audio context (browsers
	// allow only a few of those).
	let stopCurrent: (() => void) | null = null;
	let shared: AudioContext | null = null;
	const audio = () => (shared ??= new AudioContext());

	/**
	 * Wake the sound for recordings. Browsers only start sound on a tap or a click, so whatever will
	 * play a recording a moment after one (once the recording has been fetched) calls this while the
	 * click is still fresh.
	 */
	export function wakeAudio(): void {
		const context = audio();
		if (context.state === 'suspended') void context.resume().catch(() => {});
	}
	let decoder: OfflineAudioContext | null = null;
	let menus = 0;

	/**
	 * Whether this browser can't play recordings as the station saves them (Opus: Safari learned it in
	 * 2025, and an older iPhone or iPad never will). Known from the first that played as WAV instead;
	 * the station then makes every one for it.
	 */
	let needsWav = false;
	const asWav = (url: string) => (/[?&]format=/.test(url) ? url : `${url}${url.includes('?') ? '&' : '?'}format=wav`);

	/** Spectrogram as a grid of intensities 0-1: columns over time, rows from low to high frequency. */
	function spectrogram(samples: Float32Array, rate: number, columns: number, maxHz: number) {
		const size = 1024;
		const bins = Math.min(size / 2, Math.ceil((maxHz / rate) * size));
		const hop = Math.max(1, Math.floor((samples.length - size) / Math.max(1, columns - 1)));
		const cols = Math.max(1, Math.min(columns, Math.floor((samples.length - size) / hop) + 1));
		const window = hann(size);
		const db = new Float32Array(cols * bins);
		const re = new Float32Array(size);
		const im = new Float32Array(size);
		for (let c = 0; c < cols; c++) {
			const offset = c * hop;
			for (let i = 0; i < size; i++) {
				re[i] = (samples[offset + i] ?? 0) * window[i];
				im[i] = 0;
			}
			fft(re, im);
			for (let b = 0; b < bins; b++) db[c * bins + b] = 10 * Math.log10(re[b] * re[b] + im[b] * im[b] + 1e-12);
		}
		const sorted = Float32Array.from(db).sort();
		const floor = sorted[Math.floor(sorted.length * 0.55)];
		const ceil = sorted[sorted.length - 1];
		const span = Math.max(1, ceil - floor);
		for (let i = 0; i < db.length; i++) db[i] = Math.pow(Math.min(1, Math.max(0, (db[i] - floor) / span)), 1.35);
		return { data: db, cols, bins };
	}
</script>

<script lang="ts">
	import { onDestroy } from 'svelte';
	import Icon from './Icon.svelte';
	import { bytes as bytesText, number } from '$lib/format';
	import { BOOSTS, HIGH_CUTS, LOW_CUTS, PITCHES, player } from '$lib/player.svelte';

	let {
		src,
		height = 120,
		axis = false,
		controls = true,
		rate = 1,
		loop = false,
		maxHz = 10000,
		label = 'recording',
		menu = false,
		info = null,
		detection = null,
		formats = ['original', 'wav', 'mp3'],
		plain = false,
		playing = $bindable(false),
		progress = $bindable(0),
		duration = $bindable(0)
	}: {
		src: string | null;
		height?: number;
		axis?: boolean;
		controls?: boolean;
		rate?: number;
		loop?: boolean;
		maxHz?: number;
		label?: string;
		/** The ⋯ menu: speed, listening aids, details and downloads. */
		menu?: boolean;
		/** For the menu's "About this recording". */
		info?: { codec?: string; bytes?: number; sample_rate?: number } | null;
		/** The detection this recording belongs to, for a link to its page. */
		detection?: number | null;
		/** The forms it can be downloaded in. */
		formats?: string[];
		/** Only the picture, to click on: whoever places it draws the play button and the time itself. */
		plain?: boolean;
		/** Whether it is playing now: for a button elsewhere on the page that plays it (see toggle). */
		playing?: boolean;
		/** How far through it is (0 to 1) and how long it is in seconds, for whoever draws the time. */
		progress?: number;
		duration?: number;
	} = $props();

	let box: HTMLDivElement;
	let canvas: HTMLCanvasElement;
	let width = $state(0);
	let phase = $state<'idle' | 'loading' | 'ready' | 'missing' | 'error'>('idle');
	// What the station said when it couldn't give the recording (a kind of file it can't play, say).
	let problem = $state<string | null>(null);
	let open = $state(false);
	let buffer: AudioBuffer | null = null;
	let chain: { input: AudioNode; low: BiquadFilterNode; high: BiquadFilterNode; gain: GainNode; out: AudioNode } | null = null;
	let node: AudioBufferSourceNode | null = null;
	let frame = 0;
	let visible = false;
	// undefined until the first src is seen, so a missing recording from the start still shows as missing.
	let loadedSrc: string | null | undefined = undefined;
	// Playback position in buffer seconds = offset + (now - since) * rate, kept right across rate changes.
	let offset = 0;
	let since = 0;
	let playRate = 1;
	const menuId = `player-menu-${++menus}`;

	// The frequency scale, leaving out a mark that would sit under the play button.
	const ticks = $derived(axis ? [2, 4, 6, 8].filter((k) => k * 1000 < maxHz && (!controls || (k * 1000 * (height - 8)) / maxHz > 58)) : []);
	// What this listener hears: the recording itself, or a copy lowered in pitch (made by the station).
	const heard = $derived(src ? player.heard(src) : null);
	const speed = $derived(rate * player.speed);
	const aids = $derived(player.aids);

	// The fetch under way, for whoever asked to play before it finished.
	let pending: Promise<void> | null = null;
	/** A phone that has just woken may wait on a connection that is gone: then it failed, and can be asked for again. */
	const FETCH_FOR_MS = 45_000;
	/** Whether this recording still has to be fetched: another was here, or fetching it failed. */
	const unfetched = (url: string) => loadedSrc !== url || phase === 'error';

	function load(url: string): Promise<void> {
		phase = 'loading';
		// (Another recording may be asked for while this one is on its way: then this one is dropped.)
		const still = () => loadedSrc === url;
		pending = (async () => {
			/** The recording's sound, from this address. Null: there is none, and why has been said. */
			const sound = async (address: string): Promise<ArrayBuffer | null> => {
				const res = await fetch(address, { signal: AbortSignal.timeout(FETCH_FOR_MS) });
				if (!still()) return null;
				if (!res.ok) {
					phase = res.status === 404 || res.status === 410 ? 'missing' : 'error';
					// (Said in words where the station says why; a recording simply gone needs none.)
					if (res.status === 415 || res.status === 410) {
						const detail = await res.json().then((b) => (typeof b?.detail === 'string' ? b.detail : null), () => null);
						if (still() && detail && !/no longer on disk|no clip/i.test(detail)) problem = detail;
					}
					return null;
				}
				return res.arrayBuffer();
			};
			try {
				problem = null;
				decoder ??= new OfflineAudioContext(1, 1, 48000);
				const saved = await sound(needsWav ? asWav(url) : url);
				if (!saved || !still()) return;
				let decoded: AudioBuffer;
				try {
					decoded = await decoder.decodeAudioData(saved);
				} catch (e) {
					if (needsWav || !still()) throw e;
					const wav = await sound(asWav(url));
					if (!wav || !still()) return;
					decoded = await decoder.decodeAudioData(wav);
					needsWav = true;
				}
				if (!still()) return;
				buffer = decoded;
				duration = buffer.duration;
				phase = 'ready';
				draw();
			} catch {
				if (still()) phase = 'error';
			}
		})();
		return pending;
	}

	function draw() {
		if (!buffer || !canvas || width === 0) return;
		const dpr = Math.min(2, window.devicePixelRatio || 1);
		canvas.width = Math.round(width * dpr);
		canvas.height = Math.round(height * dpr);
		const { data, cols, bins } = spectrogram(buffer.getChannelData(0), buffer.sampleRate, Math.min(900, Math.round(width)), maxHz);
		const [br, bg, bb] = cssColor(box, '--spec-bg');
		const [ir, ig, ib] = cssColor(box, '--spec-ink');
		const image = new ImageData(cols, bins);
		for (let c = 0; c < cols; c++) {
			for (let b = 0; b < bins; b++) {
				const v = data[c * bins + b];
				const o = ((bins - 1 - b) * cols + c) * 4;
				image.data[o] = br + (ir - br) * v;
				image.data[o + 1] = bg + (ig - bg) * v;
				image.data[o + 2] = bb + (ib - bb) * v;
				image.data[o + 3] = 255;
			}
		}
		const off = document.createElement('canvas');
		off.width = cols;
		off.height = bins;
		off.getContext('2d')!.putImageData(image, 0, 0);
		const out = canvas.getContext('2d')!;
		out.imageSmoothingEnabled = true;
		out.imageSmoothingQuality = 'high';
		out.drawImage(off, 0, 0, canvas.width, canvas.height);
	}

	function silence() {
		cancelAnimationFrame(frame);
		try {
			node?.stop();
		} catch {
			/* already stopped */
		}
		node = null;
	}

	function stop() {
		silence();
		playing = false;
		progress = 0;
		if (stopCurrent === stop) stopCurrent = null;
	}

	const position = () => (shared ? offset + (shared.currentTime - since) * playRate : 0);

	/** The listener's aids, between the recording and the speakers: low cut, high cut, boost, and a
	 * limiter so a boosted recording can't blare. */
	function wire(context: AudioContext) {
		const low = context.createBiquadFilter();
		low.type = 'highpass';
		const high = context.createBiquadFilter();
		high.type = 'lowpass';
		const gain = context.createGain();
		const limit = context.createDynamicsCompressor();
		limit.threshold.value = -1;
		limit.knee.value = 0;
		limit.ratio.value = 20;
		limit.attack.value = 0.003;
		limit.release.value = 0.1;
		low.connect(high).connect(gain).connect(limit).connect(context.destination);
		return { input: low, low, high, gain, out: limit };
	}

	function tune() {
		if (!chain || !shared) return;
		chain.low.frequency.value = aids.low_cut_hz || 10;
		chain.high.frequency.value = aids.high_cut_hz || Math.min(22000, shared.sampleRate / 2 - 100);
		chain.gain.gain.value = Math.pow(10, aids.boost_db / 20);
	}

	/** Play from ``seconds`` into the recording. */
	async function playFrom(seconds: number) {
		if (!buffer) return;
		if (stopCurrent !== stop) stopCurrent?.();
		silence();
		const ctx = audio();
		chain ??= wire(ctx);
		tune();
		// (A browser that won't start sound without a click of its own never says no: it only never
		// says yes. So the wait for it is a short one, and then nothing plays.)
		const running = () => ctx.state === 'running';
		if (!running()) {
			const woken = ctx.resume().then(
				() => true,
				() => false
			);
			await Promise.race([woken, new Promise((done) => setTimeout(done, 1500))]);
			if (!running() || !buffer) return;
		}
		const source = ctx.createBufferSource();
		source.buffer = buffer;
		source.playbackRate.value = speed;
		source.connect(chain.input);
		offset = Math.min(Math.max(0, seconds), Math.max(0, buffer.duration - 0.02));
		since = ctx.currentTime;
		playRate = speed;
		source.onended = () => {
			if (node !== source) return;
			if (loop && playing) playFrom(0);
			else stop();
		};
		source.start(0, offset);
		node = source;
		playing = true;
		stopCurrent = stop;
		const tick = () => {
			if (!playing || !buffer) return;
			progress = Math.min(1, position() / buffer.duration);
			frame = requestAnimationFrame(tick);
		};
		frame = requestAnimationFrame(tick);
	}

	/**
	 * Play from the start, or stop: the picture's own button, and any button elsewhere on the page
	 * that plays this recording. One that hasn't been fetched yet (its picture hasn't been seen) is
	 * fetched first.
	 */
	export async function toggle() {
		if (playing) return stop();
		const wanted = heard;
		if (!wanted) return;
		// Woken while the click that asked is still fresh, so the browser lets it sound after the wait.
		wakeAudio();
		// (What is held may still be the recording shown a moment ago, when another has just been asked for.)
		if (!buffer || loadedSrc !== wanted) {
			if (unfetched(wanted)) {
				stop();
				buffer = null;
				loadedSrc = wanted;
				load(wanted);
			}
			await pending;
			if (heard !== wanted) return;
		}
		await playFrom(0);
	}

	/** Play from the start, whatever is playing now. */
	export async function start() {
		if (playing) stop();
		await toggle();
	}

	/** Stop, and go back to the start. */
	export function halt() {
		stop();
	}

	// A click on the picture plays from there (buttons and the menu look after themselves).
	function seek(e: MouseEvent) {
		if (phase !== 'ready' || !controls || (e.target as HTMLElement).closest('button, a, input, select')) return;
		const rect = box.getBoundingClientRect();
		playFrom(((e.clientX - rect.left) / Math.max(1, rect.width)) * duration);
	}

	// The same for keys: a slider under the picture (out of sight until it has the keyboard).
	function slide(e: Event) {
		playFrom(Number((e.currentTarget as HTMLInputElement).value));
	}

	$effect(() => {
		const next = speed;
		if (!node || !shared || next === playRate) return;
		offset = position();
		since = shared.currentTime;
		playRate = next;
		node.playbackRate.value = next;
	});

	$effect(() => {
		void aids;
		tune();
	});

	$effect(() => {
		if (!box) return;
		const resize = new ResizeObserver(([entry]) => {
			width = entry.contentRect.width;
		});
		const seen = new IntersectionObserver(([entry]) => {
			visible = entry.isIntersecting;
			if (visible && heard && unfetched(heard)) {
				loadedSrc = heard;
				load(heard);
			}
		});
		resize.observe(box);
		seen.observe(box);
		return () => {
			resize.disconnect();
			seen.disconnect();
		};
	});

	$effect(() => {
		if (heard !== loadedSrc) {
			stop();
			buffer = null;
			phase = heard ? 'idle' : 'missing';
			if (!heard) loadedSrc = heard;
			if (heard && visible) {
				loadedSrc = heard;
				load(heard);
			}
		}
	});

	$effect(() => {
		void width;
		if (phase === 'ready') draw();
	});

	// Redraw when the theme changes so spectrogram ink always matches.
	$effect(() => onThemeChange(() => draw()));

	// The menu closes on a click anywhere else, and on Esc.
	$effect(() => {
		if (!open) return;
		// (Asked of the path the click took, since what was clicked may be gone by now.)
		const away = (e: MouseEvent) => {
			const inside = e.composedPath().some((el) => el instanceof HTMLElement && (el.id === menuId || el.getAttribute('aria-controls') === menuId));
			if (!inside) open = false;
		};
		const esc = (e: KeyboardEvent) => {
			if (e.key === 'Escape') open = false;
		};
		document.addEventListener('click', away);
		document.addEventListener('keydown', esc);
		return () => {
			document.removeEventListener('click', away);
			document.removeEventListener('keydown', esc);
		};
	});

	onDestroy(() => {
		stop();
		chain?.out.disconnect();
	});

	const fmt = (s: number) => `${Math.floor(Math.max(0, Math.round(s)) / 60)}:${String(Math.max(0, Math.round(s)) % 60).padStart(2, '0')}`;
	const FORMAT_NAMES: Record<string, string> = { original: 'As saved', wav: 'WAV', mp3: 'MP3' };
	const CODEC_NAMES: Record<string, string> = { opus: 'Opus', vorbis: 'Ogg Vorbis', flac: 'FLAC', wav: 'WAV', mp3: 'MP3' };
	const about = $derived(
		[
			duration ? `${fmt(duration)} long` : null,
			info?.codec ? (CODEC_NAMES[info.codec] ?? info.codec.toUpperCase()) : null,
			info?.sample_rate ? `${number(info.sample_rate / 1000)} kHz` : null,
			info?.bytes ? bytesText(info.bytes) : null
		].filter(Boolean)
	);
</script>

<div class="player">
	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
	<div class="spec" class:seekable={controls && phase === 'ready'} bind:this={box} style:height="{height}px" onclick={seek}>
		<canvas bind:this={canvas} class:shown={phase === 'ready'} aria-hidden="true"></canvas>
		{#if phase === 'loading' || phase === 'idle'}
			<div class="placeholder skeleton"></div>
		{:else if phase === 'missing'}
			<div class="placeholder note">{problem ?? 'No recording was kept for this one'}</div>
		{:else if phase === 'error'}
			<div class="placeholder note">
				{problem ?? 'This recording couldn’t be loaded'}
				{#if controls && !plain && !problem}<button class="btn btn-line sm" type="button" onclick={toggle}>Try again</button>{/if}
			</div>
		{/if}
		{#each ticks as k (k)}
			<span class="tick" style:bottom="{(k * 1000 * (height - 8)) / maxHz}px">{k} kHz</span>
		{/each}
		{#if playing}
			<span class="head" style:left="{progress * 100}%"></span>
		{/if}
		{#if controls && phase === 'ready'}
			{#if !plain}
			<button class="play" class:small={height < 90} onclick={toggle} aria-label={playing ? `Pause ${label}` : `Play ${label}`}>
				<Icon name={playing ? 'pause' : 'play'} size={height < 90 ? 14 : 16} />
			</button>
			{/if}
			<input
				class="slider"
				type="range"
				min="0"
				max={duration}
				step="0.5"
				value={progress * duration}
				oninput={slide}
				aria-label="Where in the {label} to play from"
				aria-valuetext="{fmt(progress * duration)} of {fmt(duration)}"
			/>
			{#if !plain}<span class="time mono">{playing ? `${fmt(progress * duration)} / ` : ''}{fmt(duration)}</span>{/if}
			{#if menu}
				<button
					class="more"
					class:on={player.active}
					class:small={height < 90}
					type="button"
					onclick={() => (open = !open)}
					aria-expanded={open}
					aria-controls={menuId}
					aria-label="How this recording plays, and downloads"
					title="Speed, listening aids and downloads"
				>
					<Icon name="more" size={16} />
				</button>
			{/if}
		{/if}
	</div>

	{#if menu && open}
		<div class="menu" id={menuId} role="group" aria-label="How recordings play for you">
			<div class="row">
				<span class="name">Speed</span>
				<div class="seg" role="group" aria-label="Speed">
					<button type="button" class:on={player.speed === 1} aria-pressed={player.speed === 1} onclick={() => (player.speed = 1)}>Full</button>
					<button type="button" class:on={player.speed === 0.5} aria-pressed={player.speed === 0.5} onclick={() => (player.speed = 0.5)}>Half</button>
				</div>
			</div>
			<label class="row">
				<span class="name">Pitch</span>
				<select value={aids.pitch} onchange={(e) => player.set('pitch', Number(e.currentTarget.value))}>
					{#each PITCHES as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
				</select>
			</label>
			<label class="row">
				<span class="name">Volume boost</span>
				<select value={aids.boost_db} onchange={(e) => player.set('boost_db', Number(e.currentTarget.value))}>
					{#each BOOSTS as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
				</select>
			</label>
			<label class="row">
				<span class="name">Leave out rumble</span>
				<select value={aids.low_cut_hz} onchange={(e) => player.set('low_cut_hz', Number(e.currentTarget.value))}>
					{#each LOW_CUTS as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
				</select>
			</label>
			<label class="row">
				<span class="name">Leave out hiss</span>
				<select value={aids.high_cut_hz} onchange={(e) => player.set('high_cut_hz', Number(e.currentTarget.value))}>
					{#each HIGH_CUTS as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
				</select>
			</label>
			<p class="hint">
				These settings are only for you and apply to every recording you play. They don’t change the recordings themselves.
				{#if player.active}<button class="link" type="button" onclick={() => player.reset()}>Back to plain</button>{/if}
			</p>
			{#if about.length}<p class="about"><span class="overline">This recording</span>{about.join(' · ')}</p>{/if}
			{#if src}
				<p class="downloads">
					<span class="overline">Download{aids.pitch ? ' (lowered)' : ''}</span>
					{#each formats as f (f)}<a href={player.download(src, f)} download>{FORMAT_NAMES[f] ?? f}</a>{/each}
				</p>
			{/if}
			{#if detection !== null}<a class="open" href="/detections/{detection}">Open this detection<Icon name="arrowRight" size={14} /></a>{/if}
		</div>
	{/if}
</div>

<style>
	.player {
		position: relative;
		width: 100%;
	}
	.spec {
		position: relative;
		width: 100%;
		border-radius: 12px;
		overflow: hidden;
		background: var(--spec-bg);
	}
	.spec.seekable {
		cursor: pointer;
	}
	.spec:has(.slider:focus-visible) {
		outline: 2px solid var(--moss);
		outline-offset: 2px;
	}
	canvas {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		opacity: 0;
		transition: opacity 0.3s ease;
	}
	canvas.shown {
		opacity: 1;
	}
	.placeholder {
		position: absolute;
		inset: 0;
		border-radius: 0;
	}
	.note {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 12px;
		font-size: 13px;
		color: var(--ink-3);
	}
	.tick {
		position: absolute;
		left: 8px;
		font-family: var(--mono);
		font-size: 10px;
		line-height: 1;
		color: var(--ink-3);
		transform: translateY(50%);
		pointer-events: none;
	}
	.head {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 2px;
		margin-left: -1px;
		background: var(--ember);
		pointer-events: none;
	}
	.play {
		position: absolute;
		left: 10px;
		bottom: 10px;
		display: grid;
		place-items: center;
		width: 40px;
		height: 40px;
		padding: 0;
		border: 0;
		border-radius: 999px;
		background: var(--ink);
		color: var(--paper);
		box-shadow: 0 2px 10px oklch(0.2 0.02 160 / 0.22);
	}
	.play.small {
		width: 32px;
		height: 32px;
		left: 8px;
		bottom: 8px;
	}
	/* For the keyboard: reachable with Tab, moved with the arrow keys, never in the way of the picture. */
	.slider {
		position: absolute;
		left: 0;
		right: 0;
		bottom: 0;
		width: 100%;
		height: 4px;
		margin: 0;
		opacity: 0;
		pointer-events: none;
	}
	.time {
		position: absolute;
		right: 10px;
		bottom: 10px;
		padding: 3px 7px;
		border-radius: 6px;
		font-size: 11px;
		background: color-mix(in oklab, var(--spec-bg) 75%, transparent);
		color: var(--ink-2);
		pointer-events: none;
	}
	.more {
		position: absolute;
		top: 8px;
		right: 8px;
		display: grid;
		place-items: center;
		width: 32px;
		height: 32px;
		padding: 0;
		border: 0;
		border-radius: 999px;
		background: color-mix(in oklab, var(--spec-bg) 78%, transparent);
		color: var(--ink-2);
	}
	.more.small {
		top: 4px;
		right: 4px;
		width: 28px;
		height: 28px;
	}
	.more:hover,
	.more[aria-expanded='true'] {
		background: var(--surface);
		color: var(--ink);
	}
	/* Something is changing the sound: the button says so. */
	.more.on {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.menu {
		position: absolute;
		top: 44px;
		right: 8px;
		z-index: 15;
		display: flex;
		flex-direction: column;
		gap: 10px;
		width: min(310px, calc(100% - 16px));
		min-width: min(280px, 92vw);
		padding: 14px;
		border: 1px solid var(--line);
		border-radius: 16px;
		background: var(--surface);
		box-shadow: var(--shadow);
		font-size: 13.5px;
	}
	.row {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr);
		align-items: center;
		gap: 10px;
	}
	.name {
		font-weight: 600;
		color: var(--ink);
	}
	.menu select {
		width: 100%;
		min-height: 36px;
		padding: 0 8px;
		border: 1px solid var(--line-2);
		border-radius: 10px;
		background: var(--surface);
		color: var(--ink);
		font: inherit;
		font-size: 13px;
	}
	.menu .seg {
		justify-self: start;
	}
	.hint {
		font-size: 12px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.link {
		padding: 0;
		border: 0;
		background: none;
		color: var(--moss-ink);
		font: inherit;
		font-weight: 600;
		text-decoration: underline;
	}
	.about,
	.downloads {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 10px;
		padding-top: 10px;
		border-top: 1px solid var(--line);
		color: var(--ink-2);
	}
	.about .overline,
	.downloads .overline {
		flex-basis: 100%;
	}
	.downloads a {
		font-weight: 600;
		text-decoration: underline;
	}
	.open {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding-top: 10px;
		border-top: 1px solid var(--line);
		font-weight: 600;
	}
</style>
