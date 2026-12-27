<script lang="ts">
	/**
	 * An alert as a phone's lock screen shows it: the time, then each message with Wrennie's mark,
	 * its title and its words, and the bird's photo when the place it goes to sends one. Dark in
	 * both themes, as a lock screen is. The words are the station's own (the preview it answers
	 * with), never made up here.
	 */
	import BirdArt from './BirdArt.svelte';
	import Logo from './Logo.svelte';
	import { time, weekdayDate } from '$lib/format';
	import { station } from '$lib/station.svelte';

	let {
		messages,
		sci = null,
		caption = ''
	}: {
		/** Each message as it will read; none yet while the station is being asked. */
		messages: { title: string; body: string }[];
		/** The bird in the first message, when its photo comes along. */
		sci?: string | null;
		caption?: string;
	} = $props();

	// The time on the phone is the station's, as it stood when the page opened: the words say when the
	// bird was heard by the same clock.
	const opened = Date.now();
	const clock = $derived(time(opened, station.tz).replace(/\s?[AP]M$/i, ''));
	const date = $derived(weekdayDate(opened, station.tz));
</script>

<div class="phone" role="group" aria-label="How an alert will look">
	<div class="clock" aria-hidden="true">{clock}</div>
	<div class="date" aria-hidden="true">{date}</div>
	{#each messages as message, i (i)}
		<div class="bubble">
			<div class="words">
				<span class="from"><Logo height={12} />Wrennie · now</span>
				<strong>{message.title}</strong>
				<span class="says">{message.body}</span>
			</div>
			{#if sci && i === 0}<span class="shot"><BirdArt {sci} size={52} radius={12} /></span>{/if}
		</div>
	{:else}
		<div class="bubble waiting" aria-hidden="true"></div>
	{/each}
	{#if caption}<p class="caption">{caption}</p>{/if}
</div>

<style>
	.phone {
		display: flex;
		flex-direction: column;
		padding: 22px 16px 18px;
		border-radius: 26px;
		background: var(--deep);
		color: var(--on-deep);
	}
	.clock {
		text-align: center;
		font-size: 54px;
		font-weight: 500;
		line-height: 1;
		letter-spacing: -0.03em;
		font-variant-numeric: tabular-nums;
	}
	.date {
		margin: 6px 0 18px;
		text-align: center;
		font-size: 13.5px;
		color: var(--on-deep-2);
	}
	.bubble {
		display: flex;
		align-items: center;
		gap: 12px;
		margin-top: 8px;
		padding: 12px;
		border-radius: 18px;
		background: var(--deep-2);
	}
	.bubble.waiting {
		height: 84px;
		opacity: 0.6;
	}
	.words {
		flex: 1;
		display: flex;
		flex-direction: column;
		min-width: 0;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}
	.from {
		display: flex;
		align-items: center;
		gap: 7px;
		margin-bottom: 4px;
		font-size: 11.5px;
		font-weight: 600;
		white-space: nowrap;
		color: var(--on-deep-2);
	}
	.from :global(.logo) {
		color: var(--on-deep);
	}
	.shot {
		flex: none;
	}
	strong {
		font-size: 14px;
		font-weight: 650;
		line-height: 1.3;
	}
	.says {
		font-size: 13px;
		line-height: 1.4;
		color: var(--on-deep-2);
	}
	.caption {
		margin-top: 14px;
		text-align: center;
		font-size: 12.5px;
		line-height: 1.45;
		color: var(--on-deep-2);
	}
</style>
