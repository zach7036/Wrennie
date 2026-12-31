<script lang="ts">
	/**
	 * Reports: a week (Monday to Sunday), a month or a year at the station, set against the one
	 * before. The address says which (?period=week&day=2026-09-21), so a report can be linked to:
	 * the weekly alert links to its own.
	 */
	import BirdArt from '$components/BirdArt.svelte';
	import Icon from '$components/Icon.svelte';
	import BarChart from '$components/insights/BarChart.svelte';
	import MoveNote from '$components/insights/MoveNote.svelte';
	import { movedAt } from '$lib/moved';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { choices } from '$lib/address.svelte';
	import { hourLabel, longDate, monthYear, number, plural, shortDate } from '$lib/format';
	import { insights, type Report, type ReportPeriod } from '$lib/insights';

	const PERIODS: { value: ReportPeriod; label: string }[] = [
		{ value: 'week', label: 'Week' },
		{ value: 'month', label: 'Month' },
		{ value: 'year', label: 'Year' }
	];

	let data = $state<Report | null>(null);
	let error = $state<string | null>(null);
	let loading = $state(false);

	// Which report: kept in the address, so Back leaves the page in one press and a link opens its own.
	const picked = choices({ period: 'week' as ReportPeriod, day: '' as string }, { period: ['week', 'month', 'year'] });
	const period = $derived(picked.value.period);
	const day = $derived(/^\d{4}-\d{2}-\d{2}$/.test(picked.value.day) ? picked.value.day : undefined);

	// Whenever the address names another period, fetch it (the latest asked for wins).
	let asked = 0;
	$effect(() => {
		const mine = ++asked;
		loading = true;
		insights.report(period, day).then(
			(v) => {
				if (mine !== asked) return;
				data = v;
				error = null;
				loading = false;
			},
			(e) => {
				if (mine !== asked) return;
				error = e instanceof Error ? e.message : String(e);
				loading = false;
			}
		);
	});

	function show(to: ReportPeriod, which?: string | null) {
		picked.set({ period: to, day: which ?? '' });
	}

	const word = $derived(period);
	const monthDay = (iso: string) => {
		const [y, m, d] = iso.split('-').map(Number);
		return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'long', day: 'numeric' });
	};
	const weekday = (iso: string) => {
		const [y, m, d] = iso.split('-').map(Number);
		return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, { timeZone: 'UTC', weekday: 'long' });
	};
	/** A stretch of days by name: "September 21 – 27", "September 28 – October 4", "September", "2026". One
	 * that runs over New Year says both years, "December 28, 2026 – January 3, 2027", also where the year
	 * is otherwise left out. */
	function stretch(first: string, last: string, kind: ReportPeriod, withYear = true): string {
		const year = first.slice(0, 4);
		if (kind === 'year') return year;
		if (last.slice(0, 4) !== year) return `${monthDay(first)}, ${year} – ${monthDay(last)}, ${last.slice(0, 4)}`;
		if (kind === 'month' && first.slice(8) === '01' && last.slice(0, 7) === first.slice(0, 7) && Number(last.slice(8)) >= 28)
			return withYear ? monthYear(first) : monthYear(first).replace(/,?\s*\d{4}$/, '');
		const sameMonth = first.slice(0, 7) === last.slice(0, 7);
		const range = first === last ? monthDay(first) : sameMonth ? `${monthDay(first)} – ${Number(last.slice(8))}` : `${monthDay(first)} – ${monthDay(last)}`;
		return withYear ? `${range}, ${last.slice(0, 4)}` : range;
	}

	const title = $derived(data ? stretch(data.first, data.last, data.period) : '');
	const sub = $derived.by(() => {
		const r = data;
		if (!r) return '';
		const listened =
			r.now.listening_days === 0
				? `The station wasn’t listening ${r.complete ? `that ${word}` : `yet this ${word}`}.`
				: `Listened on ${number(r.now.listening_days)} of ${plural(r.now.days, 'day')}${r.complete ? '' : ` so far (through ${r.through === r.today ? 'today' : longDate(r.through)})`}.`;
		if (!r.before) return listened;
		const against = r.complete
			? `Compared with the ${word} before (${stretch(r.before.first, r.before.last, r.period, false)}).`
			: `Compared with the same days of the ${word} before (${stretch(r.before.first, r.before.last, 'week', false)})${r.over && r.over.last < r.through ? '. Today isn’t compared yet because it isn’t over' : ''}.`;
		return `${listened} ${against}`;
	});

	/** "2 more than", "3 fewer than" or "the same as": how a count moved. */
	const moved = (now: number, was: number) => (now === was ? 'The same as' : `${number(Math.abs(now - was))} ${now > was ? 'more than' : 'fewer than'}`);
	const percent = (now: number | null, was: number | null) => {
		if (now === null || was === null || !was) return null;
		const p = Math.round(((now - was) / was) * 100);
		return p === 0 ? 'The same as' : `${Math.abs(p)}% ${p > 0 ? 'more than' : 'fewer than'}`;
	};

	const mark = $derived(movedAt(data?.months ? data.months.map((m) => m.month) : (data?.days ?? []).map((d) => d.date)));
	const bars = $derived.by(() => {
		const r = data;
		if (!r) return [];
		if (r.months)
			return r.months.map((m) => ({
				label: new Date(Date.UTC(Number(m.month.slice(0, 4)), Number(m.month.slice(5)) - 1, 1)).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'short' }),
				value: m.species,
				title: `${monthYear(`${m.month}-01`)}: ${m.species === null ? 'not listening' : `${m.species} species`}`
			}));
		return (r.days ?? []).map((d) => ({
			label: r.period === 'week' ? weekday(d.date).slice(0, 3) : String(Number(d.date.slice(8))),
			value: d.species,
			empty: d.to_come,
			title: `${longDate(d.date)}: ${d.to_come ? 'still to come' : d.species === null ? 'not listening' : `${d.species} species`}`
		}));
	});
	const listened = $derived(data?.now.listening_days ?? 0);
	const when = $derived(data?.complete ? `that ${word}` : `yet this ${word}`);
