<script lang="ts">
	/**
	 * A recording to compare with by ear, beside the one being asked about: whose it is and what
	 * it is, a small picture of its sound (click it to play from there) and a play button. It plays
	 * here, in its card, and not in the player at the foot of the app, which would cover the answers
	 * in a low window.
	 */
	import BirdArt from './BirdArt.svelte';
	import Icon from './Icon.svelte';
	import Spectrogram from './Spectrogram.svelte';

	let {
		sci,
		title,
		note,
		src,
		label,
		rate = 1,
		loop = false,
		height = 30
	}: {
		/** The bird, for its photo. */
		sci: string;
		/** Whose recording it is: the bird's name. */
		title: string;
		/** A line under it: what the recording is to the question, and when it was heard. */
		note: string;
		src: string | null;
		/** What is played, for "Play …". */
		label: string;
		rate?: number;
		loop?: boolean;
		/** How tall the picture of the sound is drawn. */
		height?: number;
	} = $props();

	let player = $state<Spectrogram | null>(null);
	let playing = $state(false);
</script>

<div class="ref">
	<BirdArt {sci} size={44} radius={12} />
	<div class="text">
		<span class="bird-name title">{title}</span>
		<span class="note">{note}</span>
		<div class="clip">
			{#key `${src}:${height}`}
				<Spectrogram bind:this={player} bind:playing {src} {height} {rate} {loop} {label} plain />
			{/key}
		</div>
	</div>
	<button class="play" class:on={playing} type="button" onclick={() => player?.toggle()} aria-label="{playing ? 'Pause' : 'Play'} {label}">
		<Icon name={playing ? 'pause' : 'play'} size={14} />
	</button>
</div>

<style>
	.ref {
		display: grid;
		grid-template-columns: 44px minmax(0, 1fr) 36px;
		align-items: center;
		gap: 12px;
		padding: 8px 12px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--surface);
	}
	.text {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	/* (A long name takes a second line: it is never cut short.) */
	.title {
		font-size: 16px;
		line-height: 1.2;
		text-wrap: balance;
	}
	.note {
		margin-bottom: 5px;
		font-size: 13px;
		line-height: 1.3;
		color: var(--ink-2);
	}
	/* The picture of its sound: drawn as the recording asked about is, light on dark in both themes,
	   so the two can be compared by eye as well. */
	.clip {
		color-scheme: dark;
		--spec-bg: var(--deep-2);
		--spec-ink: var(--gold);
		--surface: var(--deep-2);
		--ink-2: var(--on-deep-2);
		--ink-3: var(--on-deep-2);
	}
	.clip :global(.spec) {
		border-radius: 8px;
	}
	.play {
		display: grid;
		place-items: center;
		width: 36px;
		height: 36px;
		padding: 0;
		border: 1px solid var(--line-2);
		border-radius: 50%;
		background: var(--surface);
		color: var(--ink);
		transition:
			background-color 0.16s ease,
			border-color 0.16s ease,
			color 0.16s ease;
	}
	.play:hover {
		border-color: var(--ink-3);
	}
	.play.on {
		border-color: var(--primary);
		background: var(--primary);
		color: var(--on-primary);
	}
	/* A finger needs more than the eye does. */
	@media (pointer: coarse) {
		.play {
			width: 44px;
			height: 44px;
		}
		.ref {
			grid-template-columns: 44px minmax(0, 1fr) 44px;
		}
	}
</style>
