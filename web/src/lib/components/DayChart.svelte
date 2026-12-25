<script lang="ts">
	/**
	 * The day as one row of thin bars, from one midnight to the next: how many detections came in
	 * each stretch of time. The hours still to come are there and empty, a line marks now, the
	 * nights are shaded, and the sun's rising and setting are marked. Pointing at a bar, or stepping
	 * along them with the arrow keys, says its count and its time in words; the same figures are in
	 * a table for a screen reader.
	 */
	import type { DayChart } from '$lib/api';
	import { hourLabel, localMinutes, number, plural, time } from '$lib/format';
	import Icon from './Icon.svelte';

	let { day, now, tz }: { day: DayChart; /** The moment it is, at the station. */ now: number; tz: string } = $props();

	let width = $state(0); // the plot's, once it is drawn
	// A phone has no room for 96 bars that can be told apart: it draws the half hours instead.
	const narrow = $derived(width > 0 && width < 520);
	const per = $derived(narrow ? 2 : 1);
	const end = $derived(day.end_utc_ms);
	/** Where a moment stands along the plot, as a share of its width. */
	const at = (ms: number) => ((ms - day.start_utc_ms) / (end - day.start_utc_ms)) * 100;

	type Bar = { n: number; from: number; to: number; ahead: boolean };
	const bars = $derived.by(() => {
		const out: Bar[] = [];
		for (let i = 0; i < day.counts.length; i += per) {
			const upTo = Math.min(day.counts.length, i + per);
			let n = 0;
			for (let k = i; k < upTo; k++) n += day.counts[k];
			const from = day.start_utc_ms + i * day.bin_ms;
			out.push({ n, from, to: Math.min(end, day.start_utc_ms + upTo * day.bin_ms), ahead: from > now });
		}
		return out;
	});
	const peak = $derived(Math.max(1, ...bars.map((b) => b.n)));
	const total = $derived(bars.reduce((sum, b) => sum + b.n, 0));
	/** Where now stands, while it is this day. */
	const nowAt = $derived(now > day.start_utc_ms && now < end ? at(now) : null);
	/** How far through the day the word "Now" stands before its line: after it there is no room left. */
	const LATE = 90;
	/** The bar now is in: where the arrow keys start from. */
	const current = $derived(Math.max(0, bars.findLastIndex((b) => !b.ahead)));

	// The sun's two times that day (none where the station doesn't know where it is, or so far
	// north that the sun doesn't rise or set).
	const sun = $derived.by(() => {
		const s = day.sun;
		return s && s.sunrise_utc_ms !== null && s.sunset_utc_ms !== null ? ([s.sunrise_utc_ms, s.sunset_utc_ms] as [number, number]) : null;
	});
	const nights = $derived.by(() => {
		if (!sun) return [];
		const [rise, set] = sun;
		// Dark from midnight until the sun rises, and from its setting to the next midnight.
		const dark: [number, number][] = [
			[day.start_utc_ms, Math.min(rise, end)],
			[Math.max(set, day.start_utc_ms), end]
		];
		return dark.filter(([a, b]) => b > a).map(([a, b]) => ({ left: at(a), width: at(b) - at(a) }));
	});
	// Sunrise and sunset, each named beside its edge of the night. The words stand in the night
	// where there is room for them, and in the day where there isn't.
	const marks = $derived.by(() => {
		if (!sun) return [];
		const [rise, set] = sun;
		const inside = (ms: number) => ms > day.start_utc_ms && ms < end;
		const px = (share: number) => (share / 100) * (width || 900);
		const out: { rise: boolean; x: number; text: string; before: boolean }[] = [];
		const add = (ms: number, isRise: boolean) => {
			if (!inside(ms)) return;
			const text = time(ms, tz);
			const need = (narrow ? text.length : text.length + 8) * 6.6 + 34;
			// (A sunrise has its night before it, a sunset after it.)
			const night = px(isRise ? at(ms) : 100 - at(ms));
			out.push({ rise: isRise, x: at(ms), text, before: isRise ? night >= need : night < need });
		};
		add(rise, true);
		add(set, false);
		return out;
	});

	// The hours along the foot: midnight, every six hours of the clock, and midnight again.
	const SIX_HOURS = 6 * 3_600_000;
	const ticks = $derived.by(() => {
		const out: { x: number; text: string; edge?: 'start' | 'end' }[] = [{ x: 0, text: 'Midnight', edge: 'start' }];
		for (let k = 1; k < 4; k++) {
			// (Counted on the clock, so 6 AM stands at 6 AM on the two days a year the clocks change.)
			const t = bars.find((b) => localMinutes(b.from, tz) === k * 360)?.from ?? day.start_utc_ms + k * SIX_HOURS;
			out.push({ x: at(t), text: hourLabel(k * 6) });
		}
		out.push({ x: 100, text: 'Midnight', edge: 'end' });
		return out;
	});

	const span = (b: Bar) => `${time(b.from, tz)} to ${localMinutes(b.to, tz) === 0 ? 'midnight' : time(b.to, tz)}`;
	const count = (b: Bar) => (b.ahead ? 'Still to come' : b.n ? plural(b.n, 'detection') : 'Nothing heard');

	// The bar being read: the one pointed at, or the one the arrow keys have reached.
	let picked = $state<number | null>(null);
	let focused = $state(false);
	let plot = $state<HTMLDivElement | null>(null);
	const reading = $derived(picked === null ? null : (bars[Math.min(picked, bars.length - 1)] ?? null));

	function point(e: PointerEvent) {
		if (!plot) return;
		const box = plot.getBoundingClientRect();
		const moment = day.start_utc_ms + ((e.clientX - box.left) / box.width) * (end - day.start_utc_ms);
		const found = bars.findIndex((b) => moment < b.to);
		picked = found < 0 ? bars.length - 1 : found;
	}
	function step(e: KeyboardEvent) {
		const last = bars.length - 1;
		const from = picked ?? current;
		const hour = Math.round(4 / per);
		const to = { ArrowLeft: from - 1, ArrowDown: from - 1, ArrowRight: from + 1, ArrowUp: from + 1, PageDown: from - hour, PageUp: from + hour, Home: 0, End: last }[e.key];
		if (to === undefined) return;
		e.preventDefault();
		picked = Math.max(0, Math.min(last, to));
	}
