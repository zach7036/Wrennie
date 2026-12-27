<script lang="ts">
	/**
	 * Seasons: who is arriving, who has gone quiet, who to listen for next, and the whole year bird
	 * by bird. What is chosen on the page (which birds the grid shows, which year, the lists opened)
	 * is kept in its address.
	 */
	import BirdArt from '$components/BirdArt.svelte';
	import Icon from '$components/Icon.svelte';
	import SeasonGrid from '$components/insights/SeasonGrid.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { choices } from '$lib/address.svelte';
	import { plural, shortDate } from '$lib/format';
	import { insights, type ListenFor, type MigrationTopic } from '$lib/insights';

	const SHOW = ['lately', 'regular', 'seasonal', 'all'] as const;
	type Show = (typeof SHOW)[number];
	const SHOW_NAME: Record<Show, string> = { lately: 'Heard lately', regular: 'All year', seasonal: 'Seasonal', all: 'Every bird' };
	const picked = choices({ show: 'lately' as Show, year: 0 as number, more: false as boolean, all: false as boolean }, { show: SHOW });

	let data = $state<MigrationTopic | null>(null);
	let error = $state<string | null>(null);
	const LIST = 5;
	const NEXT = { few: 5, more: 8 };
	const GRID = 20;

	let asked = 0;
	$effect(() => {
		const year = picked.value.year || undefined;
		const mine = ++asked;
		insights.migration(year).then(
			(v) => mine === asked && ((data = v), (error = null)),
			(e) => mine === asked && (error = e instanceof Error ? e.message : String(e))
		);
	});

	type Row = MigrationTopic['calendar']['rows'][number];
	const heard = (r: Row) => r.weeks.reduce<number>((a, v) => a + (v ?? 0), 0);
	/** Heard in the last four weeks. In a year gone by there is no "lately": every bird of it is shown. */
	const lately = (r: Row, week: number | null) => week === null || r.weeks.slice(Math.max(0, week - 3), week + 1).some((v) => !!v);
	const rows = $derived.by(() => {
		if (!data) return [];
		const week = data.calendar.current_week;
		const show = picked.value.show;
		const keep = (r: Row) => (show === 'all' ? true : show === 'lately' ? lately(r, week) : r.category === show);
		return data.calendar.rows.filter(keep).sort((a, b) => heard(b) - heard(a));
	});
	const gridRows = $derived(picked.value.all ? rows : rows.slice(0, GRID));

	// Leaving soon, then gone: one list.
	const going = $derived(
		data
			? [
					...data.leaving.map((b) => ({ bird: b, note: `Last year it was last heard ${shortDate(b.last_year_last_day)}`, soon: true })),
					...data.departed.map((b) => ({ bird: b, note: `Last heard ${day(b.last_heard)}`, soon: false }))
				]
			: []
	);
	const open = $derived(picked.value.more);
	const longer = $derived(!!data && (data.arrivals.length > LIST || going.length > LIST || data.next.items.length > NEXT.few));

	/** A day, with its year when that isn't this one. */
	function day(iso: string): string {
		return data && iso.slice(0, 4) !== data.today.slice(0, 4) ? `${shortDate(iso)}, ${iso.slice(0, 4)}` : shortDate(iso);
	}

	// -- who to listen for: said in words, with the year as a strip --
	const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
	/** The week of the year a day falls in, as the strip counts them: four to a month. */
	const weekOf = (iso: string) => (Number(iso.slice(5, 7)) - 1) * 4 + Math.min(3, Math.floor((Number(iso.slice(8, 10)) - 1) / 7));
	const now = $derived(data ? weekOf(data.today) : -1);
	/** When people near here report the bird, in a sentence. */
	function reported(b: ListenFor): string {
		const most = b.peak && b.peak !== b.begins ? `, especially in ${b.peak}` : '';
		return b.begins ? `Often reported near you from ${b.begins}${most}.` : `Often reported near you now${most}.`;
	}
	/** Five steps for the strip, from hardly ever reported to reported most of the time. */
	const step = (v: number) => (v < 10 ? 0 : v < 30 ? 1 : v < 50 ? 2 : v < 75 ? 3 : 4);
	/** The strip in words, for a screen reader: the month it is reported most. */
	const stripSaid = (b: ListenFor) => `Reported near you most in ${MONTHS[Math.floor(b.year.indexOf(Math.max(...b.year)) / 4)]}.`;
