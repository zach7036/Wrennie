<script lang="ts">
	/**
	 * The Patterns part of a bird's page: when in the year it is heard, how this year compares with
	 * last, how sure its IDs are and what kind of visitor it is. Each is said as a sentence first,
	 * with the chart that shows it underneath. The page loads the bird's insights once (its opening
	 * facts use them too) and hands them in.
	 */
	import Icon from '$components/Icon.svelte';
	import type { SpeciesDetail } from '$lib/api';
	import { clockTime, confidenceWord, fixed, longDate, number, plural, shortDate } from '$lib/format';
	import type { BirdInsights } from '$lib/insights';
	import { tips } from '$lib/tip';
	import BarChart from './BarChart.svelte';
	import LineChart from './LineChart.svelte';
	import MoveNote from './MoveNote.svelte';
	import { monthMoved } from '$lib/moved';

	let { d, data, error = null }: { d: SpeciesDetail; data: BirdInsights | null; error?: string | null } = $props();

	const name = $derived(d.species.common_name);

	const categoryText: Record<string, string> = {
		regular: 'A regular',
		seasonal: 'A seasonal visitor',
		irregular: 'Here now and then',
		occasional: 'An occasional visitor'
	};
	const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
	const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

	// The share of listening days it was heard, month by month, a line for each year.
	const shares = $derived.by(() => {
		if (!data) return [];
		const years = Object.keys(data.months).sort().reverse();
		return years.map((y, i) => ({
			label: y,
			tone: (i === 0 ? 'moss' : 'ink') as 'moss' | 'ink',
			dashed: i > 0,
			points: data.months[y].map((v, m) => ({ x: MONTHS[m], y: v }))
		}));
	});

	/** The month, in the newest year's line, in which another model began to name the birds. */
	const shareMark = $derived(shares.length ? monthMoved(Number(shares[0].label)) : null);

	const window = $derived.by(() => {
		const w = data?.window;
		if (!w) return null;
		if (w.basis === 'clock') {
			const t = clockTime; // on the reader's own clock
			return `Usually heard between ${t(w.early)} and ${t(w.late)}, most around ${t(w.middle)}.`;
		}
		const rel = (m: number) => {
			if (Math.abs(m) < 5) return 'sunrise';
			const h = Math.floor(Math.abs(m) / 60);
			const mm = Math.round(Math.abs(m) % 60);
			const span = h ? `${h} h${mm ? ` ${mm} min` : ''}` : `${mm} min`;
			return `${span} ${m < 0 ? 'before' : 'after'} sunrise`;
		};
		return `Usually heard from ${rel(w.early)} to ${rel(w.late)}; busiest around ${rel(w.middle)}.`;
	});

	/** "April 23": a day of the year, whichever year. */
	const dayOfYear = (monthDay: string) =>
		new Date(Date.UTC(2001, Number(monthDay.slice(0, 2)) - 1, Number(monthDay.slice(3)))).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'long', day: 'numeric' });
	const peak = $derived.by(() => {
		const p = data?.peak;
		if (!p || !p.available) return null;
		if (p.even) return `Heard about as often all year round (on ${Math.round(p.share * 100)}% of days)`;
		return `${dayOfYear(p.from)} to ${dayOfYear(p.to)}: heard on ${Math.round(p.share * 100)}% of days then, ${Math.round(p.year_share * 100)}% over the year`;
	});

	// How much of it there is: detections per listening day in each month, this year beside last.
	const monthly = $derived.by(() => {
		const years = Object.keys(d.monthly).sort().reverse();
		const cur = d.monthly[years[0]] ?? [];
		const prev = d.monthly[years[1]] ?? [];
		const max = Math.max(1, ...cur.map((v) => v ?? 0), ...prev.map((v) => v ?? 0));
		const thisMonth = Number(d.today.slice(5, 7)) - 1;
		const hasPrev = prev.some((v) => v !== null);
		const yearTotal = Object.values(d.calendar.days).reduce((a, b) => a + b, 0);
		const enough = yearTotal >= 10;
		// The months it was heard in this year, loudest and quietest (months the station didn't listen in say nothing).
		const heardIn = cur.map((v, i) => ({ v: v ?? 0, i })).filter((m) => cur[m.i] !== null && m.i <= thisMonth && m.v > 0);
		const loud = heardIn.length ? heardIn.reduce((a, b) => (b.v > a.v ? b : a)) : null;
		const quiet = heardIn.length >= 3 ? heardIn.reduce((a, b) => (b.v < a.v ? b : a)) : null;
		let against = hasPrev ? '' : 'Last year appears alongside once the station has a year of history.';
		if (hasPrev) {
			let a = 0;
			let b = 0;
			cur.forEach((v, i) => {
				if (v !== null && prev[i] !== null && i <= thisMonth) {
					a += v;
					b += prev[i] ?? 0;
				}
			});
			if (a && b) {
				const pct = Math.round((a / b - 1) * 100);
				against = pct === 0 ? 'Right in line with last year so far.' : `This year is running ${Math.abs(pct)}% ${pct > 0 ? 'ahead of' : 'behind'} last year.`;
			}
		}
		return {
			years,
			hasPrev,
			enough,
			yearTotal,
			against,
			loud: enough && loud ? { month: MONTH_NAMES[loud.i], a: loud.v } : null,
			quiet: enough && quiet && loud && quiet.i !== loud.i ? { month: MONTH_NAMES[quiet.i], a: quiet.v } : null,
			bars: cur.map((v, i) => ({
				label: MONTHS[i][0],
				cur: v === null ? 0 : (v / max) * 124,
				prev: prev[i] === null || prev[i] === undefined ? 0 : ((prev[i] ?? 0) / max) * 124,
				now: i === thisMonth,
				said: `${v === null ? 'Not listening' : `${v} a day`}\n${MONTH_NAMES[i]} ${years[0] ?? ''}${hasPrev && prev[i] !== null && prev[i] !== undefined ? `\nLast year: ${prev[i]} a day` : ''}`
			}))
		};
	});

	const confBars = $derived(
		(data?.confidence.bins ?? []).map((b) => ({ label: fixed(b.from, 2), value: b.events, tone: (b.from >= 0.9 ? 'moss' : 'quiet') as 'moss' | 'quiet' }))
	);

	// Its busiest day this year, from the same days the calendar on the page is drawn from.
	const busiest = $derived.by(() => {
		const days = Object.entries(d.calendar.days);
		if (days.length < 5) return null;
		const [date, n] = days.reduce((a, b) => (b[1] > a[1] ? b : a));
		return { date, n };
	});
