<script lang="ts">
	/**
	 * This week: the few things worth knowing, said as sentences. The first leads, large, with the
	 * birds it is about; up to three more stand under it, each with a link to the page that has the
	 * rest. Nothing else is on this page: the other tabs are where the detail lives.
	 */
	import { onMount } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import Icon from '$components/Icon.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { dayWord, shiftDate, time } from '$lib/format';
	import { insights, linkLabel, type Finding, type InsightsFront } from '$lib/insights';
	import { station } from '$lib/station.svelte';

	let data = $state<InsightsFront | null>(null);
	let error = $state<string | null>(null);

	onMount(() => {
		insights.front().then(
			(v) => (data = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
	});

	const lead = $derived(data?.highlights[0] ?? null);
	const rest = $derived(data?.highlights.slice(1, 4) ?? []);
	const monthDay = (iso: string, day = true) =>
		new Date(`${iso}T12:00:00Z`).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'long', ...(day ? { day: 'numeric' } : {}) });
	/** The seven days the page is about, in words: "December 11 to 17". */
	const week = $derived.by(() => {
		if (!data) return '';
		const from = shiftDate(data.today, -6);
		const sameMonth = from.slice(0, 7) === data.today.slice(0, 7);
		return `${monthDay(from)} to ${sameMonth ? Number(data.today.slice(8)) : monthDay(data.today)}`;
	});

	/** When a new bird was first heard: "Sunday, 9:14 AM". */
	const when = (b: Finding['birds'][number]) => {
		if (!b.heard_utc_ms || !b.date) return b.date ? dayWord(b.date, data?.today) : '';
		const day = new Date(`${b.date}T12:00:00Z`).toLocaleDateString(undefined, { timeZone: 'UTC', weekday: 'long' });
		return `${b.date === data?.today ? 'Today' : day}, ${time(b.heard_utc_ms, station.tz)}`;
	};
	/** Small bars that back a sentence up where it has no birds to show: the last of them stand out. */
	const spark = (f: Finding) => {
		const values = (f.spark ?? []).map((v) => v ?? 0);
		const top = Math.max(1, ...values);
		const marked = f.topic === 'trends' ? 7 : 1;
		return values.map((v, i) => ({ height: Math.max(4, (v / top) * 100), on: i >= values.length - marked }));
	};
	/** A new bird nobody has listened to yet: Review plays it. */
	const toConfirm = (f: Finding) => f.id === 'records.new' && f.birds.some((b) => b.confirmed === false);
</script>

<svelte:head><title>Insights · Wrennie</title></svelte:head>

<TopicHeader title="This week" description={week ? `Highlights from ${week}.` : 'Highlights from the last seven days.'} />

