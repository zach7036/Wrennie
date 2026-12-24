<script lang="ts">
	/**
	 * A day as 24 small bars, one for each hour of the clock, midnight to midnight. A picture of
	 * when, beside words that say how much, so a screen reader passes over it; with `said`, pointing
	 * at an hour says what was in it.
	 *
	 * With `onpick` the hours that have anything in them can be pressed (to hear what was recorded
	 * then, say): each is a button that says its hour, and the picture is no longer passed over.
	 *
	 * The hours stand close together, and two that follow each other are narrower than a fingertip.
	 * So the strip is one stop for the Tab key, with ← and → (Home and End) to go along its hours;
	 * and whoever uses it should give the hour that opens a full-size way on to its neighbours, for
	 * a press that landed on the one beside the one meant.
	 */
	import { tips } from '$lib/tip';

	let {
		hours,
		current = -1,
		height = 26,
		said,
		onpick,
		picked = -1,
		does
	}: {
		hours: number[];
		current?: number;
		height?: number;
		/** What an hour is, in words ("3 times\n1 PM to 2 PM"), for whoever points at it. */
		said?: (n: number, hour: number) => string;
		/** An hour with something in it was pressed. */
		onpick?: (hour: number) => void;
		/** The hour that is open now, if one is. */
		picked?: number;
		/** What pressing an hour does, after what the hour is: "Hear what was recorded". */
		does?: string;
	} = $props();
	const peak = $derived(Math.max(1, ...hours));
	/** The hours that can be pressed, in the day's order. */
	const pressable = $derived(onpick ? hours.flatMap((n, h) => (n > 0 ? [h] : [])) : []);
	/** The one of them the Tab key comes to: the open one, or else the day's first. */
	const stop = $derived(pressable.includes(picked) ? picked : (pressable[0] ?? -1));

	function keys(e: KeyboardEvent, hour: number) {
		if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
		const at = pressable.indexOf(hour);
		const to = e.key === 'ArrowRight' ? at + 1 : e.key === 'ArrowLeft' ? at - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? pressable.length - 1 : null;
		if (to === null) return;
		// (At either end of the strip the key does nothing, and nothing else on the page takes it up:
		// the Journal turns its days with the same keys.)
		e.preventDefault();
		const next = pressable[to];
		if (next === undefined || next === hour) return;
		(e.currentTarget as HTMLElement).parentElement?.querySelector<HTMLElement>(`button[data-hour="${next}"]`)?.focus();
	}
</script>

<!-- (The bars sit in a box of their own so that they can tell how much room they have. Each hour
     has the whole height of the box to be pointed at, however short its bar stands.) -->
<span class="box" aria-hidden={onpick ? undefined : 'true'} use:tips>
	<span class="hours" style:height="{height}px">
		{#each hours as n, h (h)}
			{#if onpick && n > 0}
				<button
					type="button"
					class="slot"
					class:picked={picked === h}
					data-hour={h}
					tabindex={stop === h ? 0 : -1}
					data-tip={said?.(n, h)}
					aria-label="{(said?.(n, h) ?? '').replace('\n', ', ')}{does ? `. ${does}` : ''}"
					aria-expanded={picked === h}
					onclick={() => onpick(h)}
					onkeydown={(e) => keys(e, h)}
				>
					<i class="on" class:now={h === current} style:height="{Math.round(5 + (n / peak) * (height - 5))}px"></i>
				</button>
			{:else}
				<span class="slot" data-tip={said?.(n, h)} aria-hidden={onpick ? 'true' : undefined}>
					<i
						class:future={current >= 0 && h > current}
						class:now={h === current && n > 0}
						class:on={n > 0}
						style:height={n > 0 ? `${Math.round(5 + (n / peak) * (height - 5))}px` : '3px'}
					></i>
				</span>
			{/if}
		{/each}
	</span>
</span>

<style>
	.box {
		display: block;
		min-width: 0;
		container-type: inline-size;
	}
	.hours {
		display: flex;
		align-items: stretch;
		min-width: 0;
	}
	.slot {
		display: flex;
		align-items: flex-end;
		flex: 1 1 0;
		min-width: 2px;
		padding: 0 1px;
	}
	.slot:first-child {
		padding-left: 0;
	}
	.slot:last-child {
		padding-right: 0;
	}
	i {
		flex: 1 1 0;
		min-width: 0;
		border-radius: 2px;
		background: var(--line);
	}
	/* In a tight column (a day's 24 bars need 94 px at their usual size) they thin down and close up,
	   instead of running into what stands beside them. */
	@container (max-width: 95px) {
		.slot {
			min-width: 1px;
			padding: 0 0.5px;
		}
		i {
			border-radius: 1px;
		}
	}
	i.on {
		background: var(--moss);
	}
	i.now {
		background: var(--ember);
	}
	i.future {
		background: var(--sunken);
	}
	/* An hour that can be pressed: the whole height of the box is the button. */
	button.slot {
		margin: 0;
		border: 0;
		background: transparent;
		cursor: pointer;
		border-radius: 3px;
	}
	button.slot.picked i.on {
		background: var(--ink);
	}
	/* The hour under the pointer, where pointing at it says something. */
	.slot[data-tip]:hover i {
		background: var(--ink-3);
	}
	.slot[data-tip]:hover i.on {
		background: var(--ink);
	}
</style>
