/** Small signal helpers shared by the recording spectrograms and the live tape. */

/** In-place radix-2 FFT. ``re`` and ``im`` must have the same power-of-two length. */
export function fft(re: Float32Array, im: Float32Array) {
	const n = re.length;
	for (let i = 1, j = 0; i < n; i++) {
		let bit = n >> 1;
		for (; j & bit; bit >>= 1) j ^= bit;
		j ^= bit;
		if (i < j) {
			[re[i], re[j]] = [re[j], re[i]];
			[im[i], im[j]] = [im[j], im[i]];
		}
	}
	for (let len = 2; len <= n; len <<= 1) {
		const ang = (-2 * Math.PI) / len;
		const wr = Math.cos(ang);
		const wi = Math.sin(ang);
		for (let i = 0; i < n; i += len) {
			let cr = 1;
			let ci = 0;
			for (let k = 0; k < len / 2; k++) {
				const a = i + k;
				const b = a + len / 2;
				const tr = re[b] * cr - im[b] * ci;
				const ti = re[b] * ci + im[b] * cr;
				re[b] = re[a] - tr;
				im[b] = im[a] - ti;
				re[a] += tr;
				im[a] += ti;
				const ncr = cr * wr - ci * wi;
				ci = cr * wi + ci * wr;
				cr = ncr;
			}
		}
	}
}

/** A Hann window of ``size`` points. */
export const hann = (size: number) => new Float32Array(size).map((_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (size - 1)));

/** A CSS color (including custom properties and oklch) resolved to RGB through a 1x1 canvas. */
export function cssColor(el: Element, name: string): [number, number, number] {
	const probe = document.createElement('canvas');
	probe.width = probe.height = 1;
	const ctx = probe.getContext('2d')!;
	ctx.fillStyle = getComputedStyle(el).getPropertyValue(name).trim() || '#000';
	ctx.fillRect(0, 0, 1, 1);
	const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
	return [r, g, b];
}

/** 256 RGB steps from the spectrogram paper color to its ink, for fast pixel painting. */
export function inkRamp(el: Element): Uint8ClampedArray {
	const [br, bg, bb] = cssColor(el, '--spec-bg');
	const [ir, ig, ib] = cssColor(el, '--spec-ink');
	const lut = new Uint8ClampedArray(256 * 3);
	for (let i = 0; i < 256; i++) {
		const v = i / 255;
		lut[i * 3] = br + (ir - br) * v;
		lut[i * 3 + 1] = bg + (ig - bg) * v;
		lut[i * 3 + 2] = bb + (ib - bb) * v;
	}
	return lut;
}

/** Calls ``fn`` whenever the app's light/dark theme changes. Returns a cleanup function. */
export function onThemeChange(fn: () => void): () => void {
	const media = window.matchMedia('(prefers-color-scheme: dark)');
	const observer = new MutationObserver(fn);
	observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
	media.addEventListener('change', fn);
	return () => {
		observer.disconnect();
		media.removeEventListener('change', fn);
	};
}
