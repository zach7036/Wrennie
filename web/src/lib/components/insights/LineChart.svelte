<script lang="ts" module>
	/** Every line is drawn in a token's colour; two lines of one colour are told apart by `dashed`. */
	export type Tone = 'moss' | 'ember' | 'ink' | 'quiet';
	export type LineSeries = { label: string; points: { x: string | number; y: number | null }[]; tone?: Tone; dashed?: boolean };

	/** 1, 2, 2.5 or 5 times a power of ten, at or above ``v``. */
	export function niceMax(v: number): number {
		if (v <= 0) return 1;
		const p = 10 ** Math.floor(Math.log10(v));
		for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
		return 10 * p;
	}

	/** A round step that splits ``range`` into about ``count`` parts. */
	export function niceStep(range: number, count = 4): number {
		return niceMax(Math.max(range, 1e-9) / count);
	}
</script>

<script lang="ts">
	/**
	 * A line chart: thin lines on a quiet grid, each line named at its end (or in a key above, where
	 * there isn't room), and a read-out of every value under the pointer or, from the keyboard, the
	 * arrow keys. What the lines say is also written out for a screen reader.
	 */
	let {
		series,
		height = 220,
		format = (v: number) => (Math.round(v * 10) / 10).toString(),
		xLabel = (x: string | number) => String(x),
		yMin,
		yMax,
		invert = false,
		tickStep,
		label = 'Chart',
		mark = null
	}: {
		series: LineSeries[];
		height?: number;
		format?: (v: number) => string;
		xLabel?: (x: string | number) => string;
		yMin?: number;
		yMax?: number;
		invert?: boolean;
		/** The gap between the lines of the grid, where a round number of the unit isn't a round value (minutes on a clock). */
		tickStep?: number;
		label?: string;
		/** A point to draw a line down at (lib/moved.ts: where another model began to name the birds). */
		mark?: number | null;
	} = $props();

	let width = $state(0);
	let hover = $state<number | null>(null);

	const n = $derived(Math.max(0, ...series.map((s) => s.points.length)));
	const values = $derived(series.flatMap((s) => s.points.map((p) => p.y).filter((v): v is number => v !== null)));
	const lo = $derived(yMin ?? Math.min(0, ...values));
	const top = $derived(Math.max(lo + 1e-6, ...values));
	const step = $derived(tickStep ?? niceStep((yMax ?? top) - lo));
	const hi = $derived(yMax ?? lo + Math.ceil((top - lo) / step) * step);

	// Each line's name stands at its end when there is more than one line and room beside the chart;
	// on a narrow chart the names move to a key above it.
	const named = $derived(series.length > 1);
	const nameRoom = $derived(Math.min(150, Math.max(0, ...series.map((s) => s.label.length)) * 6.6 + 14));
	const atEnds = $derived(named && width >= 460 && nameRoom < width * 0.3);
	const pad = $derived({ l: 46, r: atEnds ? nameRoom : 12, t: 12, b: 26 });
	const plotW = $derived(Math.max(10, width - pad.l - pad.r));
	const plotH = $derived(height - pad.t - pad.b);
	const x = (i: number) => pad.l + (n <= 1 ? plotW / 2 : (i / (n - 1)) * plotW);
	const y = (v: number) => {
		const t = (v - lo) / (hi - lo || 1);
		return pad.t + (invert ? t : 1 - t) * plotH;
	};

	function path(points: LineSeries['points']): string {
		let d = '';
		let pen = false;
		points.forEach((p, i) => {
			if (p.y === null) {
				pen = false;
				return;
			}
			d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p.y).toFixed(1)} `;
			pen = true;
		});
		return d;
	}

	/** A point with nothing drawn either side of it would be a line of no length: it gets a dot. */
	function alone(points: LineSeries['points']): number[] {
		return points.flatMap((p, i) => (p.y !== null && points[i - 1]?.y == null && points[i + 1]?.y == null ? [i] : []));
	}

	const ticks = $derived.by(() => {
		const out: number[] = [];
		for (let t = Math.ceil(lo / step - 1e-9) * step; t <= hi + 1e-9 && out.length < 12; t += step) out.push(t);
		return out;
	});
	const xTicks = $derived.by(() => {
		if (n === 0) return [];
		const count = Math.min(n, Math.max(2, Math.floor(plotW / 110)));
		return Array.from({ length: count }, (_, k) => Math.round((k * (n - 1)) / Math.max(1, count - 1)));
	});
	const first = $derived(series[0]?.points ?? []);

	// Where each line ends, for its name; names that would sit on top of one another are moved apart.
	const ends = $derived.by(() => {
		const out = series.flatMap((s, si) => {
			let at = -1;
			s.points.forEach((p, i) => {
				if (p.y !== null) at = i;
			});
			return at < 0 ? [] : [{ si, label: s.label, tone: s.tone ?? 'moss', at, y: y(s.points[at].y ?? 0) }];
		});
		out.sort((a, b) => a.y - b.y);
		for (let i = 1; i < out.length; i++) if (out[i].y - out[i - 1].y < 15) out[i].y = out[i - 1].y + 15;
		const over = out.length ? out[out.length - 1].y - (height - pad.b) : 0;
		if (over > 0) for (const e of out) e.y -= over;
		return out;
	});

	// What the lines say, in words: where each stands now, and its lowest and highest.
	const said = $derived(
		series.flatMap((s) => {
			const real = s.points.filter((p): p is { x: string | number; y: number } => p.y !== null);
			if (!real.length) return [];
			const least = real.reduce((a, b) => (b.y < a.y ? b : a));
			const most = real.reduce((a, b) => (b.y > a.y ? b : a));
			const latest = real[real.length - 1];
			return [`${s.label}: ${format(latest.y)} at ${xLabel(latest.x)}; lowest ${format(least.y)} at ${xLabel(least.x)}, highest ${format(most.y)} at ${xLabel(most.x)}.`];
		})
	);

	function move(e: PointerEvent) {
		const rect = (e.currentTarget as SVGElement).getBoundingClientRect();
		const px = e.clientX - rect.left;
		if (n === 0 || px < pad.l - 10 || px > pad.l + plotW + 10) return (hover = null);
		hover = Math.max(0, Math.min(n - 1, Math.round(((px - pad.l) / plotW) * (n - 1))));
	}
	function key(e: KeyboardEvent) {
		if (!n) return;
		const at = hover ?? n - 1;
		const to = e.key === 'ArrowLeft' ? at - 1 : e.key === 'ArrowRight' ? at + 1 : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : null;
		if (to === null) return;
		e.preventDefault();
		hover = Math.max(0, Math.min(n - 1, to));
	}
	const readout = $derived(
		hover === null ? '' : `${xLabel(first[hover]?.x ?? '')}: ${series.map((s) => `${s.label} ${s.points[hover!]?.y == null ? 'nothing' : format(s.points[hover!].y ?? 0)}`).join(', ')}`
	);
</script>

{#if named && !atEnds && width}
	<div class="key" aria-hidden="true">
		{#each series as s, si (si)}<span><i class={s.tone ?? 'moss'} class:dashed={s.dashed}></i>{s.label}</span>{/each}
	</div>
{/if}
<div class="chart" bind:clientWidth={width} style:height="{height}px">
	{#if width && n}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
		<svg
			{width}
			{height}
			role="img"
			aria-label="{label}. {said.join(' ')}"
			tabindex="0"
			onpointermove={move}
			onpointerleave={() => (hover = null)}
			onkeydown={key}
			onfocus={() => (hover ??= n - 1)}
			onblur={() => (hover = null)}
		>
			{#each ticks as t, i (i)}
				<line class="grid" x1={pad.l} x2={pad.l + plotW} y1={y(t)} y2={y(t)} />
				<text class="tick" x={pad.l - 8} y={y(t) + 4} text-anchor="end">{format(t)}</text>
			{/each}
			{#if mark !== null && mark < n}<line class="moved" x1={x(mark)} x2={x(mark)} y1={pad.t} y2={height - pad.b} />{/if}
			{#each series as s, si (si)}
				<path d={path(s.points)} class="line {s.tone ?? 'moss'}" class:dashed={s.dashed} />
				{#each alone(s.points) as i (i)}<circle cx={x(i)} cy={y(s.points[i].y ?? 0)} r="2" class="lone {s.tone ?? 'moss'}" />{/each}
			{/each}
			{#if atEnds}
				{#each ends as e (e.si)}
					<text class="name {e.tone}" x={x(e.at) + 8} y={e.y + 4}>{e.label}</text>
				{/each}
			{/if}
			{#if hover !== null}
				<line class="guide" x1={x(hover)} x2={x(hover)} y1={pad.t} y2={height - pad.b} />
				{#each series as s, si (si)}
					{#if s.points[hover]?.y != null}
						<circle cx={x(hover)} cy={y(s.points[hover].y ?? 0)} r="4" class="dot {s.tone ?? 'moss'}" />
					{/if}
				{/each}
			{/if}
			{#each xTicks as i (i)}
				<text class="tick" x={x(i)} y={height - 6} text-anchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'}>{xLabel(first[i]?.x ?? '')}</text>
			{/each}
		</svg>
		{#if hover !== null}
			<div class="tip" style:left="{Math.min(Math.max(0, width - 180), Math.max(0, x(hover) + 12))}px">
				<strong>{xLabel(first[hover]?.x ?? '')}</strong>
				{#each series as s, si (si)}
					<span><i class={s.tone ?? 'moss'} class:dashed={s.dashed}></i>{s.label}: {s.points[hover]?.y == null ? '—' : format(s.points[hover].y ?? 0)}</span>
				{/each}
			</div>
		{/if}
	{/if}
</div>
<span class="visually-hidden" aria-live="polite">{readout}</span>

<style>
	.chart {
		position: relative;
		width: 100%;
	}
	svg {
		display: block;
		overflow: visible;
		touch-action: pan-y;
		border-radius: 6px;
	}
	.grid {
		stroke: var(--line);
		stroke-width: 1;
	}
	.moved {
		stroke: var(--ink-3);
		stroke-width: 1.25;
		stroke-dasharray: 2 4;
	}
	.tick {
		font-size: 11px;
		font-variant-numeric: tabular-nums;
		fill: var(--ink-3);
	}
	.line {
		fill: none;
		stroke-width: 1.75;
		stroke-linejoin: round;
		stroke-linecap: round;
	}
	.line.dashed {
		stroke-dasharray: 5 4;
	}
	.moss {
		stroke: var(--moss);
		color: var(--moss);
	}
	.ember {
		stroke: var(--ember);
		color: var(--ember);
	}
	.ink {
		stroke: var(--ink-3);
		color: var(--ink-3);
	}
	.quiet {
		stroke: var(--line-2);
		color: var(--line-2);
	}
	.lone {
		fill: currentColor;
		stroke: none;
	}
	.name {
		font-size: 12px;
		font-weight: 600;
		fill: currentColor;
		stroke: none;
	}
	.name.quiet {
		fill: var(--ink-3);
	}
	.dot {
		fill: var(--surface);
		stroke-width: 1.75;
	}
	.guide {
		stroke: var(--ink-3);
		stroke-width: 1;
		stroke-dasharray: 2 3;
	}
	.key {
		display: flex;
		flex-wrap: wrap;
		gap: 4px 16px;
		margin-bottom: 6px;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-2);
	}
	.key span,
	.tip span {
		display: flex;
		align-items: center;
		gap: 7px;
	}
	.key i,
	.tip i {
		width: 14px;
		height: 0;
		border-top: 2px solid currentColor;
	}
	.key i.dashed,
	.tip i.dashed {
		border-top-style: dashed;
	}
	.tip {
		position: absolute;
		top: 0;
		z-index: 2;
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 150px;
		max-width: 180px;
		padding: 8px 10px;
		border-radius: 10px;
		background: var(--surface);
		border: 1px solid var(--line);
		box-shadow: var(--shadow);
		font-size: 12.5px;
		pointer-events: none;
	}
	.tip span {
		color: var(--ink-2);
	}
</style>