</script>

<svelte:head><title>{title ? `${title} · ` : ''}Reports · Insights · Wrennie</title></svelte:head>

<TopicHeader title={title || 'Reports'} description={sub || 'A summary of a week, a month or a year, compared with the one before.'}>
	<div class="seg" role="group" aria-label="How long a stretch">
		<!-- Week, Month and Year each open the one under way now: this week, this month, this year.
		     (They used to carry the day being looked at across, so from this year the week opened was
		     the one January 1 fell in, a year back: its owner took it for a fault. The
		     arrows are how to go back.) -->
		{#each PERIODS as p (p.value)}
			<button type="button" class:on={period === p.value} aria-pressed={period === p.value} onclick={() => show(p.value)}>{p.label}</button>
		{/each}
	</div>
	<span class="steps">
		<button class="btn btn-line btn-icon" type="button" disabled={!data?.previous} onclick={() => show(period, data?.previous)} aria-label="The {word} before">
			<Icon name="chevLeft" size={18} />
		</button>
		<button class="btn btn-line btn-icon" type="button" disabled={!data?.next} onclick={() => show(period, data?.next)} aria-label="The {word} after">
			<Icon name="chevRight" size={18} />
		</button>
	</span>
	<button class="btn btn-line" id="print" type="button" onclick={() => window.print()}><Icon name="download" size={16} />Print</button>
</TopicHeader>

{#if error}
	<p class="card say-so">Couldn’t load the report: {error}</p>
{:else if !data}
	<div class="skeleton" style="height: 420px; border-radius: 22px" aria-hidden="true"></div>
{:else}
	<div class="report flow" class:loading aria-busy={loading}>
		{#if !data.now.species}
			<p class="card say-so">
				{listened ? `No bird was counted ${when}.` : `There’s nothing to report. The station wasn’t listening ${when}.`}
				{#if !data.complete}This {word} isn’t over yet. The report fills in as the station hears birds.{/if}
			</p>
		{:else}
			<div class="kpis card">
				<div class="kpi">
					<span class="overline">Species heard</span>
					<span class="figure">{number(data.now.species)}</span>
					{#if data.before && data.over}<span class="delta">{moved(data.over.species, data.before.species)} the {word} before</span>{/if}
				</div>
				<div class="kpi">
					<!-- (On a first day there is no whole day to average yet.) -->
					<span class="overline">{data.now.per_day === null ? 'Detections so far' : 'Detections a day'}</span>
					<span class="figure">{number(data.now.per_day === null ? data.now.detections : Math.round(data.now.per_day))}</span>
					{#if data.now.per_day === null}
						<span class="delta">{data.complete ? 'in all' : 'today'}</span>
					{:else if data.before && percent(data.now.per_day, data.before.per_day)}
						<span class="delta">{percent(data.now.per_day, data.before.per_day)} the {word} before</span>
					{:else}
						<span class="delta">{number(data.now.detections)} in all</span>
					{/if}
				</div>
				<div class="kpi">
					<span class="overline">New to the yard</span>
					<span class="figure">{number(data.new.length)}</span>
					<span class="delta">{data.back.length ? `and ${plural(data.back.length, 'bird')} back after time away` : 'never heard here before'}</span>
				</div>
				{#if data.busiest_day}
					<a class="kpi" href="/journal/{data.busiest_day.date}">
						<span class="overline">Busiest day</span>
						<span class="figure words">{data.period === 'week' ? weekday(data.busiest_day.date) : shortDate(data.busiest_day.date)}</span>
						<span class="delta">{data.busiest_day.species} species</span>
					</a>
				{/if}
				{#if data.peak_hour}
					<div class="kpi">
						<span class="overline">Busiest hour</span>
						<span class="figure words">{hourLabel(data.peak_hour.hour)}</span>
						<span class="delta">{Math.round(data.peak_hour.share * 100)}% of detections</span>
					</div>
				{/if}
			</div>

			<section class="panel" aria-labelledby="by-day">
				<div class="panel-head">
					<div>
						<h2 id="by-day">{data.months ? 'Month by month' : 'Day by day'}</h2>
						<span class="panel-note">Species heard{data.months ? ' each month' : ' each day'}. A gray mark means the station wasn’t listening.</span>
					</div>
				</div>
				<BarChart
					{bars}
					{mark}
					height={130}
					format={(v) => String(Math.round(v))}
					showValues={bars.length <= 12}
					labelEvery={bars.length > 16 ? 2 : 1}
					label="Species heard {data.months ? 'each month' : 'each day'}"
				/>
				{#if mark !== null}<MoveNote />{/if}
			</section>

			<div class="side-by-side main-first">
				<section class="panel" aria-labelledby="birds">
					<div class="panel-head">
						<div><h2 id="birds">Birds heard</h2><span class="panel-note">Ranked by the number of days each was heard</span></div>
					</div>
					<table class="birds plain">
						<thead>
							<tr>
								<th scope="col">Bird</th>
								<th scope="col">Heard on</th>
								{#if data.before}<th scope="col">The {word} before</th>{/if}
								<th scope="col" class="hide-narrow">Detections</th>
							</tr>
						</thead>
						<tbody>
							{#each data.birds as b (b.species_id)}
								{@const up = b.days_before !== null && b.days_over > b.days_before}
								{@const down = b.days_before !== null && b.days_over < b.days_before}
								<tr>
									<th scope="row">
										<a class="bird" href="/birds/{b.species_id}">
											<BirdArt sci={b.sci_name} size={32} radius={9} />
											<span class="bird-name">{b.common_name}</span>
											{#if b.new}<span class="chip chip-new">New</span>{/if}
										</a>
									</th>
									<td class="days">
										{plural(b.days, 'day')}{#if up || down}<span class="trend" class:down><Icon name="arrowUp" size={13} weight={2.2} /></span><span class="visually-hidden"
												>, {up ? 'more' : 'fewer'} than before</span
											>{/if}
									</td>
									{#if data.before}<td class="quiet">{b.days_before === null ? 'Not heard' : plural(b.days_before, 'day')}</td>{/if}
									<td class="hide-narrow">{number(b.detections)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
					{#if data.birds_total > data.birds.length}
						<p class="panel-note">And {plural(data.birds_total - data.birds.length, 'more bird')}, each heard on {plural(data.birds[data.birds.length - 1].days, 'day')} or fewer.</p>
					{/if}
				</section>

				<section class="panel comings" aria-labelledby="comings">
					<h2 class="section-title" id="comings">Who came and went</h2>
					<div>
						<h3 class="overline" id="new">New to the yard</h3>
						{#if data.new.length}
							<ul class="list">
								{#each data.new as b (b.species_id)}
									<li><a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a><span class="when">{shortDate(b.date)}</span></li>
								{/each}
							</ul>
						{:else}
							<p class="panel-note">No bird was heard here for the first time {when}.</p>
						{/if}
					</div>
					{#if data.back.length}
						<div>
							<h3 class="overline" id="back">Back after {data.back_after_days} days or more away</h3>
							<ul class="list">
								{#each data.back as b (b.species_id)}
									<li><a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a><span class="when">{shortDate(b.date)}, after {plural(b.days_away, 'day')}</span></li>
								{/each}
							</ul>
						</div>
					{/if}
					{#if data.every_day.length}
						<div>
							<h3 class="overline" id="every-day">Heard on every day the station listened</h3>
							<p class="names">
								{#each data.every_day as b, i (b.species_id)}<a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a>{i < data.every_day.length - 1 ? ', ' : ''}{/each}
							</p>
						</div>
					{/if}
					{#if data.missing.length}
						<div>
							<h3 class="overline" id="missing">Regulars from the {word} before, not heard {when}</h3>
							<ul class="list">
								{#each data.missing as b (b.species_id)}
									<li><a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a><span class="when">{plural(b.days_before, 'day')} before</span></li>
								{/each}
							</ul>
						</div>
					{/if}
				</section>
			</div>

			<p class="panel-note">
				Birds are ranked by days instead of detections, so a bird that calls nonstop doesn’t take over the
					list.{data.complete ? '' : ` This ${word} isn’t over yet, so it’s compared with the same part of the ${word} before.`}
			</p>
			{#if data.period === 'year'}
				<p class="see-also">
					<a class="more-link" href="/insights/year?year={data.first.slice(0, 4)}">Year &amp; records<Icon name="arrowRight" size={15} /></a> shows the birds that stood out.
				</p>
			{/if}
		{/if}
	</div>
{/if}

<style>
	.steps {
		display: inline-flex;
		gap: 6px;
	}
	.report.loading {
		opacity: 0.6;
	}
	/* The report's numbers in one strip: each with what it counts above it and how it moved below. */
	.kpis {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
		overflow: hidden;
	}
	.kpi {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 20px 22px;
		color: var(--ink);
		/* A hairline to the left and above every cell; the strip's own edge hides the outer ones. */
		margin: -1px 0 0 -1px;
		border-left: 1px solid var(--line);
		border-top: 1px solid var(--line);
	}
	a.kpi:hover .figure {
		color: var(--moss-ink);
	}
	.kpi .figure.words {
		font-size: 24px;
		line-height: 30px;
		letter-spacing: -0.02em;
	}
	.delta {
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.bird {
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
		color: var(--ink);
	}
	.bird .bird-name {
		font-size: 16px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	/* The name takes the room that is left and shortens to fit it, so the rest stays on the page. */
	.birds tbody th {
		width: 100%;
		max-width: 0;
	}
	.birds td {
		white-space: nowrap;
	}
	.trend {
		display: inline-grid;
		margin-left: 6px;
		vertical-align: -2px;
		color: var(--moss-ink);
	}
	.trend.down {
		color: var(--ember);
		transform: rotate(180deg);
	}
	.comings {
		gap: 20px;
	}
	.comings h3 {
		margin-bottom: 6px;
	}
	.list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}
	.list li {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 12px;
		padding: 7px 0;
		border-top: 1px solid var(--line);
	}
	.list a,
	.names a {
		font-size: 16px;
		color: var(--ink);
	}
	.list a:hover,
	.names a:hover {
		color: var(--moss-ink);
	}
	.when {
		color: var(--ink-2);
		font-size: 13.5px;
		text-align: right;
	}
	.names {
		line-height: 1.6;
	}
	.see-also {
		font-size: 14px;
		color: var(--ink-2);
	}
	@media (max-width: 560px) {
		/* A phone has room for the name and the days; the detections are a tap away on the bird's page. */
		.hide-narrow {
			display: none;
		}
		.kpis {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
		/* The first number has the top of the strip to itself, and the other four pair up under it. */
		.kpi:first-child {
			grid-column: 1 / -1;
		}
		.kpi {
			padding: 16px;
		}
		/* A name runs to a second line here rather than being cut short: two wrens must not look alike. */
		.bird .bird-name {
			overflow: visible;
			white-space: normal;
		}
		.kpi .figure.words {
			font-size: 20px;
		}
	}
</style>
