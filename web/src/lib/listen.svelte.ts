/**
 * Listening in, from anywhere in the app. A small button in the menu plays the microphone's sound
 * and pauses it, whatever page is showing (components/ListenToggle.svelte); the Live page shows the
 * sound as it arrives and has a Listen button of its own. The sound starts when one of them is
 * pressed, never because a page opened. Once playing, it carries on from page to page, and
 * through a page loaded afresh where the browser allows that.
 *
 * One connection to the station serves both: it stays open while the Live page is showing or the
 * sound is playing, and closes when neither needs it. The last half-minute is remembered, so
 * coming back to the Live page finds its tape already drawn.
 *
 * Someone who has the pitch lowered hears a second connection, which the station lowers before
 * sending; the tape goes on showing the sound as it is.
 */

import { api, type LiveInfo } from './api';
import { LivePlayer, LiveStream, levelDb, type StreamState } from './liveaudio';

/** How much sound the Live page's tape shows, and so how much is kept to redraw it. */
export const TAPE_SECONDS = 25;

// That the sound was playing is remembered for as long as this tab is open, so a page loaded
// afresh (a reload, an address typed) can carry on with it.
const PLAYING_KEY = 'wrennie.listening';
function remember(playing: boolean) {
	try {
		if (playing) sessionStorage.setItem(PLAYING_KEY, '1');
		else sessionStorage.removeItem(PLAYING_KEY);
	} catch {
		/* no storage here: the sound lasts as long as the page */
	}
}
function remembered(): boolean {
	try {
		return sessionStorage.getItem(PLAYING_KEY) === '1';
	} catch {
		return false;
	}
}

type Tap = (samples: Float32Array, rate: number) => void;

class Listen {
	/** The microphone stream: connecting, live, unavailable (see ``info.reason``), error or closed. */
	state = $state<StreamState>('closed');
	info = $state<LiveInfo | null>(null);
	/** Whether the sound is playing on this device. */
	playing = $state(false);
	volume = $state(0.9);
	/** Softens rumble below 1.2 kHz in what you hear. */
	focus = $state(true);
	/** Loudness of the microphone, dB relative to full scale. */
	level = $state(-90);
	/** Which of the station's microphones is heard and shown: its place in ``info.sources``. */
	source = $state(0);
	/** Evens out loud and quiet in what you hear. */
	even = $state(false);
	/** Semitones lower, for ears that have lost the high notes (0: as it is). */
	pitch = $state(0);

	#stream: LiveStream | null = null;
	/** The sound as it is heard when the pitch is lowered (the tape keeps the first connection). */
	#lowered: LiveStream | null = null;
	#player: LivePlayer | null = null;
	#taps = new Set<Tap>();
	#resets = new Set<() => void>();
	#kept: Float32Array[] = [];
	#keptSamples = 0;
	#retry: ReturnType<typeof setTimeout> | null = null;
	#wanted = false;
	#looking: Promise<void> | null = null;
	#lookAgain: ReturnType<typeof setTimeout> | null = null;

	/** Whether there is a microphone for this person to hear: the button that plays it is offered only then. */
	get offered(): boolean {
		return !!this.info?.available;
	}

