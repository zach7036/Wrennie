/**
 * Listening in: the station streams its microphone as raw 16-bit PCM over a plain HTTP
 * response (/api/v2/live/audio). LiveStream reads it and hands out float samples with
 * their exact time; LivePlayer plays them on this device, with a volume control, an
 * optional "birdsong focus" high-pass and a way to even out loud and quiet, all of which only
 * affect what you hear. Asked for a lower pitch, the station lowers it before sending: that
 * works in any browser, over plain HTTP too.
 */

/** With no sound for this long the connection is taken for dead, and made again: the station went
 * without a word (it lost its power, the Wi-Fi changed), or this device has just woken. */
const SILENT_MS = 5000;

export type StreamState = 'connecting' | 'live' | 'unavailable' | 'error' | 'closed';

export class LiveStream {
	rate = 0;
	/** UTC milliseconds of the first sample of the current connection. */
	startUtc = 0;
	/** Samples received on the current connection. */
	received = 0;
	/** How many samples at the start of the connection are catch-up from the recent past. */
	private preroll = 0;
	private abort: AbortController | null = null;
	private closed = false;
	/** How long to wait before the next try: longer each time, and short again once sound arrives. */
	private wait = 1000;

	constructor(
		private onSamples: (samples: Float32Array, catchUp: boolean) => void,
		private onState: (state: StreamState, detail?: string) => void,
		private source = 0,
		private prerollSeconds = 0.5,
		/** Semitones lower (0 or negative): the station lowers the pitch before sending. */
		private pitch = 0
	) {}

	/** UTC milliseconds of the newest sample received. */
	get headUtc(): number {
		return this.rate ? this.startUtc + (this.received / this.rate) * 1000 : 0;
	}

	async open(): Promise<void> {
		this.closed = false;
		this.wait = 1000;
		while (!this.closed) {
			this.onState('connecting');
			try {
				await this.read();
			} catch (e) {
				if (this.closed) return;
				if (e instanceof Unavailable) {
					this.onState('unavailable', e.message);
					return;
				}
				this.onState('error', e instanceof Error ? e.message : String(e));
			}
			if (this.closed) return;
			await new Promise((r) => setTimeout(r, this.wait));
			this.wait = Math.min(15000, this.wait * 2);
		}
	}

	close(): void {
		this.closed = true;
		this.abort?.abort();
		this.onState('closed');
	}

	private async read(): Promise<void> {
		const abort = (this.abort = new AbortController());
		let heard = Date.now();
		const watch = setInterval(() => {
			if (Date.now() - heard > SILENT_MS) abort.abort(new Error('No sound arrived'));
		}, 1000);
		try {
			await this.take(() => (heard = Date.now()));
		} finally {
			clearInterval(watch);
		}
	}

	private async take(alive: () => void): Promise<void> {
		const lowered = this.pitch ? `&pitch=${this.pitch}` : '';
		const res = await fetch(`/api/v2/live/audio?source=${this.source}&preroll=${this.prerollSeconds}${lowered}`, {
			signal: this.abort!.signal,
			cache: 'no-store'
		});
		if (res.status === 404) throw new Unavailable('Live audio is not available');
		if (!res.ok || !res.body) throw new Error(`The station answered ${res.status}`);
		this.rate = Number(res.headers.get('X-Sample-Rate')) || 48000;
		this.startUtc = Number(res.headers.get('X-Start-Utc-Ms')) || Date.now();
		this.received = 0;
		this.preroll = Number(res.headers.get('X-Preroll-Samples')) || 0;
		this.onState('live');
		const reader = res.body.getReader();
		let carry: number | null = null; // a byte left over when a chunk splits a sample
		for (;;) {
			const { value, done } = await reader.read();
			if (done) throw new Error('The stream ended');
			alive();
			let bytes = value;
			if (carry !== null) {
				const joined = new Uint8Array(bytes.length + 1);
				joined[0] = carry;
				joined.set(bytes, 1);
				bytes = joined;
				carry = null;
			}
			if (bytes.length % 2) {
				carry = bytes[bytes.length - 1];
				bytes = bytes.subarray(0, bytes.length - 1);
			}
			const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
			const out = new Float32Array(bytes.length / 2);
			for (let i = 0; i < out.length; i++) out[i] = view.getInt16(i * 2, true) / 32768;
			const catchUp = Math.max(0, Math.min(out.length, this.preroll - this.received));
			this.received += out.length;
			if (catchUp) this.onSamples(out.subarray(0, catchUp), true);
			if (catchUp < out.length) {
				this.wait = 1000; // sound as it is made: the connection works
				this.onSamples(out.subarray(catchUp), false);
			}
		}
	}
}