</script>

<svelte:head><title>Seasons · Insights · Wrennie</title></svelte:head>

<TopicHeader title="Seasons" description="Which birds are arriving, which have gone quiet, and which to listen for next." />

{#if error}
	<p class="card say-so">Couldn’t load the seasons: {error}</p>
{:else if !data}
	<div class="skeleton" style="height: 420px; border-radius: 22px" aria-hidden="true"></div>
{:else}
	<div class="flow">
		<div class="three">
			<section class="panel" aria-labelledby="arriving">
				<div class="panel-head">
					<div><h2 id="arriving">Arriving</h2><span class="panel-note">New, or back after weeks away</span></div>
				</div>
				{#if data.arrivals.length}
					<ul class="bird-list">
						{#each open ? data.arrivals : data.arrivals.slice(0, LIST) as a (a.species_id)}
							<li>
								<a class="bird-line" href="/birds/{a.species_id}">
									<BirdArt sci={a.sci_name} size={44} radius={12} />
									<span class="who">
										<span class="bird-name">{a.common_name}</span>
										<span class="note">{day(a.date)}{a.away_days ? `, after ${plural(a.away_days, 'day')} away` : ''}</span>
									</span>
									{#if a.first_ever}<span class="tail new">New here</span>{/if}
								</a>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="panel-note">No birds have arrived in the last 30 days.</p>
				{/if}
			</section>

			<section class="panel" aria-labelledby="quiet">
				<div class="panel-head">
					<div><h2 id="quiet">Gone quiet</h2><span class="panel-note">Birds that have probably left, or may soon</span></div>
				</div>
				{#if going.length}
					<ul class="bird-list">
						{#each open ? going : going.slice(0, LIST) as g (g.bird.species_id)}
							<li>
								<a class="bird-line" href="/birds/{g.bird.species_id}">
									<BirdArt sci={g.bird.sci_name} size={44} radius={12} />
									<span class="who">
										<span class="bird-name">{g.bird.common_name}</span>
										<span class="note">{g.note}</span>
									</span>
									{#if g.soon}<span class="tail">May leave soon</span>{/if}
								</a>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="panel-note">No birds have gone quiet lately.</p>
				{/if}
			</section>

			<section class="panel" aria-labelledby="next">
				<div class="panel-head">
					<div><h2 id="next">Listen for next</h2><span class="panel-note">Often reported near you at this time of year, but not heard here lately</span></div>
				</div>
				{#if !data.next.available}
					<p class="panel-note">
						This list needs the station’s location, to know which birds live nearby. <a class="link" href="/station/settings/station">Set the location</a>
					</p>
				{:else if data.next.items.length}
					<ul class="bird-list">
						{#each data.next.items.slice(0, open ? NEXT.more : NEXT.few) as b (b.sci_name)}
							<li>
								<svelte:element this={b.species_id === null ? 'div' : 'a'} class="bird-line next" href={b.species_id === null ? undefined : `/birds/${b.species_id}`}>
									<BirdArt sci={b.sci_name} size={44} radius={12} />
									<span class="who">
										<span class="bird-name">{b.common_name}</span>
										<span class="note">{reported(b)} {b.last_heard ? `Last heard here ${day(b.last_heard)}.` : 'New for your list.'}</span>
										<span class="strip" role="img" aria-label={stripSaid(b)}>
											{#each b.year as v, w (w)}<i class:now={w === now} style:background="var(--heat-{step(v)})"></i>{/each}
										</span>
									</span>
								</svelte:element>
							</li>
						{/each}
					</ul>
					<p class="strip-key" aria-hidden="true">
						<span>Each strip shows the year, January to December. The stronger the color, the more often people near you report the bird.</span>
						<span><i class="now"></i>Now</span>
					</p>
				{:else}
					<p class="panel-note">No new birds are expected in the next few weeks.</p>
				{/if}
			</section>
		</div>
		{#if longer && !open}
			<button class="show-all" type="button" onclick={() => picked.set({ more: true })}>
				Show more in all three lists<Icon name="chevDown" size={15} />
			</button>
		{/if}

		<section class="panel" aria-labelledby="calendar">
			<div class="panel-head">
				<div>
					<h2 id="calendar">The year, bird by bird</h2>
					<span class="panel-note">The stronger the color, the more days that week the bird was heard</span>
				</div>
				<div class="tools">
					{#if data.years.length > 1}
						<div class="seg" role="group" aria-label="Year">
							{#each data.years as y (y)}
								<button class:on={data.calendar.year === y} aria-pressed={data.calendar.year === y} onclick={() => picked.set({ year: y === data?.years[0] ? 0 : y, all: false })}>{y}</button>
							{/each}
						</div>
					{/if}
					<div class="seg which" role="group" aria-label="Which birds">
						{#each SHOW as s (s)}
							<button class:on={picked.value.show === s} aria-pressed={picked.value.show === s} onclick={() => picked.set({ show: s, all: false })}>{SHOW_NAME[s]}</button>
						{/each}
					</div>
				</div>
			</div>
			{#if rows.length}
				<SeasonGrid calendar={data.calendar} rows={gridRows} />
				{#if rows.length > GRID && !picked.value.all}
					<button class="show-all" type="button" onclick={() => picked.set({ all: true })}>Show all {rows.length} birds<Icon name="chevDown" size={15} /></button>
				{/if}
			{:else}
				<p class="panel-note">No birds of this kind in {data.calendar.year}.</p>
			{/if}
		</section>
	</div>
{/if}

<style>
	.three {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 20px;
		align-items: start;
	}
	/* Three lists side by side leave a bird's name little room: it runs to a second line. */
	.three .bird-name {
		overflow: visible;
		white-space: normal;
	}
	.tail.new {
		font-weight: 600;
		color: var(--ember);
	}
	.tail {
		white-space: nowrap;
	}
	/* Who to listen for: the words, and under them the year as a strip. */
	.next {
		align-items: flex-start;
	}
	.next .bird-name {
		white-space: normal;
	}
	.next .note {
		line-height: 1.4;
	}
	.strip {
		display: grid;
		grid-template-columns: repeat(48, minmax(0, 1fr));
		gap: 1px;
		max-width: 260px;
		margin-top: 7px;
	}
	.strip i {
		height: 8px;
		border-radius: 1.5px;
	}
	.strip i.now {
		box-shadow: 0 0 0 2px var(--ember);
		position: relative;
	}
	.strip-key {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 6px 16px;
		flex-wrap: wrap;
		font-size: 12.5px;
		line-height: 1.4;
		color: var(--ink-3);
	}
	.strip-key span:last-child {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		white-space: nowrap;
	}
	.strip-key i.now {
		width: 8px;
		height: 8px;
		border-radius: 1.5px;
		background: var(--heat-3);
		box-shadow: 0 0 0 2px var(--ember);
	}
	.tools {
		display: flex;
		gap: 10px;
		flex-wrap: wrap;
	}
	.show-all {
		display: inline-flex;
		align-items: center;
		align-self: flex-start;
		gap: 6px;
		min-height: 32px;
		padding: 0;
		border: 0;
		background: none;
		color: var(--moss-ink);
		font-size: 13.5px;
		font-weight: 600;
		text-align: left;
	}
	.show-all:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.flow > .show-all {
		margin-top: 12px;
	}
	@media (max-width: 1180px) {
		.three {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	/* Four choices don't fit a phone in one row: two rows of two, rather than one left over. */
	@media (max-width: 560px) {
		.seg.which {
			display: grid;
			grid-template-columns: 1fr 1fr;
			width: 100%;
			border-radius: 20px;
		}
		.seg.which button {
			justify-content: center;
		}
	}
</style>
