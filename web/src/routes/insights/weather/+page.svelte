<script lang="ts">
	/**
	 * Weather and song (Research): what rain, wind and warmth do to the song. The kind of weather
	 * that changes the most comes first, the other two beside each other, then how warm it was when
	 * each bird was heard, and (in the open, at the foot) how the comparison is made.
	 */
	import { onMount } from 'svelte';
	import EffectBars from '$components/insights/EffectBars.svelte';
	import ResearchTrail from '$components/insights/ResearchTrail.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import ShowMore, { capped } from '$components/ShowMore.svelte';
	import { choices } from '$lib/address.svelte';
	import { number } from '$lib/format';
	import { insights, type TemperatureRange, type WeatherTopic } from '$lib/insights';
	import { prefs } from '$lib/prefs.svelte';
	import { degrees, tempUnit, windUnit, windValue } from '$lib/weather';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	type Factor = NonNullable<WeatherTopic['factors']>[number];

	let data = $state<WeatherTopic | null>(null);
	let error = $state<string | null>(null);
	// Whether every bird's temperatures are shown, kept in the address.
	const opened = choices({ birds: false as boolean });

	// Every bird's range on one scale, from the coldest to the warmest of them.
	const scale = $derived.by(() => {
		const t = data?.temperatures;
		const rows = [...(t?.birds ?? []), ...(t?.all_hours ? [t.all_hours] : [])];
		if (!rows.length) return null;
		const lo = Math.min(...rows.map((r) => r.low));
		const hi = Math.max(...rows.map((r) => r.high));
		return { lo, span: Math.max(1, hi - lo) };
	});
	const at = (c: number) => (scale ? `${((c - scale.lo) / scale.span) * 100}%` : '0%');
	const across = (r: TemperatureRange) => (scale ? `${((r.high - r.low) / scale.span) * 100}%` : '0%');
	const range = (r: TemperatureRange) => `${degrees(r.low)}–${degrees(r.high)}${tempUnit()}`;

	onMount(() => {
		insights.weather().then(
			(v) => (data = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
	});

	const WIND_KEYS = ['calm', 'light', 'breezy', 'windy'];
	const TEMP_KEYS = ['much_colder', 'colder', 'usual', 'warmer', 'much_warmer'];
	const diff = (c: number) => (prefs.temperature === 'f' ? `${Math.round(Math.abs(c) * 1.8)}°F` : `${Math.abs(c)}°C`); // a difference, so no +32

	/** Each band with what it means in numbers, in the reader's own units, under its name. */
	function withUnits(factor: Factor) {
		return factor.bins.map((b) => {
			if (factor.key === 'wind' && factor.bands_ms) {
				const band = factor.bands_ms[WIND_KEYS.indexOf(b.key)];
				if (!band) return b;
				const [lo, hi] = band;
				return { ...b, hint: hi >= 99 ? `${windValue(lo)}+ ${windUnit()}` : `${windValue(lo)}–${windValue(hi)} ${windUnit()}` };
			}
			if (factor.key === 'temperature' && factor.bands_c) {
				const band = factor.bands_c[TEMP_KEYS.indexOf(b.key)];
				if (!band) return b;
				const [lo, hi] = band;
				const text =
					lo <= -99
						? `${diff(hi)}+ below`
						: hi >= 99
							? `${diff(lo)}+ above`
							: lo < 0 && hi <= 0
								? `${diff(hi)}–${diff(lo)} below`
								: lo >= 0
									? `${diff(lo)}–${diff(hi)} above`
									: `within ${diff(hi)}`;
				return { ...b, hint: text };
			}
			return b;
		});
	}

	// The kind of weather the strongest finding is about comes first and widest; the others follow
	// in the station's own order.
	const factors = $derived.by(() => {
		const all = data?.factors ?? [];
		const lead = [...(data?.findings ?? [])].sort((a, b) => b.score - a.score)[0]?.id.split('.')[1];
		return [...all.filter((f) => f.key === lead), ...all.filter((f) => f.key !== lead)];
	});
</script>

<svelte:head><title>Weather · Insights · Wrennie</title></svelte:head>

<ResearchTrail title="Weather and song" />
<TopicHeader title="Weather and song" description="What rain, wind and warmth do to the song. Each hour is set against what the same hour usually brings." />

{#snippet effect(factor: Factor)}
	<section class="panel" aria-labelledby="f-{factor.key}">
		<div class="panel-head">
			<div>
				<h2 id="f-{factor.key}">{factor.title}</h2>
				<span class="panel-note">{factor.note}</span>
			</div>
		</div>
		<EffectBars bins={withUnits(factor)} />
	</section>
{/snippet}

{#if error}
	<p class="card say-so">Couldn’t load weather: {error}</p>
{:else if !data}
	<div class="skeleton" style="height: 420px; border-radius: 22px" aria-hidden="true"></div>
{:else if !data.available}
	<section class="card say-so">
		<h2 class="section-title">No weather history yet</h2>
		<p>{data.reason}</p>
	</section>
{:else}
	<div class="flow">
		{#if factors.length}
			{@render effect(factors[0])}
			{#if factors.length > 2}
				<div class="side-by-side">
					{#each factors.slice(1) as factor (factor.key)}{@render effect(factor)}{/each}
				</div>
			{:else if factors.length === 2}
				{@render effect(factors[1])}
			{/if}
		{/if}

		{#if data.temperatures?.birds.length && scale}
			{@const t = data.temperatures}
			<section class="panel" aria-labelledby="temperatures">
				<div class="panel-head">
					<div>
						<h2 id="temperatures">How warm it was when each bird was heard</h2>
						<span class="panel-note">The middle half of the hours each bird was heard in over the last year, the coolest first. The mark is the middle hour.</span>
					</div>
				</div>
				<div class="temps">
					{#if t.all_hours}
						<div class="temp all" role="img" aria-label="Every hour of the year: mostly {range(t.all_hours)}, {degrees(t.all_hours.middle)}{tempUnit()} in the middle">
							<span class="name">Every hour of the year</span>
							<span class="track"><span class="span" style:left={at(t.all_hours.low)} style:width={across(t.all_hours)}></span><span class="mid" style:left={at(t.all_hours.middle)}></span></span>
							<span class="vals">{range(t.all_hours)}</span>
						</div>
					{/if}
					{#each capped(t.birds, 10, opened.value.birds) as b (b.species_id)}
						<a class="temp" href="/birds/{b.species_id}" aria-label="{b.common_name}: mostly {range(b)}, {degrees(b.middle)}{tempUnit()} in the middle">
							<span class="name bird-name">{b.common_name}</span>
							<span class="track" aria-hidden="true"><span class="span" style:left={at(b.low)} style:width={across(b)}></span><span class="mid" style:left={at(b.middle)}></span></span>
							<span class="vals" aria-hidden="true">{range(b)}</span>
						</a>
					{/each}
				</div>
				<ShowMore total={t.birds.length} limit={10} bind:open={() => opened.value.birds, (v) => opened.set({ birds: v })} what="birds" />
				<p class="panel-note fair">
					This is when each bird was here and singing, not what it likes: a summer visitor is heard in the warm because it is here in summer. An
					hour counts once however much the bird sang in it, and a bird is listed from {t.min_hours} hours on.
				</p>
			</section>
		{/if}

		<section class="compare page-section" aria-label="How the comparison is made">
			<p>
				Each daylight hour is set beside the same hour of the clock on the days within a week of it, so neither the time of day nor the time
				of year can be what made the difference{data.hours_compared ? ` (${number(data.hours_compared)} hours in the last year)` : ''}. The thin
				line through a bar is where the real figure most likely lies.
			</p>
			{#if data.sources?.some((s) => s === 'open-meteo' || s === 'birdnet-pi')}
				<p class="credit">
					Weather data by <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a>
					(<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>){!data.sources.includes('birdnet-pi')
						? ''
						: data.sources.includes('open-meteo')
							? `, some of it brought in with your ${old} history`
							: `, brought in with your ${old} history`}.
				</p>
			{:else if data.sources?.includes('demo')}
				<p class="credit">The demo’s weather is made up, like its birds.</p>
			{/if}
			{#if data.sources?.includes('home-assistant')}
				<p class="credit">Where the station’s own sensors gave a reading (through Home Assistant), that is used in place of an estimate.</p>
			{/if}
		</section>
	</div>
{/if}

<style>
	.temps {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.temp {
		display: grid;
		grid-template-columns: 220px minmax(0, 1fr) 110px;
		gap: 16px;
		align-items: center;
		min-height: 30px;
		color: var(--ink);
		font-size: 14px;
	}
	.temp .name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.temp .bird-name {
		font-size: 16px;
	}
	a.temp:hover .name {
		color: var(--moss-ink);
	}
	.temp.all {
		margin-bottom: 6px;
		padding-bottom: 10px;
		border-bottom: 1px solid var(--line);
	}
	.temp.all .name {
		font-weight: 600;
		color: var(--ink-2);
	}
	.track {
		position: relative;
		height: 10px;
		border-radius: 3px;
		background: var(--sunken);
	}
	.span {
		position: absolute;
		top: 0;
		height: 10px;
		min-width: 4px;
		border-radius: 3px;
		background: var(--moss);
	}
	.all .span {
		background: var(--heat-2);
	}
	.mid {
		position: absolute;
		top: -4px;
		width: 2px;
		height: 18px;
		margin-left: -1px;
		border-radius: 1px;
		background: var(--ink);
		box-shadow: 0 0 0 1.5px var(--surface);
	}
	.vals {
		font-size: 13.5px;
		font-variant-numeric: tabular-nums;
		color: var(--ink-2);
		white-space: nowrap;
	}
	.fair {
		max-width: 76ch;
	}
	.compare {
		max-width: 76ch;
		font-size: 14.5px;
		line-height: 1.55;
		color: var(--ink-2);
	}
	.credit {
		margin-top: 10px;
		font-size: 13px;
		color: var(--ink-3);
	}
	.credit a {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	@media (max-width: 700px) {
		.temp {
			grid-template-columns: minmax(0, 1fr) auto;
			gap: 4px 12px;
			min-height: 44px;
		}
		.track {
			grid-column: 1 / -1;
			grid-row: 2;
		}
	}
</style>