class Unavailable extends Error {}

export class LivePlayer {
	private ctx: AudioContext;
	private gain: GainNode;
	private filter: BiquadFilterNode;
	private leveller: DynamicsCompressorNode;
	private next = 0;

	constructor(private rate: number) {
		try {
			this.ctx = new AudioContext({ sampleRate: rate, latencyHint: 'interactive' });
		} catch {
			this.ctx = new AudioContext({ latencyHint: 'interactive' });
		}
		this.filter = this.ctx.createBiquadFilter();
		this.filter.type = 'highpass';
		this.filter.frequency.value = 20;
		this.leveller = this.ctx.createDynamicsCompressor();
		this.even = false;
		this.gain = this.ctx.createGain();
		this.filter.connect(this.leveller).connect(this.gain).connect(this.ctx.destination);
	}

	/**
	 * Wake the sound. True once it is running; false where the browser won't start sound without a
	 * tap or a click of its own (it never says no, it only never says yes: so this stops waiting).
	 */
	async start(): Promise<boolean> {
		if (this.ctx.state === 'running') return true;
		const woken = this.ctx.resume().then(
			() => this.ctx.state === 'running',
			() => false
		);
		const waited = new Promise<boolean>((done) => setTimeout(() => done(this.ctx.state === 'running'), 900));
		return Promise.race([woken, waited]);
	}

	/** Play a block of sound (at ``rate``, when the stream's turned out not to be the one first assumed). */
	push(samples: Float32Array, rate = this.rate): void {
		if (this.ctx.state !== 'running' || !samples.length) return;
		const buffer = this.ctx.createBuffer(1, samples.length, rate || this.rate);
		buffer.copyToChannel(samples as Float32Array<ArrayBuffer>, 0);
		const node = this.ctx.createBufferSource();
		node.buffer = buffer;
		node.connect(this.filter);
		const now = this.ctx.currentTime;
		// Keep a small cushion; if we drift more than a second behind, jump back to near-live.
		if (this.next < now + 0.05 || this.next > now + 1.2) this.next = now + 0.15;
		node.start(this.next);
		this.next += buffer.duration;
	}

	set volume(v: number) {
		this.gain.gain.setTargetAtTime(v, this.ctx.currentTime, 0.05);
	}

	/**
	 * Evens out loud and quiet in what you hear: a faint, far-off song comes up, and a jay at the
	 * feeder is held down. Off, the sound passes through untouched.
	 */
	set even(on: boolean) {
		const t = this.ctx.currentTime;
		this.leveller.threshold.setValueAtTime(on ? -50 : 0, t);
		this.leveller.knee.setValueAtTime(on ? 40 : 0, t);
		this.leveller.ratio.setValueAtTime(on ? 12 : 1, t);
		this.leveller.attack.setValueAtTime(on ? 0 : 0.003, t);
		this.leveller.release.setValueAtTime(0.25, t);
	}

	/** Softens rumble below 1.2 kHz in what you hear. Detection always gets the full signal. */
	set focus(on: boolean) {
		this.filter.frequency.setTargetAtTime(on ? 1200 : 20, this.ctx.currentTime, 0.05);
	}

	close(): void {
		this.ctx.close().catch(() => {});
	}
}

/** Loudness of a block of samples in dB relative to full scale. */
export function levelDb(samples: Float32Array): number {
	let sum = 0;
	for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
	return 10 * Math.log10(sum / Math.max(1, samples.length) + 1e-12);
}
