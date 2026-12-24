<script lang="ts">
	/**
	 * One bird's day in the width of a table cell, midnight to midnight: a thin bar for each half
	 * hour (each hour where there is only a phone's width), each bird drawn against its own busiest
	 * stretch. It is a picture of when, beside the numbers that say how much, so a screen reader
	 * passes over it; pointing at it says when the bird was heard most.
	 */
	import { tips } from '$lib/tip';

	let {
		counts,
		per = 2,
		height = 24,
		said
	}: {
		/** The bird's detections in each quarter hour of the day. */
		counts: number[];
		/** How many quarter hours go into a bar. */
		per?: number;
		height?: number;
		/** What a bar is, in words: its count, and the quarter hours it runs from and to. */
		said?: (n: number, from: number, to: number) => string;
	} = $props();

	const bars = $derived.by(() => {
		const out: { n: number; from: number; to: number }[] = [];
		for (let i = 0; i < counts.length; i += per) {
			const to = Math.min(counts.length, i + per);
			let n = 0;
			for (let k = i; k < to; k++) n += counts[k];
			out.push({ n, from: i, to });
		}
		return out;
	});
	const peak = $derived(Math.max(1, ...bars.map((b) => b.n)));
</script>

<!-- (Each bar has the whole height of the line to be pointed at, however short it stands.) -->
<span class="spark" aria-hidden="true" style:height="{height}px" use:tips>
	{#each bars as bar (bar.from)}
		<span data-tip={said?.(bar.n, bar.from, bar.to)}>
			<i class:on={bar.n > 0} style:height={bar.n > 0 ? `${Math.round(4 + (bar.n / peak) * (height - 4))}px` : '2px'}></i>
		</span>
	{/each}
</span>

<style>
	.spark {
		display: flex;
		align-items: stretch;
		min-width: 0;
		width: 100%;
	}
	.spark > span {
		display: flex;
		align-items: flex-end;
		flex: 1 1 0;
		min-width: 1px;
		padding: 0 0.5px;
	}
	.spark > span:hover i {
		background: var(--ink-3);
	}
	.spark > span:hover i.on {
		background: var(--ink);
	}
	i {
		flex: 1 1 0;
		min-width: 1px;
		border-radius: 1px;
		background: var(--line-2);
	}
	i.on {
		background: var(--moss);
	}
</style>
