<script lang="ts">
	/**
	 * Explore: a chart of one's own. Any birds (up to six), any stretch of time, any of four
	 * measures, grouped by day, week, month or hour; with the numbers behind it and files to take
	 * away. The address keeps what was chosen, so a chart can be linked to.
	 */
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import EbirdDialog from '$components/EbirdDialog.svelte';
	import LineChart, { type LineSeries, type Tone } from '$components/insights/LineChart.svelte';
	import MoveNote from '$components/insights/MoveNote.svelte';
	import { movedAt } from '$lib/moved';
	import ResearchTrail from '$components/insights/ResearchTrail.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { api, type SpeciesItem } from '$lib/api';
	import { fold, hourLabel, number, plural, shiftDate, shortDate } from '$lib/format';
	import { byWeekOfYear, insights, type ExploreQuery, type ExploreResult, type Grouping, type Measure } from '$lib/insights';
	import { auth } from '$lib/auth.svelte';
	import { station } from '$lib/station.svelte';

	type Period = '30d' | '90d' | 'year' | '12m' | 'all' | 'custom';
	// Six birds at most, each its own line: three colours, then the same three dashed.
	const STYLES: { tone: Tone; dashed: boolean }[] = [
		{ tone: 'moss', dashed: false },
		{ tone: 'ember', dashed: false },
		{ tone: 'ink', dashed: false },
		{ tone: 'moss', dashed: true },
		{ tone: 'ember', dashed: true },
		{ tone: 'ink', dashed: true }
	];

	let birds = $state<SpeciesItem[]>([]);
	let chosen = $state<number[]>([]);
	let period = $state<Period>('90d');
	let from = $state('');
	let to = $state('');
	let measure = $state<Measure>('days');
	let by = $state<Grouping>('week');
	let yearOverYear = $state(false);
	let search = $state('');
	let picking = $state(false);
	let result = $state<ExploreResult | null>(null);
	let lastYear = $state<ExploreResult | null>(null);
	let loading = $state(false);
	let error = $state<string | null>(null);

	const today = $derived(station.info?.local_date ?? new Date().toISOString().slice(0, 10));
	const first = $derived(station.info?.first_listening_date ?? null);

	function range(): { from: string; to: string } {
		const end = shiftDate(today, -0);
		switch (period) {
			case '30d':
				return { from: shiftDate(end, -29), to: end };
			case '90d':
				return { from: shiftDate(end, -89), to: end };
			case 'year':
				return { from: `${end.slice(0, 4)}-01-01`, to: end };
			case '12m':
				return { from: shiftDate(end, -364), to: end };
			case 'all':
				return { from: first ?? shiftDate(end, -364), to: end };
			default:
				return { from: from || shiftDate(end, -89), to: to || end };
		}
	}

	async function run() {
		loading = true;
		error = null;
		const r = range();
		const q: ExploreQuery = { species: chosen, from: r.from, to: r.to, measure, by };
		try {
			if (yearOverYear) {
				const year = today.slice(0, 4);
				const prev = String(Number(year) - 1);
				const [now, before] = await Promise.all([
					insights.explore({ ...q, from: `${year}-01-01`, to: today, by: 'week' }),
					insights.explore({ ...q, from: `${prev}-01-01`, to: `${prev}-12-31`, by: 'week' })
				]);
				result = now;
				lastYear = before;
			} else {
				result = await insights.explore(q);
				lastYear = null;
			}
			const params = new URLSearchParams();
			if (chosen.length) params.set('species', chosen.join(','));
			params.set('period', period);
			if (period === 'custom') {
				params.set('from', r.from);
				params.set('to', r.to);
			}
			params.set('measure', measure);
			params.set('by', by);
			if (yearOverYear) params.set('compare', 'years');
			goto(`?${params}`, { replaceState: true, noScroll: true, keepFocus: true });
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		const p = page.url.searchParams;
		chosen = (p.get('species') ?? '').split(',').map(Number).filter(Boolean).slice(0, 6);
		period = (p.get('period') as Period) || '90d';
		from = p.get('from') ?? '';
		to = p.get('to') ?? '';
		measure = (p.get('measure') as Measure) || 'days';
		by = (p.get('by') as Grouping) || 'week';
		yearOverYear = p.get('compare') === 'years';
		api.species('count').then((v) => (birds = v.items));
		run();
	});

	function preset(name: 'compare' | 'hours' | 'years' | 'all') {
		yearOverYear = false;
		if (name === 'compare') {
			if (chosen.length < 2) chosen = birds.slice(0, 2).map((b) => b.species_id);
			measure = 'days';
			by = 'week';
			period = '12m';
		} else if (name === 'hours') {
			if (!chosen.length && birds.length) chosen = [birds[0].species_id];
			measure = 'rate';
			by = 'hour';
			period = '90d';
		} else if (name === 'years') {
			yearOverYear = true;
			if (chosen.length > 1) chosen = chosen.slice(0, 1);
			measure = chosen.length ? 'days' : 'days';
			by = 'week';
			period = 'year';
		} else {
			chosen = [];
			measure = 'days';
			by = 'month';
			period = 'all';
		}
		run();
	}

	function toggleBird(id: number) {
		chosen = chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id].slice(0, 6);
		search = '';
		picking = false;
		run();
	}

	const matches = $derived(
		search.trim() ? birds.filter((b) => fold(b.common_name).includes(fold(search.trim())) || fold(b.sci_name).includes(fold(search.trim()))).slice(0, 8) : birds.slice(0, 8)
	);
	const byId = $derived(Object.fromEntries(birds.map((b) => [b.species_id, b])));
	const percent = $derived(measure === 'days' && (chosen.length > 0 || yearOverYear) && !!result?.series[0] && result.series[0].key !== 'all');
	const fmt = $derived((v: number) => (percent ? `${Math.round(v * 100)}%` : number(Math.round(v * 10) / 10)));
	const xFmt = $derived((x: string | number) => {
		if (yearOverYear) {
			// Week x of this year starts on the Monday x weeks after the Monday on or before January 1.
			const jan1 = Date.UTC(Number(today.slice(0, 4)), 0, 1);
			const monday = jan1 - ((new Date(jan1).getUTCDay() + 6) % 7) * 86400000;
			return new Date(monday + Number(x) * 7 * 86400000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });
		}
		if (by === 'hour') return hourLabel(Number(x));
		if (by === 'month') return new Date(`${x}-15T12:00:00`).toLocaleDateString(undefined, { month: 'short', year: '2-digit' });
		return shortDate(String(x));
	});

	const series = $derived.by((): LineSeries[] => {
		if (!result) return [];
		if (yearOverYear && lastYear) {
			const a = result.series[0];
			const b = lastYear.series[0];
			if (!a || !b) return [];
			const year = Number(today.slice(0, 4));
			return [
				{ label: String(year), tone: 'moss', points: byWeekOfYear(a.points, year) },
				{ label: String(year - 1), tone: 'ink', dashed: true, points: byWeekOfYear(b.points, year - 1) }
			];
		}
		return result.series.map((s, i) => ({ label: s.label, ...STYLES[i % STYLES.length], points: s.points.map((p) => ({ x: p.x, y: p.y })) }));
	});

	const mark = $derived(yearOverYear || by === 'hour' ? null : movedAt((series[0]?.points ?? []).map((p) => p.x)));

	// The newest day, week or month is still filling up, so a single day can swing it.
	const partial = $derived.by(() => {
		if (!result || yearOverYear || !result.series.length) return '';
		const pts = result.series[0].points;
		const last = pts[pts.length - 1];
		if (!last || result.to !== today) return '';
		const sofar = `(${plural(last.n, 'listening day')} so far), so it can swing.`;
		if (by === 'day') return 'Today is still under way, so its values can swing.';
		if (by === 'week' && String(last.x) > shiftDate(today, -7)) return `This week is still under way ${sofar}`;
		if (by === 'month' && String(last.x) === today.slice(0, 7)) return `This month is still under way ${sofar}`;
		return '';
	});
	const tableRows = $derived.by(() => {
		if (!result || !series.length) return [];
		return series[0].points.map((p, i) => ({ x: p.x, values: series.map((s) => s.points[i]?.y ?? null), n: yearOverYear ? null : (result?.series[0]?.points[i]?.n ?? null) }));
	});
	const csvUrl = $derived(result ? insights.exploreCsvUrl({ species: chosen, from: result.from, to: result.to, measure, by }) : '#');
	const rawUrl = $derived(result ? insights.detectionsCsvUrl({ species: chosen, from: result.from, to: result.to }) : '#');
	// eBird takes birds a person identified, so only ones confirmed in Review go into its checklists.
	let ebirdOpen = $state(false);
	const measures: { key: Measure; label: string; hint: string }[] = [
		{ key: 'days', label: 'Days heard', hint: 'Share of listening days a bird was heard (all birds: species per day)' },
		{ key: 'visits', label: 'Visits', hint: 'Visits per listening day; calls with only a short gap between them are one visit' },
		{ key: 'detections', label: 'Detections', hint: 'Detections per listening day' },
		{ key: 'rate', label: 'Per hour', hint: 'Detections per listening hour' }
	];
