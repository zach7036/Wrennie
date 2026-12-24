/**
 * The player at the foot of the app: one recording, played from any row or card with a play
 * button, that goes on playing as you move from page to page. The bar itself (and the recording's
 * picture, which you can click to jump about in it) is components/PlayerBar.svelte; this is what
 * the rest of the app talks to.
 *
 * It plays one thing at a time. Asking for a recording pauses the microphone's live sound, and
 * the other way round, so two sounds never run over each other.
 */

import { wakeAudio } from '$components/Spectrogram.svelte';
import { api } from './api';
import { listen } from './listen.svelte';

export interface Playing {
	/** The recording's address. */
	src: string;
	/** What it is: the bird's name. */
	title: string;
	/** A line under the name: when it was heard. */
	sub?: string;
	/** The bird's scientific name, for its photo. */
	sci?: string | null;
	/** The detection it belongs to, for a link to its page. */
	detection?: number | null;
}

class NowPlaying {
	clip = $state<Playing | null>(null);
	/** Whether the recording is sounding now (kept by the bar). */
	playing = $state(false);
	/** Counts up each time a recording is asked for: the bar starts it. */
	asked = $state(0);
	/** How far through the recording the bar is, from 0 to 1, and how long it lasts in seconds
	 * (kept by the bar, for a page that shows the playing recording itself). */
	progress = $state(0);
	duration = $state(0);
	/**
	 * A recording that the page in front shows the controls of itself (the Journal's picked visit):
	 * while it is the one in the bar, the bar stays out of sight and only plays. The page that sets
	 * it takes it back when it goes.
	 */
	hosted = $state<string | null>(null);

	/** Play this recording from its start, in the bar. */
	play(clip: Playing) {
		// Woken while the click that asked is still fresh, so the browser lets it sound once fetched.
		wakeAudio();
		if (listen.playing) listen.stop();
		this.clip = clip;
		this.asked += 1;
	}

	/** A play button's press: play this recording, or stop it if it is the one playing. */
	toggle(clip: Playing) {
		if (this.is(clip.src)) this.close();
		else this.play(clip);
	}

	/** Whether this recording is the one sounding now (so its button shows "pause"). */
	is(src: string | null | undefined): boolean {
		return !!src && this.playing && this.clip?.src === src;
	}

	/** A detection is this bird now (someone said so, or took it back): the player says the same. */
	named(detection: number, bird: { common_name: string; sci_name: string }) {
		const clip = this.clip;
		if (!clip || clip.detection !== detection) return;
		if (clip.title === bird.common_name && clip.sci === bird.sci_name) return;
		this.clip = { ...clip, title: bird.common_name, sci: bird.sci_name };
	}

	/** Answers were given or taken back: ask the station which bird the recording in the bar is now. */
	async check() {
		const at = this.clip?.detection;
		if (at == null) return;
		try {
			this.named(at, (await api.detection(at)).event);
		} catch {
			/* deleted, or the station isn't answering: it keeps the name it had */
		}
	}

	/** Put the player away. */
	close() {
		this.clip = null;
		this.playing = false;
	}
}

export const nowPlaying = new NowPlaying();
