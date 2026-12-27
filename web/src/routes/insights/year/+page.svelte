<script lang="ts">
	/**
	 * Year & records: how the list grew, the birds and days that stood out, and how many species
	 * were heard month by month (or day by day, lately). The address says which year (?year=2025);
	 * without one it is the year under way.
	 */
	import BirdArt from '$components/BirdArt.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import BarChart from '$components/insights/BarChart.svelte';
	import LineChart from '$components/insights/LineChart.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { choices } from '$lib/address.svelte';
	import { number, plural, shortDate } from '$lib/format';
	import { insights, yardListByDay, type EmptyYear, type RecordsTopic, type SpeciesRef, type TrendsTopic, type YearPage } from '$lib/insights';
	import { station } from '$lib/station.svelte';
	import { yearImage } from '$lib/yearImage';

	const picked = choices({ year: 0 as number, by: 'month' as 'month' | 'day' }, { by: ['month', 'day'] });

	let data = $state<YearPage | EmptyYear | null>(null);
	let records = $state<RecordsTopic | null>(null);
	let trends = $state<TrendsTopic | null>(null);
	let error = $state<string | null>(null);
	let sharing = $state(false);
	let shareNote = $state<string | null>(null);

	let asked = 0;
	$effect(() => {
		const wanted = picked.value.year >= 2000 && picked.value.year <= 2100 ? picked.value.year : undefined;
		const mine = ++asked;
		insights.year(wanted).then(
			(v) => mine === asked && ((data = v), (error = null)),
			(e) => mine === asked && (error = e instanceof Error ? e.message : String(e))
		);
	});
	// The list and the station's records are the same whichever year is shown: asked for once.
	$effect(() => {
		insights.records().then(
			(v) => (records = v),
			() => {}
		);
	});
	// Day by day is about the last weeks, so it is only asked for when it is wanted.
	$effect(() => {
		if (picked.value.by === 'day' && !trends)
			insights.trends().then(
				(v) => (trends = v),
				() => {}
			);
	});

	const y = $derived(data && !data.empty ? data : null);
	const years = $derived(data?.years ?? []);
	const older = $derived(data ? years.filter((v) => v < data!.year)[0] : undefined);
	const newer = $derived(data ? [...years].reverse().find((v) => v > data!.year) : undefined);
	const show = (year: number) => picked.set({ year: year === years[0] ? 0 : year, by: 'month' });

	// How the list grew, a point a day: to today in the year under way, to its last day in a year gone by.
	const growth = $derived.by(() => {
		if (!records || !y) return [];
		const end = y.current ? (station.info?.local_date ?? records.today) : `${y.year}-12-31`;
		return yardListByDay(
			records.yard_list.curve.filter((p) => p.date <= end),
			end
		);
	});
	const listed = $derived(growth.length ? growth[growth.length - 1].y : (records?.yard_list.total ?? null));
	const newest = $derived(y && records ? (records.firsts.find((f) => f.date.startsWith(String(y.year))) ?? null) : null);
	/** A day on the line chart: with its year where the list began in an earlier one. */
	const chartDay = (x: string | number) => {
		const iso = String(x);
		return growth.length && growth[0].x.slice(0, 4) !== growth[growth.length - 1].x.slice(0, 4) ? `${shortDate(iso)}, ${iso.slice(0, 4)}` : shortDate(iso);
	};

	type Tile = { key: string; title: string; name: string; detail: string; href: string; bird?: SpeciesRef; icon?: IconName };
	const RECORD_ICON: Record<string, IconName> = { biggest_day: 'calendar', busiest_hour: 'clock', streak: 'loop', early_bird: 'sunrise' };
	// The birds that stood out in the year, then the days: the station's records in the year under
	// way, the year's own busiest day in one gone by.
	const tiles = $derived.by((): Tile[] => {
		if (!y) return [];
		const out: Tile[] = [];
		const bird = (key: string, title: string, b: SpeciesRef, detail: string) => out.push({ key, title, bird: b, name: b.common_name, detail, href: `/birds/${b.species_id}` });
		if (y.top) bird('top', 'Heard on the most days', y.top, `${number(y.top.days)} of ${plural(y.listening_days, 'day')} of listening`);
		const rare = y.champions.rarest;
		if (rare) bird('rarest', 'Rarest find', rare, `${shortDate(rare.date)}. ${rare.confirmed ? 'Confirmed by you' : 'Identified by BirdNET'}`);
		const dawn = y.champions.dawn;
		if (dawn) bird('dawn', 'First at dawn', dawn, `On ${number(dawn.mornings)} of ${plural(dawn.of, 'morning')}`);
		const night = y.champions.night;
		if (night) bird('night', 'Most nights', night, `Heard on ${plural(night.nights, 'night')}`);
		if (y.current && records) {
			for (const r of records.records) out.push({ key: r.key, title: r.title, name: r.value, detail: r.detail, href: r.link, icon: RECORD_ICON[r.key] ?? 'star' });
		} else {
			out.push({ key: 'day', title: 'Most species in a day', name: `${y.busiest_day.species} species`, detail: shortDate(y.busiest_day.date), href: `/journal/${y.busiest_day.date}`, icon: 'calendar' });
		}
		return out;
	});

	const monthLabel = (key: string, long = false) =>
		new Date(Date.UTC(Number(key.slice(0, 4)), Number(key.slice(5)) - 1, 1)).toLocaleDateString(undefined, { timeZone: 'UTC', month: long ? 'long' : 'short' });
	const byDay = $derived(picked.value.by === 'day' && !!y?.current);
	const bars = $derived.by(() => {
		if (!y) return [];
		if (byDay)
			return (trends?.species_per_day ?? []).map((d) => ({
				label: shortDate(d.date),
				value: d.species,
				title: `${shortDate(d.date)}: ${d.species === null ? 'not listening' : `${d.species} species`}`
			}));
		return y.months.map((m) => ({
			label: monthLabel(m.month),
			value: m.species,
			title: `${monthLabel(m.month, true)}: ${m.species === null ? 'not listening' : `${m.species} species${m.new_species ? `, ${m.new_species} new` : ''}`}`
		}));
	});

	/** The year as a picture: the phone's share sheet where there is one, a download otherwise. */
	async function share() {
		if (!y) return;
		sharing = true;
		shareNote = null;
		try {
			const blob = await yearImage(y, { station: station.info?.name ?? 'Wrennie', current: y.current, champions: y.champions });
			const file = new File([blob], `year-in-birds-${y.year}.png`, { type: 'image/png' });
			if (navigator.canShare?.({ files: [file] })) {
				await navigator.share({ files: [file], title: `${y.year} in birds` });
			} else {
				const url = URL.createObjectURL(blob);
				Object.assign(document.createElement('a'), { href: url, download: file.name }).click();
				setTimeout(() => URL.revokeObjectURL(url), 10_000);
				shareNote = `Saved ${file.name}`;
			}
		} catch (e) {
			if (!(e instanceof DOMException && e.name === 'AbortError')) shareNote = e instanceof Error ? e.message : 'The picture couldn’t be made';
		} finally {
			sharing = false;
		}
	}