</script>

<svelte:head><title>Explore the data · Insights · Wrennie</title></svelte:head>

{#if result}<EbirdDialog bind:open={ebirdOpen} from={result.from} to={result.to} />{/if}

<ResearchTrail title="Explore the data" />
<TopicHeader title="Explore the data" description="Any bird, any period, any measure. Every number is divided by listening time, so gaps compare fairly." />

<div class="flow">
	<div class="presets" role="group" aria-label="Start from">
		<button class="preset" type="button" onclick={() => preset('compare')}><Icon name="birds" size={18} /><span><strong>Compare birds</strong><small>Two or more, week by week</small></span></button>
		<button class="preset" type="button" onclick={() => preset('hours')}><Icon name="clock" size={18} /><span><strong>Hour by hour</strong><small>When a bird is heard</small></span></button>
		<button class="preset" type="button" onclick={() => preset('years')}><Icon name="calendar" size={18} /><span><strong>This year against last</strong><small>Week by week</small></span></button>
		<button class="preset" type="button" onclick={() => preset('all')}><Icon name="insights" size={18} /><span><strong>All birds by month</strong><small>Species per day</small></span></button>
	</div>

	<section class="panel choices" aria-label="What to show">
		<div class="choice-row">
			<div class="choice">
				<span class="overline">Birds</span>
				<div class="picked">
					{#each chosen as id, i (id)}
						{@const look = STYLES[i % STYLES.length]}
						<button class="pick" type="button" onclick={() => toggleBird(id)} aria-label="Remove {byId[id]?.common_name ?? 'bird'}">
							<i class={look.tone} class:dashed={look.dashed}></i>{byId[id]?.common_name ?? `#${id}`}<Icon name="x" size={13} />
						</button>
					{:else}
						<span class="all">All birds</span>
					{/each}
					{#if chosen.length < 6}
						<span class="finder">
							<Icon name="search" size={15} />
							<input
								bind:value={search}
								onfocus={() => (picking = true)}
								onblur={() => setTimeout(() => (picking = false), 150)}
								placeholder={chosen.length ? 'Add a bird' : 'Choose birds'}
								aria-label="Find a bird to add"
							/>
							{#if picking && matches.length}
								<span class="menu" role="listbox">
									{#each matches as b (b.species_id)}
										<button type="button" role="option" aria-selected={chosen.includes(b.species_id)} onmousedown={(e) => e.preventDefault()} onclick={() => toggleBird(b.species_id)}>
											<BirdArt sci={b.sci_name} size={28} radius={8} />{b.common_name}
											{#if chosen.includes(b.species_id)}<Icon name="check" size={14} />{/if}
										</button>
									{/each}
								</span>
							{/if}
						</span>
					{/if}
				</div>
			</div>
			<div class="choice">
				<span class="overline">Period</span>
				<div class="seg" role="group" aria-label="Period">
					{#each [['30d', '30 days'], ['90d', '90 days'], ['year', 'This year'], ['12m', '12 months'], ['all', 'All']] as [key, label] (key)}
						{@const on = period === key && !yearOverYear}
						<button type="button" class:on aria-pressed={on} onclick={() => ((period = key as Period), (yearOverYear = false), run())}>{label}</button>
					{/each}
					<button
						type="button"
						class:on={period === 'custom' && !yearOverYear}
						aria-pressed={period === 'custom' && !yearOverYear}
						onclick={() => ((period = 'custom'), (yearOverYear = false), run())}>Custom</button
					>
				</div>
				{#if period === 'custom'}
					<span class="dates">
						<input type="date" bind:value={from} max={to || today} min={first ?? undefined} onchange={run} aria-label="From" />
						<span>to</span>
						<input type="date" bind:value={to} min={from} max={today} onchange={run} aria-label="To" />
					</span>
				{/if}
			</div>
			<div class="choice">
				<span class="overline">Measure</span>
				<div class="seg" role="group" aria-label="Measure">
					{#each measures as m (m.key)}
						<button type="button" class:on={measure === m.key} aria-pressed={measure === m.key} title={m.hint} onclick={() => ((measure = m.key), run())}>{m.label}</button>
					{/each}
				</div>
			</div>
			<div class="choice">
				<span class="overline">Group by</span>
				<div class="seg" role="group" aria-label="Group by">
					{#each [['day', 'Day'], ['week', 'Week'], ['month', 'Month'], ['hour', 'Hour of day']] as [key, label] (key)}
						{@const on = by === key && !yearOverYear}
						<button type="button" class:on aria-pressed={on} onclick={() => ((by = key as Grouping), (yearOverYear = false), run())}>{label}</button>
					{/each}
				</div>
			</div>
		</div>
	</section>

	<section class="panel chart-panel" aria-live="polite">
		<div class="panel-head">
			<div>
				<h2>{yearOverYear ? `${today.slice(0, 4)} against ${Number(today.slice(0, 4)) - 1}` : (result?.unit ?? (error ? 'Nothing to show yet' : 'Loading…'))}</h2>
				{#if result && !yearOverYear}<span class="panel-note">{shortDate(result.from)}, {result.from.slice(0, 4)} to {shortDate(result.to)}, {result.to.slice(0, 4)}</span>{/if}
				{#if yearOverYear && result}<span class="panel-note">{result.unit}, week by week</span>{/if}
			</div>
			{#if auth.can('viewer')}
				<div class="downloads no-print">
					<a class="btn btn-line sm" href={csvUrl} download><Icon name="download" size={15} />Download CSV</a>
					<a class="btn btn-line sm" href={rawUrl} download title="Each detection in this period on its own line, for a spreadsheet">Every detection (CSV)</a>
					{#if auth.can('member')}
						<button
							class="btn btn-line sm"
							type="button"
							id="ebird"
							disabled={!result}
							onclick={() => (ebirdOpen = true)}
							title="Hourly checklists of the birds you’ve confirmed in Review, in eBird’s import format"
						>
							eBird checklists…
						</button>
					{/if}
				</div>
			{/if}
		</div>
		{#if error}
			<p class="panel-note">Couldn’t load this: {error}. <button class="again" type="button" onclick={run}>Try again</button></p>
		{:else if !result || (loading && !series.length)}
			<div class="skeleton" style="height: 280px; border-radius: 12px"></div>
		{:else if !series.length || series.every((s) => s.points.every((p) => p.y === null))}
			<p class="panel-note">The station wasn’t listening in this period, so there is nothing to draw. Choose a longer or a later one.</p>
		{:else}
			<div class:dim={loading}>
				<LineChart {series} {mark} height={300} format={fmt} xLabel={xFmt} label={yearOverYear ? `${result.unit}, this year against last` : result.unit} />
			</div>
			{#if partial}<p class="panel-note">{partial}</p>{/if}
			{#if mark !== null}<MoveNote />{/if}
			<details class="numbers">
				<summary>The numbers<Icon name="chevDown" size={14} /></summary>
				<div class="table-wrap">
					<table class="plain">
						<thead>
							<tr>
								<th>{yearOverYear ? 'Week' : by === 'hour' ? 'Hour' : by[0].toUpperCase() + by.slice(1)}</th>
								{#each series as s (s.label)}<th>{s.label}</th>{/each}
								{#if !yearOverYear}<th>Listening</th>{/if}
							</tr>
						</thead>
						<tbody>
							{#each tableRows as r, i (i)}
								<tr>
									<td>{xFmt(r.x)}</td>
									{#each r.values as v, k (k)}<td class:quiet={v === null}>{v === null ? 'Not listening' : fmt(v)}</td>{/each}
									{#if !yearOverYear}<td class="quiet">{r.n === null ? '' : plural(r.n, by === 'hour' ? 'hour' : 'day')}</td>{/if}
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</details>
		{/if}
	</section>
</div>

<style>
	/* Four charts to start from: a press sets the choices below. */
	.presets {
		display: grid;
		grid-template-columns: repeat(4, minmax(0, 1fr));
		gap: 12px;
	}
	.preset {
		display: flex;
		align-items: center;
		gap: 12px;
		min-height: 60px;
		padding: 10px 16px;
		border: 1px solid var(--line);
		border-radius: 16px;
		background: var(--surface);
		text-align: left;
		color: var(--moss-ink);
	}
	.preset:hover {
		border-color: var(--line-2);
		background: var(--sunken);
	}
	.preset span {
		display: flex;
		flex-direction: column;
		min-width: 0;
		color: var(--ink);
	}
	.preset strong {
		font-size: 14.5px;
		font-weight: 650;
	}
	.preset small {
		font-size: 13px;
		color: var(--ink-3);
	}
	.choices {
		gap: 20px;
	}
	.choice-row {
		display: flex;
		flex-wrap: wrap;
		gap: 18px 32px;
	}
	.choice {
		display: flex;
		flex-direction: column;
		gap: 8px;
		min-width: 0;
	}
	.picked {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
	}
	.pick {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		height: 36px;
		padding: 0 12px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink);
	}
	.pick:hover {
		background: var(--sunken);
	}
	/* The bird's line as the chart draws it: its colour, and dashed where its line is. */
	.pick i {
		width: 16px;
		border-top: 3px solid currentColor;
	}
	.pick i.dashed {
		border-top-style: dashed;
	}
	.pick i.moss {
		color: var(--moss);
	}
	.pick i.ember {
		color: var(--ember);
	}
	.pick i.ink {
		color: var(--ink-3);
	}
	.all {
		font-size: 14.5px;
		font-weight: 600;
		color: var(--ink-2);
	}
	.finder {
		position: relative;
		display: inline-flex;
		align-items: center;
		gap: 6px;
		height: 36px;
		padding: 0 12px;
		border: 1px dashed var(--line-2);
		border-radius: 999px;
		color: var(--ink-3);
	}
	.finder:focus-within {
		border-style: solid;
		border-color: var(--ink-3);
	}
	.finder input {
		width: 150px;
		border: 0;
		outline: 0;
		background: transparent;
		font-size: 14px;
		color: var(--ink);
	}
	.menu {
		position: absolute;
		top: 42px;
		left: 0;
		z-index: 10;
		display: flex;
		flex-direction: column;
		min-width: 270px;
		padding: 6px;
		border: 1px solid var(--line);
		border-radius: 14px;
		background: var(--surface);
		box-shadow: var(--shadow-lg);
	}
	.menu button {
		display: flex;
		align-items: center;
		gap: 10px;
		min-height: 44px;
		padding: 0 8px;
		border: 0;
		border-radius: 9px;
		background: transparent;
		text-align: left;
		font-size: 14px;
		color: var(--ink);
	}
	.menu button:hover {
		background: var(--sunken);
	}
	.dates {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
		font-size: 13.5px;
		color: var(--ink-3);
	}
	.dates input {
		height: 38px;
		padding: 0 10px;
		border: 1px solid var(--line-2);
		border-radius: 10px;
		background: var(--surface);
		color: var(--ink);
	}
	.downloads {
		display: flex;
		gap: 8px;
		flex-wrap: wrap;
	}
	.dim {
		opacity: 0.55;
		transition: opacity 0.2s ease;
	}
	.numbers summary {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		min-height: 32px;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-3);
		cursor: pointer;
		list-style: none;
	}
	.numbers summary::-webkit-details-marker {
		display: none;
	}
	.numbers summary:hover {
		color: var(--ink);
	}
	.numbers[open] summary :global(svg) {
		transform: rotate(180deg);
	}
	.table-wrap {
		max-height: 380px;
		overflow: auto;
		margin-top: 10px;
	}
	.table-wrap th {
		position: sticky;
		top: 0;
		background: var(--surface);
	}
	.again {
		padding: 0;
		border: 0;
		background: none;
		font: inherit;
		font-weight: 600;
		color: var(--moss-ink);
		text-decoration: underline;
		cursor: pointer;
	}
	@media (max-width: 1000px) {
		.presets {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
	}
	@media (max-width: 760px) {
		.pick,
		.finder,
		.downloads .btn {
			height: 44px;
		}
		.seg button {
			height: 40px;
		}
		.numbers summary {
			min-height: 44px;
		}
	}
	@media (max-width: 480px) {
		/* Two by two, without their pictures, so the choices and the chart are not a long way down. */
		.presets {
			gap: 8px;
		}
		.preset {
			padding: 10px 12px;
		}
		.preset :global(svg) {
			display: none;
		}
		/* A row of choices that runs to a second line is a box with corners, not a long pill. */
		.choices .seg {
			border-radius: 22px;
		}
	}
</style>