	/**
	 * Ask whether the station shares its microphone, without listening to it (the app asks as it
	 * opens, and now and then: Settings may have turned it on or off). A station still starting
	 * is asked again shortly.
	 */
	look(): Promise<void> {
		if (this.#lookAgain) clearTimeout(this.#lookAgain);
		this.#lookAgain = null;
		this.#looking ??= api
			.live()
			.then(
				(info) => {
					this.info = info;
					if (info.reason === 'starting') this.#lookAgain = setTimeout(() => void this.look(), 5000);
					// The microphone has been kept back since the sound began: nothing goes on claiming to play it.
					else if (!info.available && this.playing) this.stop();
				},
				() => {} // not answering: the app says so itself, and asks again when it does
			)
			.finally(() => (this.#looking = null));
		return this.#looking;
	}

	/**
	 * The page was loaded afresh while the sound was playing (a reload, an address typed): carry
	 * on with it. Browsers let a page start sound without a click when it was opened from a page
	 * of the same site that had one; where this one doesn't, the button is there to press.
	 */
	async resume(): Promise<void> {
		if (!remembered()) return;
		await this.look();
		if (this.offered && !this.#player) {
			const player = this.#make();
			// (A browser that wants a click first never says no: it only never says yes.)
			if ((await player.start()) && !this.#player) this.#adopt(player);
			else player.close();
		}
		if (!this.playing) remember(false);
	}

	get rate(): number {
		return this.#stream?.rate ?? 0;
	}

	/** UTC milliseconds of the newest sound received (now, before any has). */
	get headUtc(): number {
		return this.#stream?.rate ? this.#stream.headUtc : Date.now();
	}

	/**
	 * Hand every block of sound to ``tap`` (the Live page's tape) until the returned function is
	 * called; ``reset`` is called when the connection starts over. What was heard in the last
	 * half-minute arrives first.
	 */
	watch(tap: Tap, reset: () => void): () => void {
		this.#taps.add(tap);
		this.#resets.add(reset);
		if (this.rate) for (const chunk of this.#kept) tap(chunk, this.rate);
		this.#want();
		return () => {
			this.#taps.delete(tap);
			this.#resets.delete(reset);
			this.#release();
		};
	}

	/** Start playing on this device. Call from a tap or a click: browsers only start sound then. */
	async play(): Promise<void> {
		if (this.#player || this.state === 'unavailable') return; // (no microphone to hear: nothing to play)
		const player = this.#make();
		this.#adopt(player);
		if (!(await player.start()) && this.#player === player) this.stop();
	}

	#make(): LivePlayer {
		// (Made before the stream has said its rate, a player assumes the usual one; each block of
		// sound is then played at the rate it really has.)
		const player = new LivePlayer(this.rate || 48000);
		player.volume = this.volume;
		player.focus = this.focus;
		player.even = this.even;
		return player;
	}

	#adopt(player: LivePlayer) {
		this.#player = player;
		this.playing = true;
		remember(true);
		this.#want();
		this.#hearLowered();
	}

	stop(): void {
		this.#hearAsItIs();
		this.#player?.close();
		this.#player = null;
		this.playing = false;
		remember(false);
		this.#release();
	}

	async toggle(): Promise<void> {
		if (this.playing) this.stop();
		else await this.play();
	}

	setVolume(v: number) {
		this.volume = v;
		if (this.#player) this.#player.volume = v;
	}

	setFocus(on: boolean) {
		this.focus = on;
		if (this.#player) this.#player.focus = on;
	}

	setEven(on: boolean) {
		this.even = on;
		if (this.#player) this.#player.even = on;
	}

	/** Lower what is heard by this many semitones (0 or negative). The tape is left as it is. */
	setPitch(semitones: number) {
		if (semitones === this.pitch) return;
		this.pitch = semitones;
		this.#hearAsItIs();
		if (this.playing) this.#hearLowered();
	}

	/** Listen to (and show) another of the station's microphones. */
	setSource(index: number) {
		if (index === this.source) return;
		this.source = index;
		const before = this.#stream;
		this.#stream = null; // so that closing it isn't taken for the station going away
		before?.close();
		this.#hearAsItIs();
		this.#kept = [];
		this.#keptSamples = 0;
		this.level = -90;
		for (const reset of this.#resets) reset();
		if (this.#wanted) {
			this.state = 'connecting';
			this.#open();
		}
		if (this.playing) this.#hearLowered();
	}

	/** What was heard in the last half-minute, as it is kept now: for a picture held still, which
	 * may have to be drawn again long after that sound has gone. */
	kept(): Float32Array[] {
		return [...this.#kept];
	}

	/** Hand what was heard in the last half-minute to ``tap`` again (the tape was cleared to redraw it). */
	replay(tap: Tap) {
		if (this.rate) for (const chunk of this.#kept) tap(chunk, this.rate);
	}

	#hearLowered() {
		if (!this.pitch || this.#lowered) return;
		const stream: LiveStream = new LiveStream(
			(samples) => {
				if (this.#lowered === stream) this.#player?.push(samples, stream.rate);
			},
			(state) => {
				// The station had no microphone just then (it is being started again): asked for anew.
				if (state !== 'unavailable' || this.#lowered !== stream) return;
				this.#lowered = null;
				setTimeout(() => {
					if (this.playing) this.#hearLowered();
				}, 2000);
			},
			this.source,
			0,
			this.pitch
		);
		this.#lowered = stream;
		stream.open();
	}

	#hearAsItIs() {
		const lowered = this.#lowered;
		this.#lowered = null;
		lowered?.close();
	}

	/** Signed out: nothing keeps playing. */
	shutDown() {
		if (this.#lookAgain) clearTimeout(this.#lookAgain);
		this.#lookAgain = null;
		this.stop();
		this.#taps.clear();
		this.#resets.clear();
		this.#release();
		this.source = 0;
		this.info = null; // whoever signs in next is asked about afresh
	}

	#want() {
		if (this.#wanted) return;
		this.#wanted = true;
		this.#check();
	}

	/** Close the connection once neither the Live page nor a listener needs it. */
	#release() {
		if (this.#taps.size || this.playing) return;
		this.#wanted = false;
		if (this.#retry) clearTimeout(this.#retry);
		this.#retry = null;
		this.#stream?.close();
		this.#stream = null;
		this.#kept = [];
		this.#keptSamples = 0;
		this.state = 'closed';
		this.level = -90;
	}

	/** Ask whether the station shares its microphone, and connect when it does. */
	#check() {
		api.live().then(
			(info) => {
				if (!this.#wanted) return;
				this.info = info;
				// The microphone chosen before may be gone (it was turned off in Settings): back to the first.
				if (this.source >= info.sources.length) this.source = 0;
				if (info.available) this.#open();
				else {
					this.state = 'unavailable';
					if (info.reason === 'starting') this.#retry = setTimeout(() => this.#check(), 5000);
					else {
						// No microphone to hear: nothing claims to be playing it.
						if (this.playing) this.stop();
					}
				}
			},
			() => {
				if (!this.#wanted) return;
				this.state = 'error';
				this.#retry = setTimeout(() => this.#check(), 5000);
			}
		);
	}

	#open() {
		if (this.#stream) return;
		const stream = new LiveStream(
			(samples, catchUp) => {
				if (this.#stream !== stream) return;
				this.#keep(samples, stream.rate);
				for (const tap of this.#taps) tap(samples, stream.rate);
				if (catchUp) return; // the recent past fills the tape but is never played
				if (!this.#lowered) this.#player?.push(samples, stream.rate);
				const db = levelDb(samples);
				this.level = Math.max(this.level * 0.8 + db * 0.2, db - 12);
			},
			(state) => {
				if (this.#stream !== stream) return;
				this.state = state;
				if (state === 'live') {
					this.#kept = [];
					this.#keptSamples = 0;
					for (const reset of this.#resets) reset();
				}
				// The station had no microphone to send just then: its microphones are being started
				// again (Station → Restart listening, or a setting saved), or were turned off. The
				// stream has given up; the station is asked again until it has one, so the picture
				// and the listening pick up by themselves. (They used to stay stopped until the
				// page was loaded again, which looked broken.)
				if (state === 'unavailable') {
					this.#stream = null;
					// (Until the station has answered, the likeliest reason is said: it is starting.)
					if (this.info?.available) this.info = { ...this.info, available: false, reason: 'starting', sources: [] };
					if (this.#retry) clearTimeout(this.#retry);
					this.#retry = setTimeout(() => this.#check(), 2000);
				}
			},
			this.source,
			TAPE_SECONDS
		);
		this.#stream = stream;
		stream.open();
	}

	#keep(samples: Float32Array, rate: number) {
		this.#kept.push(samples);
		this.#keptSamples += samples.length;
		const most = TAPE_SECONDS * rate;
		while (this.#kept.length > 1 && this.#keptSamples - this.#kept[0].length >= most) {
			this.#keptSamples -= this.#kept[0].length;
			this.#kept.shift();
		}
	}
}

export const listen = new Listen();