</script>

<svelte:head><title>Year &amp; records · Insights · Wrennie</title></svelte:head>

<TopicHeader
	title="Year & records"
	description={y
		? `${y.year}${y.current ? ' so far' : ''}: ${plural(y.species, 'species', 'species')} on ${plural(y.listening_days, 'day')} of listening, ${number(y.new_species)} of them new to your list.`
		: 'How your list grew, and the birds and days that stood out.'}
>
	{#if data && years.length > 1}
		<span class="steps">
			{#if older !== undefined}
				<button class="btn btn-line" type="button" onclick={() => show(older)} aria-label="The year {older}"><Icon name="chevLeft" size={16} />{older}</button>
			{/if}
			{#if newer !== undefined}
				<button class="btn btn-line" type="button" onclick={() => show(newer)} aria-label="The year {newer}">{newer}<Icon name="chevRight" size={16} /></button>
			{/if}
		</span>
	{/if}
	{#if y}
		<button class="btn btn-line" type="button" onclick={share} disabled={sharing}>
			<Icon name="share" size={16} />{sharing ? 'Making the picture…' : 'Share as a picture'}
		</button>
	{/if}
</TopicHeader>
{#if shareNote}<p class="panel-note share-note" role="status">{shareNote}</p>{/if}

{#if error}
	<p class="card say-so">Couldn’t load the year: {error}</p>
{:else if !data}
	<div class="skeleton" style="height: 420px; border-radius: 22px" aria-hidden="true"></div>
{:else if !y}
	<p class="card say-so">
		Nothing was heard in {data.year}.
		{#if years.length}The station has heard birds in {years.map(String).join(', ')}.{:else}A year appears here once the station has heard a bird in it.{/if}
	</p>
{:else}
	<div class="flow">
		<div class="side-by-side">
			<section class="panel" aria-labelledby="list">
				<h2 id="list" class="list-size">
					<span class="figure">{listed === null ? '' : number(listed)}</span>
					<span class="what">birds on your list{y.current ? '' : ` by the end of ${y.year}`}</span>
				</h2>
				{#if growth.length > 1}
					<LineChart series={[{ label: 'Birds on your list', points: growth }]} height={200} format={(v) => String(Math.round(v))} xLabel={chartDay} label="How your list grew" />
				{/if}
				{#if newest}
					<p class="panel-note">
						The newest{y.current ? '' : ` of ${y.year}`}: <a class="in-text" href="/birds/{newest.species_id}">{newest.common_name}</a>, {shortDate(newest.date)}.
					</p>
				{/if}
			</section>

			<section class="tiles" aria-labelledby="stood-out">
				<h2 id="stood-out" class="visually-hidden">What stood out in {y.year}</h2>
				{#each tiles as t (t.key)}
					<a class="tile card" href={t.href}>
						{#if t.bird}<BirdArt sci={t.bird.sci_name} size={54} radius={14} />{:else}<span class="icon-tile wide"><Icon name={t.icon ?? 'star'} size={22} /></span>{/if}
						<span class="tile-text">
							<span class="overline">{t.title}</span>
							<span class={t.bird ? 'bird-name' : 'tile-value'}>{t.name}</span>
							<span class="tile-detail">{t.detail}</span>
						</span>
					</a>
				{/each}
			</section>
		</div>

		<section class="panel" aria-labelledby="species">
			<div class="panel-head">
				<div>
					<h2 id="species">How many species</h2>
					<span class="panel-note">{byDay ? `On each of the last ${bars.length || 56} days` : `In each month of ${y.year}`}</span>
				</div>
				{#if y.current}
					<div class="seg" role="group" aria-label="How to count">
						<button class:on={!byDay} aria-pressed={!byDay} onclick={() => picked.set({ by: 'month' })}>By month</button>
						<button class:on={byDay} aria-pressed={byDay} onclick={() => picked.set({ by: 'day' })}>By day</button>
					</div>
				{/if}
			</div>
			{#if byDay && !trends}
				<div class="skeleton" style="height: 150px; border-radius: 12px" aria-hidden="true"></div>
			{:else}
				<BarChart
					{bars}
					height={150}
					format={(v) => String(Math.round(v))}
					showValues={!byDay}
					labelEvery={byDay ? 14 : 1}
					label={byDay ? 'Species heard each day' : `Species heard each month of ${y.year}`}
				/>
			{/if}
		</section>
	</div>
{/if}

<style>
	.steps {
		display: inline-flex;
		gap: 8px;
	}
	.share-note {
		margin: -12px 0 16px;
	}
	/* The size of the list: the number, with the words that say what it counts. */
	.list-size {
		display: flex;
		align-items: baseline;
		gap: 12px;
		flex-wrap: wrap;
		font: inherit;
	}
	.list-size .figure {
		font-family: var(--serif);
		font-size: 56px;
		line-height: 1;
		letter-spacing: -0.02em;
	}
	.list-size .what {
		font-size: 16px;
		color: var(--ink-2);
	}
	.in-text {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	/* What stood out: small cards, two to a row. */
	.tiles {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 14px;
		align-content: start;
	}
	.tile {
		display: flex;
		align-items: center;
		gap: 14px;
		min-width: 0;
		padding: 16px 18px;
		color: var(--ink);
	}
	.tile:hover {
		border-color: var(--line-2);
	}
	.tile:hover .bird-name,
	.tile:hover .tile-value {
		color: var(--moss-ink);
	}
	.tile-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.tile .bird-name {
		font-size: 18px;
		line-height: 1.2;
	}
	.tile-value {
		font-size: 17px;
		font-weight: 650;
		line-height: 1.25;
	}
	.tile-detail {
		font-size: 13px;
		line-height: 1.35;
		color: var(--ink-3);
	}
	.icon-tile.wide {
		width: 54px;
		height: 54px;
		border-radius: 14px;
	}
	@media (max-width: 640px) {
		.tiles {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