</script>

<div class="patterns">
	<section class="card pane" aria-labelledby="pt-year">
		<h2 class="overline" id="pt-year">When in the year{data?.peak.available && !data.peak.even && data.peak.now ? ' · at its peak now' : ''}</h2>
		{#if error}
			<p class="plain">Couldn’t load this: {error}</p>
		{:else if !data}
			<div class="skeleton" style="height: 230px"></div>
		{:else}
			{#if peak}
				<p class="finding-line" id="peak">{peak}.</p>
			{:else if !data.peak.available}
				<p class="plain" id="peak">
					Its peak weeks aren’t known yet. Named once the station has listened through most of a year ({data.peak.weeks} of {data.peak.needed} weeks so far).
				</p>
			{/if}
			{#if shares.length}
				<LineChart series={shares} mark={shareMark} height={170} yMin={0} yMax={1} format={(v) => `${Math.round(v * 100)}%`} label="{name}, share of days heard by month" />
				<p class="caption">The share of the days the station listened that it was heard on, month by month.</p>
				{#if shareMark !== null}<MoveNote />{/if}
			{/if}
		{/if}
	</section>

	<section class="card pane" aria-labelledby="pt-months">
		<div class="pane-head">
			<h2 class="overline" id="pt-months">How much of it there is</h2>
			{#if monthly.hasPrev}
				<div class="key">
					<span><i class="k-cur"></i>{monthly.years[0]}</span>
					<span><i class="k-prev"></i>{monthly.years[1]}</span>
				</div>
			{/if}
		</div>
		{#if !monthly.enough}
			<p class="plain">Not enough detections yet to chart through the year ({plural(monthly.yearTotal, 'detection')} this year).</p>
		{:else if monthly.loud}
			<p class="finding-line">
				Loudest in <strong>{monthly.loud.month}</strong>{#if monthly.quiet}, quietest in <strong>{monthly.quiet.month}</strong>{/if}.
			</p>
		{/if}
		<div class="months-chart" aria-hidden="true" class:faded={!monthly.enough} use:tips>
			{#each monthly.bars as m, i (i)}
				<div class="mcol" data-tip={m.said}>
					{#if monthly.hasPrev}<span class="prev" style:height="{m.prev}px"></span>{/if}
					<span class="cur" class:now={m.now} style:height="{m.cur}px"></span>
				</div>
			{/each}
		</div>
		<div class="axis" aria-hidden="true">
			{#each monthly.bars as m, i (i)}<span>{m.label}</span>{/each}
		</div>
		<p class="caption">
			Detections per listening day in each month{monthly.loud ? ` (${number(monthly.loud.a)} a day in ${monthly.loud.month})` : ''}. {monthly.against}
		</p>
	</section>

	<section class="card pane" aria-labelledby="pt-sure">
		<h2 class="overline" id="pt-sure">How sure the IDs are</h2>
		{#if error}
			<p class="plain">Couldn’t load this: {error}</p>
		{:else if !data}
			<div class="skeleton" style="height: 150px"></div>
		{:else}
			{#if data.confidence.median !== null}
				<p class="finding-line">
					Usually <strong>{confidenceWord(data.confidence.median).toLowerCase()}</strong>: half its detections score {fixed(data.confidence.median, 2)} or
					better.
				</p>
			{/if}
			<BarChart bars={confBars} height={90} showValues />
			<p class="caption">Every detection of it, by the score BirdNET gave it.</p>
		{/if}
	</section>

	<section class="card pane" aria-labelledby="pt-habits">
		<h2 class="overline" id="pt-habits">Its habits here</h2>
		{#if error}
			<p class="plain">Couldn’t load this: {error}</p>
		{:else if !data}
			<div class="skeleton" style="height: 150px"></div>
		{:else}
			<dl class="kv habits">
				{#if data.category}
					<div><dt>What kind of visitor</dt><dd>{categoryText[data.category]}</dd></div>
				{/if}
				{#if data.streak}
					<div>
						<dt>Longest streak</dt>
						<dd>
							{plural(data.streak.longest, 'day')} ({shortDate(data.streak.from)} to {shortDate(data.streak.to)}){data.streak.current > 1
								? `; ${data.streak.current} in a row now`
								: ''}
						</dd>
					</div>
				{/if}
				{#if window}<div><dt>When it sings</dt><dd>{window}</dd></div>{/if}
				{#if busiest}
					<div><dt>Busiest day this year</dt><dd>{plural(busiest.n, 'detection')} on {shortDate(busiest.date)}</dd></div>
				{/if}
			</dl>
			{#if data.seasons.length > 1 || data.seasons.some((s) => s.arrival)}
				<div class="stays">
					<h3>Stays at your station</h3>
					<ol>
						{#each [...data.seasons].reverse() as s (s.start)}
							<li>
								<span class="span">{longDate(s.start)}, {s.start.slice(0, 4)} – {s.departed ? `${longDate(s.end)}, ${s.end.slice(0, 4)}` : 'now'}</span>
								<span class="stay-note">
									heard on {plural(s.days, 'day')}{#if s.delta_days !== null}; arrived {s.delta_days === 0 ? 'the same day as' : `${plural(Math.abs(s.delta_days), 'day')} ${s.delta_days < 0 ? 'earlier than' : 'later than'}`} the year before{/if}{#if !s.reliable && s.arrival}; may have arrived sooner{/if}
								</span>
							</li>
						{/each}
					</ol>
				</div>
			{/if}
		{/if}
	</section>
</div>

<a class="more-link explore" href="/insights/explore?species={d.species.species_id}&period=12m&measure=days&by=week">
	Compare the {name} with other birds in Explore<Icon name="arrowRight" size={15} />
</a>

<style>
	.patterns {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 20px;
		align-items: start;
	}
	.pane {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 24px 26px;
		min-width: 0;
	}
	.pane-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	.finding-line {
		max-width: 30ch;
		font-size: 23px;
	}
	.plain {
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.caption {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.key {
		display: flex;
		gap: 14px;
		font-size: 12.5px;
		color: var(--ink-2);
	}
	.key span {
		display: flex;
		align-items: center;
		gap: 6px;
	}
	.key i {
		width: 10px;
		height: 10px;
		border-radius: 3px;
	}
	.k-cur {
		background: var(--moss);
	}
	.k-prev {
		background: var(--line-2);
	}
	.months-chart {
		display: grid;
		grid-template-columns: repeat(12, minmax(0, 1fr));
		gap: 6px;
		height: 124px;
		align-items: end;
	}
	.months-chart.faded {
		opacity: 0.45;
	}
	.mcol {
		display: flex;
		align-items: flex-end;
		justify-content: center;
		gap: 2px;
		height: 100%;
	}
	.mcol span {
		flex: 1 1 0;
		max-width: 14px;
		border-radius: 3px 3px 1px 1px;
	}
	.mcol .prev {
		background: var(--line-2);
	}
	.mcol .cur {
		background: var(--heat-3);
	}
	.mcol .cur.now {
		background: var(--moss);
	}
	.axis {
		display: grid;
		grid-template-columns: repeat(12, minmax(0, 1fr));
		margin-top: -8px;
		text-align: center;
		font-size: 11.5px;
		color: var(--ink-3);
	}
	.habits dt {
		flex: 0 0 150px;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.habits dd {
		margin: 0;
		font-size: 14.5px;
		line-height: 1.45;
	}
	.habits > div {
		align-items: baseline;
	}
	.stays {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding-top: 14px;
		border-top: 1px solid var(--line);
	}
	.stays h3 {
		font-size: 15px;
	}
	.stays ol {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.stays li {
		display: flex;
		flex-wrap: wrap;
		gap: 2px 10px;
		font-size: 14px;
	}
	.span {
		font-weight: 600;
	}
	.stay-note {
		color: var(--ink-3);
	}
	.explore {
		margin-top: 20px;
		white-space: normal;
	}
	@media (max-width: 900px) {
		.patterns {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	@media (max-width: 760px) {
		.pane {
			padding: 18px;
		}
		.finding-line {
			font-size: 21px;
		}
		.habits > div {
			flex-direction: column;
			align-items: flex-start;
			gap: 2px;
		}
		.habits dt {
			flex: none;
		}
		.explore {
			min-height: 44px;
		}
	}
</style>
