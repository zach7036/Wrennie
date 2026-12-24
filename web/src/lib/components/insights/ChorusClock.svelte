<script lang="ts">
	/**
	 * A year of song as a grid: a column for each week, a row for each hour of the day, stronger in colour where
	 * more was heard, with sunrise and sunset drawn across it. The square under the pointer (or,
	 * from the keyboard, the one the arrow keys are on) is read out above the grid.
	 */
	import type { RhythmTopic } from '$lib/insights';
	import { fixed, hourLabel, shortDate } from '$lib/format';
	import { movedAt } from '$lib/moved';
	import MoveNote from './MoveNote.svelte';

	let { clock }: { clock: RhythmTopic['clock'] } = $props();
	let width = $state(0);
	const height = 300;
	const pad = { l: 52, r: 6, t: 6, b: 24 };
	const cols = $derived(clock.weeks.length);
	const mark = $derived(movedAt(clock.weeks.map((w) => w.start)));
	const cw = $derived(Math.max(1, (width - pad.l - pad.r) / Math.max(1, cols)));
	const ch = (height - pad.t - pad.b) / 24;
	const top = $derived(clock.max || 1);

	// Five steps from silence to the most heard. The steps follow the square root of the rate, so
	// the many ordinary hours aren't all one colour beside a few loud ones.
	const EDGES = [0.25, 0.5, 0.75];
	const SUN = ['sunrise', 'sunset'] as const;
	const step = (v: number) => {
		if (v / top < 0.004) return 0;
		const level = Math.sqrt(Math.min(1, v / top));
		return 1 + EDGES.filter((e) => level >= e).length;
	};
	const fill = (v: number | null) => (v === null ? 'url(#clock-off)' : `var(--heat-${step(v)})`);
	/** The most detections an hour that each step stands for, for the key. */
	const upTo = $derived([...EDGES.map((e) => e * e * top), top]);

	const line = (key: 'sunrise' | 'sunset') =>
		clock.weeks
			.map((w, i) => (w[key] === null ? null : `${(pad.l + (i + 0.5) * cw).toFixed(1)},${(pad.t + ((w[key] ?? 0) / 60) * ch).toFixed(1)}`))
			.filter(Boolean)
			.join(' ');
	const months = $derived.by(() => {
		const out: { i: number; label: string }[] = [];
		let last = '';
		clock.weeks.forEach((w, i) => {
			const m = w.start.slice(0, 7);
			if (m !== last) {
				last = m;
				if (i > 0 || w.start.endsWith('-01')) out.push({ i, label: new Date(`${w.start}T12:00:00`).toLocaleDateString(undefined, { month: 'short' }) });
			}
		});
		return out.filter((_, k) => k % (width < 600 ? 2 : 1) === 0);
	});

	const rate = (v: number) => `${fixed(v, v < 10 ? 1 : 0)} ${v === 1 ? 'detection' : 'detections'} an hour`;
	const busiest = $derived.by(() => {
		let best: { week: string; hour: number; v: number } | null = null;
		for (const w of clock.weeks) {
			for (let h = 0; h < w.rates.length; h++) {
				const v = w.rates[h];
				if (v !== null && (best === null || v > best.v)) best = { week: w.start, hour: h, v };
			}
		}
		return best;
	});

	let at = $state<{ w: number; h: number } | null>(null);
	const read = $derived.by(() => {
		if (!at) return '';
		const w = clock.weeks[at.w];
		const v = w?.rates[at.h];
		if (!w) return '';
		return `Week of ${shortDate(w.start)}, ${hourLabel(at.h)}: ${v === null || v === undefined ? 'the station wasn’t listening' : rate(v)}`;
	});
	function move(e: PointerEvent) {
		const box = (e.currentTarget as SVGElement).getBoundingClientRect();
		const w = Math.floor((e.clientX - box.left - pad.l) / cw);
		const h = Math.floor((e.clientY - box.top - pad.t) / ch);
		at = w >= 0 && w < cols && h >= 0 && h < 24 ? { w, h } : null;
	}
	function key(e: KeyboardEvent) {
		const moves: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
		const by = moves[e.key];
		if (!by || !cols) return;
		e.preventDefault();
		const from = at ?? { w: cols - 1, h: 6 };
		at = { w: Math.max(0, Math.min(cols - 1, from.w + by[0])), h: Math.max(0, Math.min(23, from.h + by[1])) };
	}
</script>

