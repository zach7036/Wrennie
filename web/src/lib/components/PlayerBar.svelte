<script lang="ts">
	/**
	 * The player at the foot of the app. The recording last asked to play, from any play button, is
	 * here on every page until it is put away: what it is, a button to stop and start it, and its
	 * picture, which can be clicked to jump about in it. On a phone it is a slim strip above the tabs.
	 *
	 * The microphone's live sound has no bar here: "Listen live" in the bar along the top turns green
	 * and says "Stop listening" while it plays, on every page, and that is its one control (its
	 * owner's word: a second bar at the foot for the same thing was one too many).
	 *
	 * A page that shows the playing recording's controls itself (the Journal, for a visit picked in
	 * its chart) says so with `nowPlaying.hosted`: the bar stays out of sight, and goes on playing.
	 *
	 * It is dark in both themes, so it reads as one thing apart from the page under it.
	 */
	import { listen } from '$lib/listen.svelte';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { player } from '$lib/player.svelte';
	import { untrack } from 'svelte';
	import BirdArt from './BirdArt.svelte';
	import Icon from './Icon.svelte';
	import Spectrogram from './Spectrogram.svelte';

	let spec = $state<Spectrogram | null>(null);
	let progress = $state(0);
	let duration = $state(0);
	let started = 0;

	const clip = $derived(nowPlaying.clip);
	const liveOn = $derived(listen.playing);
	/** Another part of the page is this recording's player: the bar keeps playing it, unseen. */
	const hosted = $derived(!!clip && nowPlaying.hosted === clip.src);
	const shown = $derived(!!clip && !hosted);
	$effect(() => {
		nowPlaying.progress = progress;
		nowPlaying.duration = duration;
	});
	const clock = (s: number) => `${Math.floor(Math.max(0, Math.round(s)) / 60)}:${String(Math.max(0, Math.round(s)) % 60).padStart(2, '0')}`;

	// A recording was asked for: play it from its start, as soon as its picture is in place.
	$effect(() => {
		const asked = nowPlaying.asked;
		if (!spec || !clip || asked === started) return;
		started = asked;
		void spec.start();
	});

	// The microphone was asked for: the recording is put away (one sound at a time).
	$effect(() => {
		if (liveOn) untrack(() => nowPlaying.close());
	});

	// Every page leaves room for the bar while it is showing, so nothing ends up under it.
	$effect(() => {
		document.documentElement.classList.toggle('player-on', shown);
		return () => document.documentElement.classList.remove('player-on');
	});
</script>