{#snippet bars(f: Finding)}
	<div class="spark" aria-hidden="true">
		{#each spark(f) as b, i (i)}<i class:on={b.on} style="height: {b.height}%"></i>{/each}
	</div>
{/snippet}

{#if error}
	<p class="card say-so">Couldn’t load this week: {error}</p>
{:else if !data}
	<div class="flow" aria-hidden="true">
		<div class="skeleton" style="height: 280px; border-radius: 22px"></div>
		<div class="skeleton" style="height: 220px; border-radius: 22px"></div>
	</div>
{:else if !data.first_listening_date}
	<section class="card say-so">
		<h2 class="section-title">Nothing to show yet</h2>
		<p>The station hasn’t heard a bird yet. After a few days of listening, this page will show which birds have arrived, when the morning’s song starts, and anything else that stands out.</p>
	</section>
{:else if !lead}
	<section class="card say-so">
		<h2 class="section-title">A steady week</h2>
		<p>Nothing unusual this week. New arrivals, busy nights and changes in the usual pattern will show up here.</p>
	</section>
{:else}
	<div class="flow">
		<section class="headline-card panel-deep" class:plain={!lead.birds.length && !lead.spark?.length}>
			<div class="words">
				<h2 class="finding-line">{lead.title}</h2>
				<p class="body">{lead.body}</p>
				<div class="acts">
					{#if toConfirm(lead)}
						<a class="btn btn-gold" href="/review"><Icon name="play" size={15} />Listen and confirm</a>
						<a class="btn btn-line" href={lead.link}>{linkLabel(lead.link)}</a>
					{:else}
						<a class="btn btn-gold" href={lead.link}>{linkLabel(lead.link, lead.species?.common_name)}<Icon name="arrowRight" size={16} /></a>
					{/if}
				</div>
			</div>
			{#if lead.birds.length}
				<div class="pics" class:one={lead.birds.length === 1}>
					{#each lead.birds.slice(0, 2) as b (b.species_id)}
						<a class="pic" href="/birds/{b.species_id}">
							<BirdArt sci={b.sci_name} w={320} h={240} radius={16} fluid />
							<span class="bird-name">{b.common_name}</span>
							{#if when(b)}<span class="when">{when(b)}</span>{/if}
						</a>
					{/each}
				</div>
			{:else if lead.spark?.length}
				<div class="lead-bars">{@render bars(lead)}</div>
			{/if}
		</section>

		{#if rest.length}
			<div class="three" class:two={rest.length === 2} class:one={rest.length === 1}>
				{#each rest as f (f.id)}
					<section class="panel finding">
						<h2 class="finding-line">{f.title}</h2>
						<p class="body">{f.body}</p>
						{#if f.birds.length}
							<div class="thumbs">
								{#each f.birds.slice(0, 5) as b (b.species_id)}
									<a href="/birds/{b.species_id}" aria-label={b.common_name} title={b.common_name}><BirdArt sci={b.sci_name} size={44} radius={12} /></a>
								{/each}
							</div>
						{:else if f.spark?.length}
							{@render bars(f)}
						{/if}
						<a class="more-link" href={f.link}>{linkLabel(f.link, f.species?.common_name)}<Icon name="arrowRight" size={15} /></a>
					</section>
				{/each}
			</div>
		{/if}
	</div>
{/if}

<style>
	/* The one thing the page leads with: on the dark panel, its birds beside it. */
	.headline-card {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(0, 480px);
		gap: 28px 40px;
		align-items: center;
		padding: 30px 32px;
		/* The dark panel keeps its own colours in both themes, so what stands on it takes its
		   colours from the panel's tokens instead of the page's. */
		--surface: var(--deep);
		--sunken: var(--deep-2);
		--line: var(--deep-line);
		--line-2: var(--deep-line);
		--ink: var(--on-deep);
		--ink-2: var(--on-deep-2);
		--ink-3: var(--on-deep-2);
		--moss: var(--on-deep);
		--heat-2: color-mix(in oklab, var(--on-deep) 40%, var(--deep));
	}
	.headline-card.plain {
		grid-template-columns: minmax(0, 1fr);
	}
	.headline-card .finding-line {
		font-size: clamp(26px, 2.5vw, 34px);
		line-height: 1.14;
		color: var(--on-deep);
		text-wrap: balance;
	}
	.headline-card .body {
		max-width: 56ch;
		margin-top: 12px;
		font-size: 16px;
		line-height: 1.5;
		color: var(--on-deep-2);
	}
	.acts {
		display: flex;
		align-items: center;
		gap: 10px;
		flex-wrap: wrap;
		margin-top: 20px;
	}
	.headline-card .btn-line {
		background: transparent;
		border-color: var(--deep-line);
		color: var(--on-deep);
	}
	.headline-card .btn-line:hover {
		background: var(--deep-2);
		color: var(--on-deep);
	}
	.pics {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 14px;
	}
	.pics.one {
		grid-template-columns: minmax(0, 1fr);
		max-width: 320px;
		justify-self: end;
		width: 100%;
	}
	.pic {
		display: flex;
		flex-direction: column;
		gap: 2px;
		color: var(--on-deep);
	}
	.pic .bird-name {
		margin-top: 8px;
		font-size: 18px;
		line-height: 1.2;
	}
	.pic .when {
		font-size: 13px;
		color: var(--on-deep-2);
	}
	.pic:hover .bird-name {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.lead-bars .spark {
		height: 120px;
	}

	/* What else is worth knowing: up to three, side by side. */
	.three {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 20px;
	}
	.three.two {
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}
	.three.one {
		grid-template-columns: minmax(0, 1fr);
	}
	.finding {
		gap: 12px;
	}
	.finding .finding-line {
		font-size: 23px;
		text-wrap: balance;
	}
	.finding .body {
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.finding .more-link {
		margin-top: auto;
		padding-top: 4px;
		white-space: normal;
	}
	.thumbs {
		display: flex;
		gap: 8px;
		flex-wrap: wrap;
	}
	.thumbs a {
		display: block;
		border-radius: 12px;
	}
	.spark {
		display: flex;
		align-items: flex-end;
		gap: 3px;
		height: 56px;
	}
	.spark i {
		flex: 1 1 0;
		min-width: 2px;
		border-radius: 2px 2px 0 0;
		background: var(--heat-2);
	}
	.spark i.on {
		background: var(--moss);
	}
	@media (max-width: 1000px) {
		.headline-card {
			grid-template-columns: minmax(0, 1fr);
			padding: 24px 20px;
		}
		.pics.one {
			justify-self: start;
		}
		.three,
		.three.two {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	/* On a phone the picture is a small one under the words, so the cards below stay in reach. */
	@media (max-width: 640px) {
		.pics {
			max-width: 320px;
		}
		.pics.one {
			max-width: 170px;
		}
	}
</style>