<p class="readout" aria-live="polite">{read || ' '}</p>
<div class="clock" bind:clientWidth={width} style:height="{height}px">
	{#if width}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
		<svg
			{width}
			{height}
			role="img"
			aria-label="Detections per listening hour, by hour of the day and week, over the last year.{busiest
				? ` The most was at ${hourLabel(busiest.hour)} in the week of ${shortDate(busiest.week)}: ${rate(busiest.v)}.`
				: ''}"
			tabindex="0"
			onpointermove={move}
			onpointerleave={() => (at = null)}
			onkeydown={key}
			onfocus={() => (at ??= { w: cols - 1, h: 6 })}
			onblur={() => (at = null)}
		>
			<defs>
				<pattern id="clock-off" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
					<rect width="4" height="4" style="fill: var(--surface)" />
					<line x1="0" y1="0" x2="0" y2="4" style="stroke: var(--line-2); stroke-width: 1.5" />
				</pattern>
			</defs>
			{#each clock.weeks as w, i (w.start)}
				{#each w.rates as v, h (h)}
					<rect x={pad.l + i * cw} y={pad.t + h * ch} width={Math.max(0.5, cw - 1)} height={Math.max(0.5, ch - 1)} rx="1.5" fill={fill(v)} />
				{/each}
			{/each}
			{#each SUN as which (which)}
				<polyline points={line(which)} class="sun-under" />
				<polyline points={line(which)} class="sun" />
			{/each}
			{#if mark !== null}<line class="moved" x1={pad.l + mark * cw - 0.5} x2={pad.l + mark * cw - 0.5} y1={pad.t} y2={height - pad.b} />{/if}
			{#if at}
				<rect class="cursor" x={pad.l + at.w * cw - 1} y={pad.t + at.h * ch - 1} width={cw + 1} height={ch + 1} rx="2" />
			{/if}
			{#each [0, 6, 12, 18] as h (h)}
				<text class="tick" x={pad.l - 8} y={pad.t + h * ch + 9} text-anchor="end">{hourLabel(h)}</text>
			{/each}
			{#each months as m (m.i)}
				<text class="tick" x={pad.l + m.i * cw} y={height - 6}>{m.label}</text>
			{/each}
		</svg>
	{/if}
</div>
{#if mark !== null}<MoveNote />{/if}
<div class="legend" aria-hidden="true">
	<span class="steps">
		<span>Silent</span>
		{#each [0, 1, 2, 3, 4] as s (s)}<i style:background="var(--heat-{s})"></i>{/each}
		<span>{fixed(upTo[3], upTo[3] < 10 ? 1 : 0)} an hour</span>
	</span>
	<span class="offkey"><i></i>Not listening</span>
	<span class="sunkey"><b></b>Sunrise and sunset</span>
</div>

<style>
	.readout {
		min-height: 18px;
		margin-bottom: 4px;
		font-size: 12.5px;
		line-height: 18px;
		color: var(--ink-2);
	}
	.clock {
		width: 100%;
	}
	svg {
		display: block;
		border-radius: 6px;
	}
	/* The sun's lines cross pale squares and dark ones: a rim in the card's colour keeps them clear of both. */
	.sun-under {
		fill: none;
		stroke: var(--surface);
		stroke-width: 4;
		stroke-linejoin: round;
	}
	.moved {
		stroke: var(--ink);
		stroke-width: 1.5;
		stroke-dasharray: 2 4;
	}
	.sun {
		fill: none;
		stroke: var(--ember);
		stroke-width: 1.75;
		stroke-linejoin: round;
	}
	.cursor {
		fill: none;
		stroke: var(--ink);
		stroke-width: 2;
	}
	.tick {
		font-size: 11px;
		font-variant-numeric: tabular-nums;
		fill: var(--ink-3);
	}
	.legend {
		display: flex;
		align-items: center;
		gap: 8px 22px;
		flex-wrap: wrap;
		margin-top: 10px;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.legend span {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.legend i {
		width: 14px;
		height: 12px;
		border-radius: 3px;
	}
	.steps i {
		margin-right: -3px;
	}
	.steps i:last-of-type {
		margin-right: 0;
	}
	.offkey i {
		background: repeating-linear-gradient(45deg, var(--surface) 0 2px, var(--line-2) 2px 3.5px);
	}
	.sunkey b {
		width: 18px;
		border-top: 2px solid var(--ember);
	}
</style>
