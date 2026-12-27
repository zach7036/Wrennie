<script lang="ts">
	/**
	 * Station accuracy (Research): how often the station is right, how much of the time it listened,
	 * how your answers in Review went bird by bird, how clearly birds come through, and how sure the
	 * model was.
	 */
	import { onMount } from 'svelte';
	import BarChart from '$components/insights/BarChart.svelte';
	import LineChart from '$components/insights/LineChart.svelte';
	import MoveNote from '$components/insights/MoveNote.svelte';
	import { movedAt } from '$lib/moved';
	import ResearchTrail from '$components/insights/ResearchTrail.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import ShowMore, { capped } from '$components/ShowMore.svelte';
	import { choices } from '$lib/address.svelte';
	import { fixed, longDate, number, plural, shortDate } from '$lib/format';
	import { insights, type StationTopic } from '$lib/insights';
	import { tips } from '$lib/tip';

	let data = $state<StationTopic | null>(null);
	let error = $state<string | null>(null);
	// Which of the long lists are opened, kept in the address.
	const opened = choices({ gaps: false as boolean, rates: false as boolean });

	onMount(() => {
		insights.station().then(
			(v) => (data = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
	});

	const hourBars = $derived.by(() => {
		const days = data?.listening.days ?? [];
		return days.map((d, i) => {
			const today = i === days.length - 1;
			return {
				label: shortDate(d.date),
				value: d.hours,
				tone: (today ? 'quiet' : d.hours < 20 ? 'ember' : 'moss') as 'ember' | 'moss' | 'quiet',
				title: `${shortDate(d.date)}: ${plural(d.hours, 'hour')}${today ? ' so far today' : ''}${d.estimated ? ' (estimated)' : ''}`
			};
		});
	});
	const clarityMark = $derived(movedAt((data?.clarity.weeks ?? []).map((w) => w.week)));
	const shortDays = $derived((data?.listening.days ?? []).slice(0, -1).some((d) => d.hours < 20));
	const confBars = $derived(
		(data?.confidence.bins ?? []).map((b) => ({
			label: fixed(b.from, 2),
			value: b.events,
			tone: (b.from >= 0.9 ? 'moss' : 'quiet') as 'moss' | 'quiet',
			title: `${fixed(b.from, 2)} to ${fixed(b.to, 2)}: ${plural(b.events, 'detection')}`
		}))
	);
	const gapText = (g: StationTopic['listening']['gaps'][number]) => {
		const [day, hour] = g.from.split(' ');
		const until = g.to ? (g.to.slice(0, 10) === day ? ` to ${g.to.slice(11)}` : ` to ${shortDate(g.to.slice(0, 10))} ${g.to.slice(11)}`) : ', still going';
		return `${longDate(day)}, ${hour}${until}`;
	};
	const pct = (v: number | null) => (v === null ? 'Not known' : `${Math.round(v * 100)}%`);
	const spot = $derived(data?.reviews.spot);
	const spotShown = $derived(!!spot && (spot.picked > 0 || spot.waiting > 0));
	// A bird with enough answers shows the estimate that allows for chance; the rest, the plain share, greyed.
	const rateRows = $derived(
		(data?.reviews.by_species ?? []).map((r) => {
			const sure = r.estimate !== null;
			return {
				...r,
				value: sure ? r.estimate : r.rate,
				few: !sure,
				label: sure
					? `${r.common_name}: about ${pct(r.estimate)} right, likely ${pct(r.estimate_low)} to ${pct(r.estimate_high)} (${r.yes} of ${r.yes + r.no} confirmed)`
					: `${r.common_name}: ${r.yes} of ${r.yes + r.no} confirmed, too few answers to estimate`
			};
		})
	);
	const bandLabel = (b: { from: number; to: number }) => (b.from === 0 ? `Under ${fixed(b.to, 2)}` : `${fixed(b.from, 2)} to ${fixed(b.to, 2)}`);
</script>

<svelte:head><title>Station accuracy · Insights · Wrennie</title></svelte:head>

<ResearchTrail title="Station accuracy" />
<TopicHeader title="Station accuracy" description="How much the station has listened, and how often it identifies birds correctly." />

{#snippet listening(d: StationTopic)}
	<section class="panel" aria-labelledby="listening">
		<div class="panel-head">
			<div>
				<h2 id="listening">Listening</h2>
				<span class="panel-note">Hours of audio analyzed each day over the last 30 days</span>
			</div>
			{#if d.listening.share !== null}
				<div class="big"><span class="figure">{pct(d.listening.share)}</span><span class="panel-note">of the time</span></div>
			{:else if d.listening.estimated_recent}
				<span class="panel-note">Estimated, because imported history doesn’t include listening times</span>
			{/if}
		</div>
		<BarChart bars={hourBars} height={110} labelEvery={7} format={(v) => number(v)} label="Hours of audio analyzed each day" />
		{#if shortDays}<p class="key" aria-hidden="true"><span class="swatch"></span>A day with under 20 hours</p>{/if}
		{#if d.listening.gaps.length}
			<div>
				<h3 class="overline">Gaps in the last 90 days</h3>
				<ul class="gaps">
					{#each capped(d.listening.gaps.slice(0, 30), 4, opened.value.gaps) as g (g.from)}
						<li><span>{gapText(g)}</span><span class="lost">{plural(g.hours, 'hour')}</span></li>
					{/each}
				</ul>
				<ShowMore total={Math.min(30, d.listening.gaps.length)} limit={4} bind:open={() => opened.value.gaps, (v) => opened.set({ gaps: v })} what="gaps" />
			</div>
		{:else if d.listening.measured_since}
			<p class="panel-note">No gaps in the last 90 days.</p>
		{/if}
		{#if d.listening.estimated_days}
			<p class="panel-note">
				Imported history doesn’t include listening times. For those {number(d.listening.estimated_days)} days, any day with a bird counts as a
				full day of
				listening.{d.listening.measured_since ? ` Listening has been measured since ${longDate(d.listening.measured_since)}.` : ''}
			</p>
		{/if}
	</section>
{/snippet}

{#if error}
	<p class="card say-so">Couldn’t load station accuracy: {error}</p>
{:else if !data}
	<div class="skeleton" style="height: 420px; border-radius: 22px" aria-hidden="true"></div>
{:else}
	<div class="flow">
		{#if spot && spotShown}
			<div class="side-by-side">
				<section class="panel" aria-labelledby="spot">
					<div class="panel-head">
						<div>
							<h2 id="spot">How often the station is right</h2>
							<span class="panel-note">Based on spot checks: counted detections picked at random for you to listen to</span>
						</div>
						{#if spot.rate !== null}
							<div class="big"><span class="figure">{pct(spot.rate)}</span><span class="panel-note">likely {pct(spot.low)} to {pct(spot.high)}</span></div>
						{/if}
					</div>
					<p class="spot-how">
						{#if spot.rate !== null}
							{spot.right} of the {plural(spot.answered, 'spot check')} you answered were right, across {plural(spot.days, 'day')}.
							Answers from busy days count for more, because each one stands for more detections.
						{:else if spot.answered}
							{spot.right} of the {plural(spot.answered, 'spot check')} answered so far were right. After {spot.min} answers, you’ll see
							a percentage here with its likely range.
						{:else}
							None answered yet. After {spot.min} answers, this shows how often the station’s counted detections are right.
						{/if}
					</p>
					{#if spot.waiting}<a class="btn btn-line sm" href="/review">{plural(spot.waiting, 'spot check')} waiting</a>{/if}
				</section>
				{@render listening(data)}
			</div>
		{:else}
			{@render listening(data)}
		{/if}

		<section class="panel" aria-labelledby="reviews">
			<div class="panel-head">
				<div>
					<h2 id="reviews">How often each bird is identified correctly</h2>
					<span class="panel-note">The percentage of detections you confirmed in Review</span>
				</div>
				{#if data.reviews.rate !== null}
					<div class="big"><span class="figure">{pct(data.reviews.rate)}</span><span class="panel-note">of {plural(data.reviews.checked, 'check')}</span></div>
				{/if}
			</div>
			{#if rateRows.length}
				<div class="rates">
					{#each capped(rateRows, 8, opened.value.rates) as r (r.species_id)}
						<a class="rate" class:weak={!r.few && r.value !== null && r.value < 0.7} class:few={r.few} href="/birds/{r.species_id}" aria-label={r.label}>
							<span class="bird-name">{r.common_name}</span>
							<span class="bar-track" aria-hidden="true" use:tips data-tip={`${pct(r.value)}\n${r.yes} of ${r.yes + r.no} confirmed`}><i style:width={r.value === null ? '0%' : pct(r.value)}></i></span>
							<span class="said" aria-hidden="true"><strong>{pct(r.value)}</strong> {r.yes} of {r.yes + r.no} confirmed</span>
						</a>
					{/each}
				</div>
				<ShowMore total={rateRows.length} limit={8} bind:open={() => opened.value.rates, (v) => opened.set({ rates: v })} what="birds" />
				<p class="panel-note fair">
					Birds with {data.reviews.estimate_min} or more answers show an estimate that allows for chance. Birds with fewer answers show the
					plain percentage, in gray. Review mostly asks about uncertain or unusual detections, so these numbers are lower than the station’s
					overall accuracy.
				</p>
			{:else}
				<p class="panel-note">No answers yet. Your answers in Review will show up here, bird by bird.</p>
			{/if}
			{#if data.reviews.waiting}
				<a class="btn btn-line sm waiting" href="/review">{plural(data.reviews.waiting, 'bird')} waiting for a check</a>
			{/if}
		</section>

		<div class="side-by-side">
			{#if data.clarity.weeks.some((w) => w.score !== null)}
				<section class="panel" aria-labelledby="clarity">
					<div class="panel-head">
						<div>
							<h2 id="clarity">How clearly birds come through</h2>
							<span class="panel-note">Each bird’s best score of the day, averaged by week over the last six months</span>
						</div>
					</div>
					<LineChart
						series={[{ label: 'Each bird’s best score of the day', points: data.clarity.weeks.map((w) => ({ x: w.week, y: w.score })) }]}
						height={200}
						yMin={0.6}
						yMax={1}
						format={(v) => fixed(v, 2)}
						xLabel={(x) => shortDate(String(x))}
						label="How clearly birds come through, week by week"
						mark={clarityMark}
					/>
					{#if clarityMark !== null}<MoveNote />{/if}
					<p class="panel-note">
						Each bird counts once a day, so one that calls a lot doesn’t skew the line.
						{data.clarity.change === null
							? ''
							: Math.abs(data.clarity.change) < 0.03
								? 'The last four weeks are about the same as the three months before.'
								: `The last four weeks average ${fixed(Math.abs(data.clarity.change), 2)} ${data.clarity.change < 0 ? 'lower' : 'higher'} than the three months before.`}
						If the line drops and stays low, the microphone may be wet or wearing out, the yard may be noisier, or the season may have changed which birds are singing.
					</p>
				</section>
			{/if}

			<section class="panel" aria-labelledby="conf">
				<div class="panel-head">
					<div>
						<h2 id="conf">How sure BirdNET was</h2>
						<span class="panel-note">BirdNET’s confidence in each detection over the last {data.confidence.days} days</span>
					</div>
				</div>
				<BarChart bars={confBars} height={120} format={(v) => number(v)} label="Detections by BirdNET’s confidence" />
				<p class="words">
					{#each Object.entries(data.confidence.words) as [word, n] (word)}
						<span><strong>{number(n)}</strong> {word.toLowerCase()}</span>
					{/each}
				</p>
				{#if data.reviews.by_confidence.length}
					<div class="rates">
						<h3 class="overline">How often it was right, based on your answers</h3>
						{#each data.reviews.by_confidence as b (b.from)}
							{@const few = b.yes + b.no < data.reviews.estimate_min}
							<div
								class="rate band"
								class:few
								class:weak={!few && b.rate < 0.7}
								role="img"
								aria-label="{bandLabel(b)} sure: {few ? `${b.yes} of ${b.yes + b.no} right, too few to say` : `right ${pct(b.rate)} of the time, likely ${pct(b.low)} to ${pct(b.high)}`}"
							>
								<span class="band-name">{bandLabel(b)}</span>
								<span class="bar-track" use:tips data-tip={`${pct(b.rate)}\n${b.yes} of ${b.yes + b.no} right`}><i style:width={pct(b.rate)}></i></span>
								<span class="said"><strong>{pct(b.rate)}</strong> {b.yes} of {b.yes + b.no} right</span>
							</div>
						{/each}
					</div>
					<p class="panel-note">
						If you often say yes to detections below the station’s minimum score, lowering it would count more real birds. If you often
						say no to ones above it, raising it would keep mistakes out.
					</p>
				{/if}
			</section>
		</div>
	</div>
{/if}

<style>
	.big .figure {
		font-size: 38px;
	}
	.spot-how,
	.fair {
		max-width: 72ch;
	}
	.spot-how {
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.btn.sm {
		align-self: flex-start;
	}
	.key {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.swatch {
		width: 14px;
		height: 10px;
		border-radius: 3px;
		background: var(--ember);
	}
	.gaps {
		display: grid;
		margin: 4px 0 0;
		padding: 0;
		list-style: none;
		font-size: 14px;
	}
	.gaps li {
		display: flex;
		justify-content: space-between;
		gap: 16px;
		padding: 8px 0;
		border-top: 1px solid var(--line);
	}
	.lost {
		font-weight: 600;
		color: var(--ember);
		white-space: nowrap;
	}
	.rates {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.rate {
		display: grid;
		grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.4fr) minmax(0, 1.1fr);
		gap: 16px;
		align-items: center;
		min-height: 30px;
		color: var(--ink);
	}
	.rate .bird-name {
		font-size: 16px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	a.rate:hover .bird-name {
		color: var(--moss-ink);
	}
	.band-name {
		font-size: 14px;
		font-variant-numeric: tabular-nums;
	}
	.weak .bar-track i {
		background: var(--ember);
	}
	.few .bar-track i {
		background: var(--line-2);
	}
	.said {
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.said strong {
		display: inline-block;
		min-width: 40px;
		font-weight: 650;
		font-variant-numeric: tabular-nums;
		color: var(--ink);
	}
	.few .said strong {
		color: var(--ink-3);
	}
	.words {
		display: flex;
		flex-wrap: wrap;
		gap: 6px 20px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.words strong {
		color: var(--ink);
	}
	@media (max-width: 700px) {
		.rate {
			grid-template-columns: minmax(0, 1fr) auto;
			gap: 2px 12px;
			min-height: 44px;
		}
		.rate .bar-track {
			grid-column: 1 / -1;
			grid-row: 2;
		}
		.btn.sm {
			height: 44px;
		}
	}
	/* On a phone a name runs to a second line rather than being cut short. */
	@media (max-width: 640px) {
		.rate .bird-name {
			overflow: visible;
			white-space: normal;
		}
	}
</style>