</script>

<figure class="day-chart" class:narrow>
	<!-- A slider is what a screen reader calls something stepped along with the arrow keys: each
	     step says that stretch's time and its count. -->
	<div
		class="plot"
		bind:this={plot}
		bind:clientWidth={width}
		role="slider"
		tabindex="0"
		aria-label="The day, a stretch at a time"
		aria-valuemin={0}
		aria-valuemax={bars.length - 1}
		aria-valuenow={picked ?? current}
		aria-valuetext={reading ? `${span(reading)}: ${count(reading)}` : `${plural(total, 'detection')} so far today`}
		onpointermove={point}
		onpointerdown={point}
		onpointerleave={() => {
			if (!focused) picked = null;
		}}
		onfocus={() => {
			focused = true;
			picked ??= current;
		}}
		onblur={() => {
			focused = false;
			picked = null;
		}}
		onkeydown={step}
	>
		<!-- (None of these is told apart by where it stands: until the station's time zone is known,
		     in the page's first moment, two of them can stand in one place, and a list that names
		     two things alike stops the whole page.) -->
		{#each nights as night, i (i)}
			<span class="night" style:left="{night.left}%" style:width="{night.width}%"></span>
		{/each}
		{#each marks as mark (mark.rise)}
			<span class="mark" class:before={mark.before} style:left={mark.before ? undefined : `${mark.x}%`} style:right={mark.before ? `${100 - mark.x}%` : undefined}>
				<Icon name={mark.rise ? 'sunrise' : 'sunset'} size={14} />
				<span><span class="word">{mark.rise ? 'Sunrise' : 'Sunset'}</span>{' '}{mark.text}</span>
			</span>
		{/each}
		<div class="bars" aria-hidden="true">
			{#each bars as bar, i (bar.from)}
				<span class:picked={picked === i} style:flex-grow={(bar.to - bar.from) / day.bin_ms}>
					{#if bar.n > 0}<i style:height="max(3px, {(bar.n / peak) * 100}%)"></i>{/if}
				</span>
			{/each}
		</div>
		{#if nowAt !== null}<span class="now" class:late={nowAt > LATE} style:left="{nowAt}%" aria-hidden="true"><span>Now</span></span>{/if}
		{#if reading}
			<div class="tip" style:left="clamp(84px, {(at(reading.from) + at(reading.to)) / 2}%, calc(100% - 84px))" aria-hidden="true">
				<strong>{count(reading)}</strong>
				<span>{span(reading)}</span>
			</div>
		{/if}
	</div>
	<div class="axis" aria-hidden="true">
		{#each ticks as tick, i (i)}
			<span class={tick.edge ?? ''} style:left={tick.edge === 'end' ? undefined : `${tick.x}%`}>{tick.text}</span>
		{/each}
	</div>
	{#if total}
		<!-- (In a box of its own: a table takes the width of what is in it, hidden or not.) -->
		<div class="visually-hidden">
		<table>
			<caption>Detections in each {per === 2 ? 'half' : 'quarter'} hour of today (those with none are left out)</caption>
			<thead>
				<tr><th scope="col">When</th><th scope="col">Detections</th></tr>
			</thead>
			<tbody>
				{#each bars.filter((b) => b.n > 0) as bar (bar.from)}
					<tr><th scope="row">{span(bar)}</th><td>{number(bar.n)}</td></tr>
				{/each}
			</tbody>
		</table>
		</div>
	{:else}
		<p class="visually-hidden">Nothing has been heard yet today.</p>
	{/if}
	<!-- (What stands inside a slider isn't read out: the sun's times are said again here.) -->
	{#if marks.length}
		<p class="visually-hidden">{marks.map((m) => `${m.rise ? 'Sunrise' : 'Sunset'} at ${m.text}`).join(', ')}.</p>
	{/if}
	<figcaption>
		<span>Detections each {per === 2 ? 'half' : 'quarter'} hour, midnight to midnight</span>
		{#if nights.length}<span class="key"><span><i class="dark"></i>Night</span></span>{/if}
	</figcaption>
</figure>

<style>
	.day-chart {
		margin: 0;
	}
	.plot {
		position: relative;
		height: 112px;
		border-radius: 8px;
		touch-action: pan-y; /* a finger drawn across reads the bars; up and down still scrolls the page */
		cursor: crosshair;
	}
	.plot:focus-visible {
		outline-offset: 5px;
	}
	.night {
		position: absolute;
		top: 0;
		bottom: 0;
		border-radius: 8px 8px 0 0;
		background: var(--night);
	}
	/* Now: a line down the plot with its word at the foot, so the empty hours after it read as the
	   hours still to come. */
	.now {
		position: absolute;
		top: 22px;
		bottom: 0;
		width: 0;
		border-left: 1.5px solid var(--ember);
		pointer-events: none;
	}
	.now span {
		position: absolute;
		top: -3px;
		left: 5px;
		font-size: 11px;
		font-weight: 700;
		line-height: 14px;
		letter-spacing: 0.02em;
		color: var(--ink-2);
		white-space: nowrap;
	}
	.now.late span {
		left: auto;
		right: 5px;
	}
	/* The sun's times are words, in the colour of words: the shading beside them says which is night. */
	.mark {
		position: absolute;
		top: 4px;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		margin: 0 9px;
		font-size: 11.5px;
		font-weight: 600;
		line-height: 16px;
		color: var(--ink-3);
		white-space: nowrap;
	}
	/* The bars keep clear of the line of words above them, and stand on a hairline. */
	.bars {
		position: absolute;
		inset: 26px 0 0;
		display: flex;
		align-items: stretch;
		border-bottom: 1px solid var(--line-2);
	}
	.bars span {
		display: flex;
		align-items: flex-end;
		flex: 1 1 0;
		min-width: 0;
		padding: 0 1px;
	}
	.bars i {
		display: block;
		width: 100%;
		border-radius: 3px 3px 0 0;
		background: var(--moss);
	}
	/* The stretch being read is marked whether or not anything was heard in it. */
	.bars .picked {
		background: color-mix(in oklab, var(--ink) 9%, transparent);
	}
	.bars .picked i {
		background: var(--ink);
	}
	.tip {
		position: absolute;
		bottom: calc(100% - 20px);
		z-index: 5;
		transform: translateX(-50%);
		display: flex;
		flex-direction: column;
		gap: 1px;
		padding: 7px 10px;
		border-radius: 10px;
		background: var(--ink);
		color: var(--paper);
		font-size: 12px;
		line-height: 1.3;
		white-space: nowrap;
		pointer-events: none;
		box-shadow: var(--shadow);
	}
	.tip strong {
		font-size: 13px;
	}
	.tip span {
		opacity: 0.82;
	}
	.axis {
		position: relative;
		height: 16px;
		margin-top: 7px;
		font-size: 11.5px;
		font-weight: 500;
		line-height: 16px;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.axis span {
		position: absolute;
		transform: translateX(-50%);
	}
	.axis .start {
		transform: none;
	}
	.axis .end {
		right: 0;
		transform: none;
	}
	figcaption {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 6px 18px;
		flex-wrap: wrap;
		margin-top: 12px;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.key {
		display: inline-flex;
		align-items: center;
		gap: 14px;
	}
	.key span {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.key i {
		width: 10px;
		height: 10px;
		border-radius: 3px;
	}
	.key .dark {
		background: var(--night);
		box-shadow: inset 0 0 0 1px var(--line-2);
	}
	/* On a phone the sun's times keep their pictures and give up their words. */
	.narrow .mark {
		margin: 0 6px;
	}
	.narrow .mark .word {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}
</style>
