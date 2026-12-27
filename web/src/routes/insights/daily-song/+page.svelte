<script lang="ts">
	/**
	 * Daily song: when the yard sings, measured from sunrise rather than by the clock. Who sings
	 * first, the best time of day to listen, and the whole year hour by hour.
	 */
	import { onMount } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import BarChart from '$components/insights/BarChart.svelte';
	import ChorusClock from '$components/insights/ChorusClock.svelte';
	import DawnOrder from '$components/insights/DawnOrder.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { choices } from '$lib/address.svelte';
	import { fixed } from '$lib/format';
	import { insights, type RhythmTopic } from '$lib/insights';

	const picked = choices({ all: false as boolean });
	let data = $state<RhythmTopic | null>(null);
	let error = $state<string | null>(null);
	const DAWN = 10;

	onMount(() => {
		insights.rhythm().then(
			(v) => (data = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
	});

	/** A time of day against sunrise, in words: "an hour after sunrise". */
	function fromSunrise(m: number): string {
		if (Math.abs(m) < 5) return 'at sunrise';
		const a = Math.abs(m);
		const h = Math.floor(a / 60);
		const mm = a % 60;
		const hours = h === 1 ? 'an hour' : `${h} hours`;
		const length = h ? (mm ? `${h} h ${mm} min` : hours) : `${mm} minutes`;
		return `${length} ${m < 0 ? 'before' : 'after'} sunrise`;
	}
	/** The same under the chart, short: "2 h before", "Sunrise", "4 h after". */
	const tick = (m: number) => (m === 0 ? 'Sunrise' : `${fixed(Math.abs(m) / 60, Math.abs(m) % 60 ? 1 : 0)} h ${m < 0 ? 'before' : 'after'}`);
	const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

	const best = $derived(data?.profile.busiest_hour ?? null);
	// The hour with the most kinds of birds stands out; the rest of the day is drawn quietly.
	// (Every third hour is named under the chart, but not the last few bars: a name there would run off the side.)
	const bars = $derived(
		(data?.profile.bins ?? []).map((b, i, all) => ({
			label: i % 9 === 0 && i < all.length - 5 ? tick(b.offset) : '',
			value: b.species,
			tone: (best && b.offset >= best.offset && b.offset < best.offset + 60 ? 'moss' : 'quiet') as 'moss' | 'quiet',
			title: `${sentence(fromSunrise(b.offset))}: ${b.species === null ? 'not enough listening' : `${fixed(b.species, 1)} species`}`
		}))
	);
	const dawn = $derived(data ? (picked.value.all ? data.dawn : data.dawn.slice(0, DAWN)) : []);
</script>

<svelte:head><title>Daily song · Insights · Wrennie</title></svelte:head>

<TopicHeader title="Daily song" description="When birds sing through the day, measured from sunrise." />

{#if error}
	<p class="card say-so">Couldn’t load the daily song: {error}</p>
{:else if !data}
	<div class="skeleton" style="height: 420px; border-radius: 22px" aria-hidden="true"></div>
{:else if !data.dawn.length && !bars.length && !data.clock.weeks.length}
	<section class="card say-so">
		<h2 class="section-title">Nothing to show yet</h2>
		<p>After about a week of listening, this page will show which birds sing first and when your yard is busiest.</p>
	</section>
{:else}
	<div class="flow">
		<div class="side-by-side main-first">
			{#if data.dawn.length}
				<section class="panel" aria-labelledby="dawn">
					<div class="panel-head">
						<div><h2 id="dawn">Who sings first</h2><span class="panel-note">When each bird usually starts singing, based on the past month</span></div>
					</div>
					<DawnOrder items={dawn} />
					{#if data.dawn.length > DAWN && !picked.value.all}
						<button class="show-all" type="button" onclick={() => picked.set({ all: true })}>Show all {data.dawn.length} birds<Icon name="chevDown" size={15} /></button>
					{/if}
					<p class="panel-note">
						The dot shows the usual time, and the bar shows the range on about half of its mornings.{#if data.dawn_later.length} Birds
							that start later: {data.dawn_later.map((d) => d.common_name).join(', ')}.{/if}
					</p>
				</section>
			{/if}
			{#if bars.length}
				<section class="panel" aria-labelledby="best">
					<div class="panel-head">
						<div><h2 id="best">The best time to listen</h2><span class="panel-note">How many species are usually heard in 20 minutes, by time of day this month</span></div>
					</div>
					{#if best}<p class="finding-line">Go out <strong>{fromSunrise(best.offset)}</strong>.</p>{/if}
					<BarChart {bars} height={140} format={(v) => fixed(v, 1)} label="Species heard in 20 minutes, through the day" />
					<a class="more-link" href="/insights/weather">How the weather affects song<Icon name="arrowRight" size={15} /></a>
				</section>
			{/if}
		</div>

		{#if data.clock.weeks.length}
			<section class="panel" aria-labelledby="clock">
				<div class="panel-head">
					<div>
						<h2 id="clock">A year of song, hour by hour</h2>
						<span class="panel-note">Each column is a week and each row is an hour of the day. The stronger the color, the more detections.</span>
					</div>
				</div>
				<ChorusClock clock={data.clock} />
			</section>
		{/if}
	</div>
{/if}

<style>
	.finding-line {
		font-size: 24px;
	}
	.more-link {
		align-self: flex-start;
		white-space: normal;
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
	}
	.show-all:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
</style>