{#if clip}
	<section class="playerbar" class:hosted aria-label="Player" inert={hosted}>
		<div class="what">
			<span class="art"><BirdArt sci={clip.sci ?? ''} size={48} radius={12} /></span>
			<span class="words">
				{#if clip.detection != null}
					<a class="title bird-name" href="/detections/{clip.detection}">{clip.title}</a>
				{:else}
					<span class="title bird-name">{clip.title}</span>
				{/if}
				{#if clip.sub}<span class="sub">{clip.sub}</span>{/if}
			</span>
		</div>
		<div class="mid">
			<button class="pp" type="button" onclick={() => spec?.toggle()} aria-label="{nowPlaying.playing ? 'Stop' : 'Play'} {clip.title}">
				<Icon name={nowPlaying.playing ? 'pause' : 'play'} size={16} />
			</button>
			<div class="scrub">
				<Spectrogram bind:this={spec} bind:playing={nowPlaying.playing} bind:progress bind:duration src={clip.src} height={40} plain label="{clip.title} recording" />
			</div>
			<span class="time mono">{duration ? `${clock(progress * duration)} / ${clock(duration)}` : ''}</span>
		</div>
		<div class="end">
			<button
				class="tool speed"
				type="button"
				aria-pressed={player.speed === 0.5}
				onclick={() => (player.speed = player.speed === 1 ? 0.5 : 1)}
				title="Half speed: slower and an octave lower, so quick songs can be followed"
			>
				{player.speed === 1 ? 'Full speed' : 'Half speed'}
			</button>
			<button class="tool" type="button" onclick={() => nowPlaying.close()} aria-label="Close the player">
				<Icon name="x" size={18} />
			</button>
		</div>
	</section>
{/if}

<style>
	.playerbar {
		position: fixed;
		left: calc(var(--sidebar) + 24px);
		right: 24px;
		bottom: 20px;
		z-index: 30;
		display: grid;
		grid-template-columns: minmax(0, 280px) minmax(0, 1fr) auto;
		align-items: center;
		gap: 22px;
		height: 72px;
		padding: 0 14px 0 12px;
		border: 1px solid var(--deep-line);
		border-radius: 20px;
		background: var(--deep);
		color: var(--on-deep);
		box-shadow: var(--shadow-lg);
		/* The recording's picture, drawn for a dark ground. */
		--spec-bg: var(--deep-2);
		--spec-ink: #f4efe3;
		animation: rise 0.22s ease-out;
	}
	/* Shown by the page itself: here it only plays. */
	.playerbar.hosted {
		display: none;
	}
	.what {
		display: flex;
		align-items: center;
		gap: 12px;
		min-width: 0;
	}
	.art {
		display: grid;
		place-items: center;
		flex: none;
		width: 48px;
		height: 48px;
		border-radius: 12px;
		overflow: hidden;
	}
	.words {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.title {
		font-size: 16.5px;
		line-height: 1.2;
		color: var(--on-deep);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	a.title:hover {
		color: var(--on-deep);
		text-decoration: underline;
	}
	.sub {
		font-size: 12.5px;
		color: var(--on-deep-2);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.mid {
		display: flex;
		align-items: center;
		gap: 14px;
		min-width: 0;
	}
	.pp {
		display: grid;
		place-items: center;
		flex: none;
		width: 42px;
		height: 42px;
		padding: 0;
		border: 0;
		border-radius: 50%;
		background: var(--cream);
		color: #14211a;
	}
	.scrub {
		flex: 1;
		min-width: 0;
	}
	.scrub :global(.spec) {
		border-radius: 10px;
	}
	.time {
		flex: none;
		font-size: 12.5px;
		font-weight: 500;
		color: var(--on-deep-2);
	}
	.end {
		display: flex;
		align-items: center;
		gap: 4px;
	}
	.tool {
		display: grid;
		place-items: center;
		min-width: 40px;
		height: 40px;
		padding: 0 10px;
		border: 0;
		border-radius: 999px;
		background: transparent;
		color: var(--on-deep-2);
		font-size: 13px;
		font-weight: 650;
		white-space: nowrap;
	}
	.tool:hover {
		background: var(--deep-2);
		color: var(--on-deep);
	}
	.speed[aria-pressed='true'] {
		color: var(--gold);
	}
	.playerbar :global(:focus-visible) {
		outline-color: var(--gold);
	}

	/* A narrower window: the name gives way first. */
	@media (max-width: 1280px) {
		.playerbar {
			grid-template-columns: minmax(0, 220px) minmax(0, 1fr) auto;
			gap: 16px;
		}
	}
	/* A phone or a small tablet: a slim strip above the tabs, without the picture. */
	@media (max-width: 1023px) {
		.playerbar {
			left: 10px;
			right: 10px;
			bottom: calc(76px + env(safe-area-inset-bottom));
			grid-template-columns: minmax(0, 1fr) auto auto;
			gap: 8px;
			height: 60px;
			padding: 0 6px 0 8px;
			border-radius: 16px;
		}
		.art {
			width: 42px;
			height: 42px;
			border-radius: 10px;
		}
		.title {
			font-size: 15px;
		}
		.sub {
			font-size: 12px;
		}
		.time,
		.speed {
			display: none;
		}
		/* (The picture stays in the page, out of sight, so the recording can still be played.) */
		.scrub {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip: rect(0 0 0 0);
		}
		.pp {
			width: 40px;
			height: 40px;
		}
	}
</style>
