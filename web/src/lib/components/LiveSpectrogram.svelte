<script lang="ts">
	/**
	 * The moving picture of the microphone's sound: the newest at the right, a column of pixels for
	 * each slice of time, low notes at the foot and high ones at the top. Whoever shows it hands it
	 * the sound as it arrives (``push``) and decides its colours: the ground is ``--spec-bg`` and the
	 * ink ``--spec-ink``, which a dark panel may set to colours of its own; ``--spec-mid`` (faint
	 * sound) and ``--spec-hot`` (the loudest) may be set too, for a picture in more than one colour.
	 *
	 * How a call is made to stand out (it used not to: a station's owner couldn't make the calls out,
	 * "thin" beside the old app's picture):
	 *  - Each pitch is measured against its own background, learned as the sound goes by. A yard's
	 *    noise is nearly all low (wind, traffic), so one level for the whole column, as before, sat
	 *    far above the quiet of the pitches birds sing at, and a faint call up there never showed.
	 *  - That background is the pitch's usual loudness (its hiss, averaged), and nothing is drawn
	 *    until the sound stands well clear of it. Hiss flickers: from one moment to the next it is
	 *    now half, now twice its usual self. The background used to follow the sound down at once
	 *    and up only slowly, which left it at the bottom of that flicker, so most of the hiss stood
	 *    "above" it and was drawn: a haze of static over the whole picture on a still night, where
	 *    the old app's picture was black but for the call (its owner's two pictures of one Blue
	 *    Jay). Only what is drawn changed: nothing here is what BirdNET hears.
	 *  - Every part of a column's sound is looked at (two or more overlapping looks, averaged, and
	 *    evened a little with the pitches beside it): the hiss calms to a dim ground, and a short
	 *    chip can't fall between two looks.
	 *  - From there to 30 dB higher runs the whole range of colour, on a curve that gives the
	 *    quieter half most of the room: the body of a call shows, not only its peak.
	 *
	 * How it is drawn, and why so sparingly: the tape is kept off the page as a ring, in which each
	 * new column takes the oldest one's place, and the picture on the page is laid out from it at
	 * most once for each frame the screen shows. (The picture used to move itself one column to
	 * the left for every column that arrived, by copying the whole of itself: seventy times a
	 * second, and some four thousand times at once when it was drawn again from the half-minute
	 * that is kept, as it is on going to full screen. That was 13 to 54 GB through the graphics
	 * card in a second and a half, measured; a laptop short of memory had its whole screen flash,
	 * and go on flashing after the page was closed.) It is also made of no
	 * more pixels than there is sound to put in them.
	 */
	import { untrack } from 'svelte';
	import { cssColor, fft, hann, onThemeChange } from '$lib/dsp';

	let {
		height = 360,
		seconds = 25,
		maxHz = 10000,
		frozen = false,
		scale = true,
		onemptied
	}: {
		height?: number;
		seconds?: number;
		maxHz?: number;
		frozen?: boolean;
		/** The pitch marks (2 kHz, 4 kHz…) down the side: left out of a picture too small to want them. */
		scale?: boolean;
		/**
		 * Something was drawn on it and is gone: the picture has another size, or other colours.
		 * Whoever shows it has the sound, and draws it again (``reset`` and ``push``). It is said
		 * each time, whatever the reason: the page used to know of some, and a window made a
		 * little wider, or the device turning dark, left the last twenty seconds empty.
		 */
		onemptied?: () => void;
	} = $props();

	const SIZE = 1024;
	const LIFT = 6.5; // dB over a pitch's usual loudness before anything is drawn: its hiss flickers to under this
	const RANGE = 30; // dB from there to the brightest colour
	const CURVE = 0.85; // under 1: the quieter half of the range gets more of the colours
	const SETTLE = 5; // seconds for the background to take in a lasting change (a steady drone fades into it)
	const CAP = 3; // ...counting no moment as more than this many times the background, so a call can't lift it
	const WARM = 0.6; // seconds at the start over which the background is a plain average of what has been heard
	const QUIET = 4e-7; // the hiss of a microphone quieter than any there is: the background never goes below it
	const win = hann(SIZE);
	const re = new Float32Array(SIZE);
	const im = new Float32Array(SIZE);
	const tail = new Float32Array(SIZE);
	// The power at each pitch, added up over the looks taken during one column.
	const sum = new Float32Array(SIZE / 2);
	let looks = 0;
	let sinceLook = 0;
	let box: HTMLDivElement;
	let canvas: HTMLCanvasElement;
	let midStop: HTMLSpanElement;
	let hotStop: HTMLSpanElement;
	let width = $state(0);
	let dpr = 1;
	let lut: Uint8ClampedArray | null = null;
	let pending = 0;
	/** Columns of time that went by while the tape was held still, to be made up when it moves again. */
	let missed = 0;
	/** Whether there was sound standing over the background in each column now on the tape, oldest first. */
	let sounded = new Uint8Array(0);
	const SOUND = LIFT + 0.3 * RANGE; // dB over its background at which a pitch counts as sounding
	const SOUND_FROM = 900; // Hz: under this it is wind, traffic and footsteps
	const SOUND_BINS = 3; // pitches that must be sounding at once (one alone is a flicker of hiss)
	// The most pixels the picture is made of, however big the screen: past this it is stretched to
	// fit. A column is a seventieth of a second and a row a fraction of a pitch the sound was
	// measured at, so nothing heard is lost; a device short of memory gets half as many.
	const MOST = ((typeof navigator === 'undefined' ? undefined : (navigator as { deviceMemory?: number }).deviceMemory) ?? 8) <= 4 ? 1_100_000 : 2_200_000;
	const BATCH = 32; // columns worked out before they are handed to the tape together
	/** The tape itself, off the page: a ring of columns, the next one written over the oldest. */
	let ring: HTMLCanvasElement | null = null;
	/** How many columns the tape holds, and which of the ring's the next one is written to. */
	let cols = 0;
	let ringAt = 0;
	/** The columns worked out since the tape was last handed any, and how many they are. */
	let batch: ImageData | null = null;
	let batched = 0;
	/** The frame the picture on the page is next laid out in (0: none is waited for). */
	let frame = 0;
	let stale = false;
	/** Each pitch's own background: how loud it usually is (its power, not dB). */
	let ground: Float32Array | null = null;
	/** The column before this one, which what is drawn is evened with. */
	let last: Float32Array | null = null;
	/** How long the background has been learned for, in seconds. */
	let age = 0;
	/** Whether any sound has been drawn since the picture was last cleared. */
	let drawn = false;

	/** A colour as the browser writes one it has worked out ("rgb(…)", or "color(srgb …)" for a mix). */
	function rgb(color: string): [number, number, number] | null {
		const plain = color.match(/^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/);
		if (plain) return [Number(plain[1]), Number(plain[2]), Number(plain[3])];
		const mixed = color.match(/^color\(srgb\s+([\d.e+-]+)\s+([\d.e+-]+)\s+([\d.e+-]+)/);
		if (mixed) {
			const byte = (v: string) => Math.round(Math.min(1, Math.max(0, Number(v))) * 255);
			return [byte(mixed[1]), byte(mixed[2]), byte(mixed[3])];
		}
		return null;
	}

	/** 256 steps from the ground, through the colour of faint sound and the ink, to the loudest:
	 * each read from an element that wears it, so mixed colours work too. */
	function inkRamp(): Uint8ClampedArray {
		const style = getComputedStyle(box);
		const ground = rgb(style.backgroundColor) ?? cssColor(box, '--spec-bg');
		const ink = rgb(style.color) ?? cssColor(box, '--spec-ink');
		const mid = rgb(getComputedStyle(midStop).color) ?? ink.map((c, i) => ground[i] + (c - ground[i]) * 0.45);
		const hot = rgb(getComputedStyle(hotStop).color) ?? ink;
		const stops: [number, number[]][] = [
			[0, ground],
			[0.4, mid],
			[0.8, ink],
			[1, hot]
		];
		const steps = new Uint8ClampedArray(256 * 3);
		for (let i = 0; i < 256; i++) {
			const v = i / 255;
			const next = Math.max(
				1,
				stops.findIndex(([at]) => at >= v)
			);
			const [a, from] = stops[next - 1];
			const [b, to] = stops[next];
			const t = (v - a) / (b - a);
			for (let c = 0; c < 3; c++) steps[i * 3 + c] = from[c] + (to[c] - from[c]) * t;
		}
		return steps;
	}

	/** The picture's ground, as a colour to fill with. */
	const groundColor = () => `rgb(${lut![0]}, ${lut![1]}, ${lut![2]})`;

	/** An empty tape: the ring and the picture on the page, both the colour of the ground. */
	function paintBackground() {
		if (!canvas || !lut) return;
		for (const c of [ring, canvas]) {
			if (!c) continue;
			const ctx = c.getContext('2d')!;
			ctx.fillStyle = groundColor();
			ctx.fillRect(0, 0, c.width, c.height);
		}
		ringAt = batched = 0;
		stale = false;
	}

	function setup() {
		if (!canvas || !box || width === 0) return;
		// A pixel of the canvas for each of the screen's, up to two for one of the page's, and
		// fewer than that where the picture is so big that it would be more pixels than MOST.
		dpr = Math.min(2, window.devicePixelRatio || 1, Math.sqrt(MOST / (width * Math.max(1, height))));
		canvas.width = Math.round(width * dpr);
		canvas.height = Math.round(height * dpr);
		cols = Math.ceil(canvas.width / strip());
		ring ??= document.createElement('canvas');
		ring.width = cols * strip();
		ring.height = canvas.height;
		batch = null;
		sounded = new Uint8Array(cols);
		lut = inkRamp();
		paintBackground();
		emptied();
	}

	/** The picture has been cleared by something other than its owner, who is told if that lost anything. */
	function emptied() {
		if (!drawn) return;
		drawn = false;
		untrack(() => onemptied?.()); // (what its owner looks at to draw it again is nothing this waits for)
	}

	/** The columns worked out so far go onto the tape, each over the oldest one there. */
	function flush() {
		if (!batched || !batch || !ring) return;
		const ctx = ring.getContext('2d')!;
		const cw = strip();
		for (let done = 0; done < batched; ) {
			const n = Math.min(batched - done, cols - ringAt);
			// (Only these columns of the batch, set down so that the first of them lands on the ring's next.)
			ctx.putImageData(batch, (ringAt - done) * cw, 0, done * cw, 0, n * cw, batch.height);
			ringAt = (ringAt + n) % cols;
			done += n;
		}
		batched = 0;
	}

	/** The picture on the page, laid out from the tape: its oldest column at the left, the newest at the right. */
	function paint() {
		frame = 0;
		if (!stale || !canvas || !ring) return;
		stale = false;
		flush();
		const ctx = canvas.getContext('2d')!;
		const cw = strip();
		const tall = canvas.height;
		const older = (cols - ringAt) * cw; // from the ring's next column (its oldest) to its end
		const left = canvas.width - cols * cw; // (what a last, part-column leaves over is off the left edge)
		if (older) ctx.drawImage(ring, ringAt * cw, 0, older, tall, left, 0, older, tall);
		if (ringAt) ctx.drawImage(ring, 0, 0, ringAt * cw, tall, left + older, 0, ringAt * cw, tall);
	}

	/** The tape has changed: the picture is laid out again in the next frame, once however much has. */
	function wake() {
		stale = true;
		if (!frame) frame = requestAnimationFrame(paint);
	}

	/** How wide a column of the tape is, in the canvas's own pixels. */
	const strip = () => Math.max(1, Math.round(dpr));

	/**
	 * How much sound goes into one column, so that the whole picture is ``seconds`` long whatever
	 * the screen. (It was worked out from the picture's width as the page measures it, while a
	 * column is a whole number of the screen's own pixels: on a screen set to 125% the tape ran a
	 * fifth slow, and a bird's name stood seconds to the left of the call it was given for.)
	 */
	const perColumn = (rate: number) => Math.max(32, (rate * seconds * strip()) / canvas.width);

	/**
	 * Where there is sound between two places on the tape (in the page's pixels from its left):
	 * from the first column with something standing over the background to the last, or null if
	 * there is none. A bird is named for three seconds of sound; this says where in them it is.
	 */
	export function sounding(from: number, to: number): [number, number] | null {
		if (!canvas || !sounded.length || width === 0) return null;
		const each = (strip() * width) / canvas.width; // a column, in the page's pixels
		// (The newest column is the last, at the right edge, whatever is left over at the left.)
		const at = (x: number) => sounded.length - Math.ceil((width - x) / each);
		const first = Math.max(0, at(from));
		const last = Math.min(sounded.length - 1, at(to));
		let a = first;
		while (a <= last && !sounded[a]) a++;
		if (a > last) return null;
		let b = last;
		while (!sounded[b]) b--;
		const x = (col: number) => width - (sounded.length - col) * each;
		return [x(a), x(b) + each];
	}

	/** Clear the tape, for example after reconnecting. */
	export function reset() {
		tail.fill(0);
		sum.fill(0);
		looks = sinceLook = 0;
		pending = missed = 0;
		ground = last = null;
		age = 0;
		drawn = false;
		sounded.fill(0);
		paintBackground();
	}

	/**
	 * Feed newly arrived samples; the tape scrolls one pixel column per slice of time. With
	 * ``again`` they are ones it has shown before, for a picture held still that has to be drawn
	 * again: those are drawn though it is held.
	 */
	export function push(samples: Float32Array, rate: number, again = false) {
		const held = frozen && !again;
		// Browsers hold back ResizeObserver in background tabs; measure directly so the tape
		// is full when the tab comes forward.
		if (width === 0 && box) {
			width = Math.round(box.getBoundingClientRect().width);
			setup();
		}
		if (!canvas || !lut || width === 0) return;
		const hop = perColumn(rate);
		// A look at the sound at least twice in a column, and often enough that none of it is passed
		// over where a column is a long stretch of time (a narrow picture).
		const stride = Math.ceil(hop / Math.min(8, Math.max(2, Math.ceil(hop / (SIZE / 2)))));
		let i = 0;
		while (i < samples.length) {
			const take = Math.min(Math.max(1, Math.ceil(hop - pending)), stride - sinceLook, samples.length - i, SIZE);
			tail.copyWithin(0, take);
			tail.set(samples.subarray(i, i + take), SIZE - take);
			pending += take;
			sinceLook += take;
			i += take;
			if (sinceLook >= stride || pending >= hop) {
				sinceLook = 0;
				if (!held) look();
			}
			if (pending >= hop) {
				// (What is over is kept, so a column that isn't a whole number of samples loses no time.)
				pending -= hop;
				if (held) missed++;
				else column(rate, hop);
			}
		}
	}

	/** One look at the newest sound: how much there is at each pitch, added to the column's sum. */
	function look() {
		for (let k = 0; k < SIZE; k++) {
			re[k] = tail[k] * win[k];
			im[k] = 0;
		}
		fft(re, im);
		for (let b = 0; b < SIZE / 2; b++) sum[b] += re[b] * re[b] + im[b] * im[b];
		looks++;
	}

	/**
	 * The tape was held still for ``n`` columns of time: it moves on by as many, with nothing drawn
	 * in them, so that what is on it keeps its place in time (and a bird's mark its place over it).
	 */
	function skip(n: number) {
		if (!ring) return;
		flush();
		const ctx = ring.getContext('2d')!;
		const cw = strip();
		ctx.fillStyle = groundColor();
		for (let left = Math.min(cols, n); left > 0; ) {
			const now = Math.min(left, cols - ringAt);
			ctx.fillRect(ringAt * cw, 0, now * cw, ring.height);
			ringAt = (ringAt + now) % cols;
			left -= now;
		}
		sounded.copyWithin(0, Math.min(sounded.length, n));
		sounded.fill(0, Math.max(0, sounded.length - n));
		wake();
	}

	function column(rate: number, hop: number) {
		if (missed) {
			skip(missed);
			missed = 0;
		}
		if (!looks || !ring) return;
		drawn = true;
		const bins = Math.min(SIZE / 2, Math.ceil((maxHz / rate) * SIZE));
		// The looks averaged, each pitch evened a little with the two beside it.
		const power = new Float32Array(bins);
		for (let b = 0; b < bins; b++) {
			const below = sum[Math.max(0, b - 1)];
			const above = sum[Math.min(SIZE / 2 - 1, b + 1)];
			power[b] = (0.25 * below + 0.5 * sum[b] + 0.25 * above) / looks;
		}
		sum.fill(0);
		looks = 0;
		// Each pitch's background is its usual loudness: an average that takes in a lasting change
		// over a few seconds, and counts no single moment as much louder than itself, so a call
		// stands over it for as long as a call lasts and a steady drone fades into it.
		const step = hop / rate;
		age += step;
		if (!ground || ground.length !== bins) {
			ground = Float32Array.from(power, (v) => Math.max(v, QUIET));
			last = null;
			age = step;
		} else {
			const follow = Math.max(1 - Math.exp(-step / SETTLE), age < WARM ? step / age : 0);
			for (let b = 0; b < bins; b++) {
				ground[b] = Math.max(QUIET, ground[b] + follow * (Math.min(power[b], CAP * ground[b]) - ground[b]));
			}
		}
		// How far over its background each pitch stands, in dB: this column evened with the one
		// before it (a seventieth of a second, at most a few), which halves the flicker of hiss.
		const db = new Float32Array(bins);
		for (let b = 0; b < bins; b++) {
			const shown = last && last.length === bins ? 0.5 * (power[b] + last[b]) : power[b];
			db[b] = 10 * Math.log10((shown + 1e-12) / ground[b]);
		}
		last = power;
		// Whether anything sounded in it: a few pitches at once well over their background.
		let loud = 0;
		for (let b = Math.ceil((SOUND_FROM / rate) * SIZE); b < bins && loud < SOUND_BINS; b++) if (db[b] >= SOUND) loud++;
		sounded.copyWithin(0, 1);
		sounded[sounded.length - 1] = loud >= SOUND_BINS ? 1 : 0;
		// The column's pixels, written beside the others that wait to go onto the tape.
		const rows = ring.height;
		const cw = strip();
		if (!rows) return;
		if (!batch || batch.height !== rows || batch.width !== BATCH * cw) batch = new ImageData(BATCH * cw, rows);
		const data = batch.data;
		const line = batch.width * 4;
		const from = batched * cw * 4;
		for (let row = 0; row < rows; row++) {
			const pos = rows > 1 ? ((rows - 1 - row) / (rows - 1)) * (bins - 1) : 0;
			const lo = Math.floor(pos);
			const hi = Math.min(bins - 1, lo + 1);
			const over = db[lo] + (db[hi] - db[lo]) * (pos - lo);
			const level = Math.pow(Math.min(1, Math.max(0, (over - LIFT) / RANGE)), CURVE);
			const c = Math.round(level * 255) * 3;
			for (let x = 0; x < cw; x++) {
				const o = row * line + from + x * 4;
				data[o] = lut![c];
				data[o + 1] = lut![c + 1];
				data[o + 2] = lut![c + 2];
				data[o + 3] = 255;
			}
		}
		if (++batched === BATCH) flush();
		wake();
	}

	$effect(() => {
		const resize = new ResizeObserver(([entry]) => {
			const w = Math.round(entry.contentRect.width);
			if (w !== width) {
				width = w;
				setup();
			}
		});
		resize.observe(box);
		const off = onThemeChange(() => {
			lut = inkRamp();
			paintBackground();
			emptied();
		});
		return () => {
			resize.disconnect();
			off();
			cancelAnimationFrame(frame);
			frame = 0;
		};
	});

	// A new height (full screen, or back): the canvas is made again at that size.
	$effect(() => {
		void height;
		setup();
	});

	const ticks = $derived(scale ? [2, 4, 6, 8].filter((k) => k * 1000 < maxHz) : []);
</script>

<div class="tape" bind:this={box} style:height="{height}px">
	<canvas bind:this={canvas} aria-hidden="true"></canvas>
	<!-- (Nothing to see: each wears one of the picture's colours, for the picture to read.) -->
	<span class="stop mid" bind:this={midStop} aria-hidden="true"></span>
	<span class="stop hot" bind:this={hotStop} aria-hidden="true"></span>
	{#each ticks as k (k)}
		<span class="tick" aria-hidden="true" style:bottom="{(k * 1000 * height) / maxHz}px"><span>{k} kHz</span></span>
	{/each}
</div>

<style>
	.tape {
		position: relative;
		width: 100%;
		overflow: hidden;
		background: var(--spec-bg);
		/* (Read by the picture as its ink; the marks have their own colour.) */
		color: var(--spec-ink);
	}
	canvas {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
	}
	.stop {
		position: absolute;
		width: 0;
		height: 0;
		visibility: hidden;
	}
	/* Faint sound and the loudest: colours of their own where the panel gives them, and otherwise
	   part of the way to the ink, and the ink. */
	.stop.mid {
		color: var(--spec-mid, color-mix(in oklab, var(--spec-bg) 55%, var(--spec-ink)));
	}
	.stop.hot {
		color: var(--spec-hot, var(--spec-ink));
	}
	/* A pitch mark: a faint line across the picture, with its name sitting on it at the left. */
	.tick {
		position: absolute;
		left: 0;
		right: 0;
		height: 0;
		border-top: 1px solid color-mix(in srgb, var(--tape-mark, var(--ink-3)) 16%, transparent);
		pointer-events: none;
	}
	.tick span {
		position: absolute;
		left: 12px;
		bottom: 4px;
		font-size: 11.5px;
		font-weight: 500;
		line-height: 1;
		font-variant-numeric: tabular-nums;
		color: var(--tape-mark, var(--ink-3));
	}
</style>
