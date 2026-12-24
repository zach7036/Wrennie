<script lang="ts">
	/**
	 * A row of thin bars on a hairline. The bar under the pointer (or, from the keyboard, the one
	 * the arrow keys are on) says what it is in a bubble beside it; every bar is also written out
	 * for a screen reader.
	 *
	 * (What a bar was used to be written on a line above the chart, a long way from the pointer: its
	 * owner pointed at the Listening bars and saw nothing happen.)
	 *
	 * `value` null: nothing to go by (a low grey stub). `empty`: nothing drawn at all (a day still to come).
	 */
	import { sayTip, tips } from '$lib/tip';

	type Bar = { label: string; value: number | null; tone?: 'moss' | 'ember' | 'quiet'; title?: string; empty?: boolean };
	let {
		bars,
		height = 140,
		format = (v: number) => String(Math.round(v * 10) / 10),
		labelEvery = 1,
		showValues = false,
		label = '',
		mark = null
	}: {
		bars: Bar[];
		height?: number;
		format?: (v: number) => string;
		labelEvery?: number;
		showValues?: boolean;
		/** What the chart shows, for a screen reader. */
		label?: string;
		/** A bar to draw a line before (lib/moved.ts: where another model began to name the birds). */
		mark?: number | null;
	} = $props();

	const max = $derived(Math.max(1e-9, ...bars.map((b) => b.value ?? 0)));
	const said = (b: Bar) => b.title ?? `${b.label}: ${b.value === null ? 'nothing to go by' : format(b.value)}`;
	/** The same for the bubble: the figure on its first line, what it is the figure of under it. */
	const tip = (b: Bar) => {
		const text = said(b);
		const cut = text.indexOf(': ');
		if (cut < 0) return text;
		const figure = text.slice(cut + 2);
		return `${figure.charAt(0).toUpperCase()}${figure.slice(1)}\n${text.slice(0, cut)}`;
	};
	let at = $state<number | null>(null);
	let box = $state<HTMLElement | null>(null);
	// From the keyboard: the bar the arrow keys are on says itself, as the one under the pointer does.
	$effect(() => {
		if (at === null || !box) return;
		sayTip(box.children[at]);
		return () => sayTip(null);
	});

	// Every bar in words; a long run of them is summed up by its latest and its highest.
	const alt = $derived.by(() => {
		const drawn = bars.filter((b) => !b.empty);
		if (drawn.length <= 31) return drawn.map(said).join('; ');
		const known = drawn.filter((b): b is Bar & { value: number } => b.value !== null);
		if (!known.length) return '';
		const most = known.reduce((a, b) => (b.value > a.value ? b : a));
		return `${drawn.length} bars. The latest: ${said(drawn[drawn.length - 1])}. The highest: ${said(most)}`;
	});

	function key(e: KeyboardEvent) {
		if (!bars.length) return;
		const from = at ?? bars.length - 1;
		const to = e.key === 'ArrowLeft' ? from - 1 : e.key === 'ArrowRight' ? from + 1 : e.key === 'Home' ? 0 : e.key === 'End' ? bars.length - 1 : null;
		if (to === null) return;
		e.preventDefault();
		at = Math.max(0, Math.min(bars.length - 1, to));
	}
</script>

<div class="barchart">
	<p class="visually-hidden" aria-live="polite">{at !== null && bars[at] ? said(bars[at]) : ''}</p>
	<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
	<div
		class="bars"
		style:height="{height}px"
		role="img"
		aria-label="{label || 'Bar chart'}. {alt}"
		tabindex="0"
		bind:this={box}
		use:tips
		onkeydown={key}
		onfocus={() => (at ??= bars.length - 1)}
		onblur={() => (at = null)}
	>
		{#each bars as b, i (i)}
			<div class="col" class:at={at === i} class:moved={mark === i} role="presentation" data-tip={b.empty ? undefined : tip(b)}>
				{#if showValues && b.value !== null}<span class="val">{format(b.value)}</span>{/if}
				{#if !b.empty}
					<span class="bar {b.tone ?? 'moss'}" class:off={b.value === null} style:height="{b.value === null ? 3 : Math.max(2, (b.value / max) * (height - (showValues ? 18 : 0)))}px"></span>
				{/if}
			</div>
		{/each}
	</div>
	<div class="labels" aria-hidden="true">
		{#each bars as b, i (i)}<span>{i % labelEvery === 0 ? b.label : ''}</span>{/each}
	</div>
</div>

<style>
	.barchart {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.bars {
		display: flex;
		align-items: flex-end;
		gap: 3px;
		border-bottom: 1px solid var(--line-2);
		border-radius: 4px 4px 0 0;
	}
	.col.moved::before {
		content: '';
		position: absolute;
		left: -2px;
		top: 0;
		bottom: 0;
		border-left: 1.25px dashed var(--ink-3);
	}
	.col {
		position: relative;
		flex: 1 1 0;
		min-width: 0;
		height: 100%;
		display: flex;
		flex-direction: column;
		justify-content: flex-end;
		align-items: center;
		gap: 3px;
	}
	.bar {
		width: 100%;
		max-width: 26px;
		border-radius: 3px 3px 0 0;
	}
	.bar.moss {
		background: var(--moss);
	}
	.bar.ember {
		background: var(--ember);
	}
	.bar.quiet {
		background: var(--heat-2);
	}
	.bar.off {
		background: var(--line-2);
	}
	.col.at .bar {
		outline: 2px solid var(--ink);
		outline-offset: 1px;
	}
	.col[data-tip]:hover .bar {
		filter: brightness(0.82);
	}
	.val {
		font-size: 11px;
		font-variant-numeric: tabular-nums;
		color: var(--ink-3);
	}
	.labels {
		display: flex;
		gap: 3px;
		margin-top: 6px;
		font-size: 11px;
		font-variant-numeric: tabular-nums;
		color: var(--ink-3);
	}
	.labels span {
		flex: 1 1 0;
		min-width: 0;
		text-align: center;
		white-space: nowrap;
		overflow: visible;
	}
</style>
