<script lang="ts">
	/**
	 * This week's birds by the two lines of "Which birds count": how many are likely here and how
	 * many possible, at the lines chosen, with the birds themselves a press away. Nothing here is
	 * saved; it only shows what a setting would do.
	 */
	import { onMount } from 'svelte';
	import Icon from './Icon.svelte';
	import { api, type ExpectedBirds } from '$lib/api';
	import { number, plural } from '$lib/format';

	let {
		countsFrom,
		asideUnder,
		data = $bindable(null)
	}: {
		/** From where a new bird counts by itself, and under where a bird is set aside (0 to 1). */
		countsFrom: number;
		asideUnder: number;
		/** The station's birds for this week, for a page that says what is in force. */
		data?: ExpectedBirds | null;
	} = $props();

	let failed = $state(false);
	let open = $state(false);

	onMount(async () => {
		try {
			data = await api.expected();
		} catch {
			failed = true;
		}
	});

	/** A bird's number as the page writes it: 0 to 100. */
	const score = (p: number) => Math.round(p * 100);
	const likely = $derived(data?.items.filter((b) => b.probability >= countsFrom) ?? []);
	const possible = $derived(data?.items.filter((b) => b.probability < countsFrom && b.probability >= asideUnder) ?? []);
	// Against what is in force.
	const change = $derived.by(() => {
		if (!data || (data.counts_from === countsFrom && data.aside_under === asideUnder)) return '';
		const was = data.items.filter((b) => b.probability >= data!.counts_from).length;
		const by = likely.length - was;
		return by === 0 ? '' : ` (${number(Math.abs(by))} ${by < 0 ? 'fewer' : 'more'} than now)`;
	});
</script>

{#if failed}
	<p class="preview">This week’s birds couldn’t be loaded.</p>
{:else if data && !data.available}
	<p class="preview">This week’s birds will show here once the station’s location is set and BirdNET has worked out which birds live there.</p>
{:else if data}
	<div class="preview" id="expected-birds">
		<p class="says">
			<strong>This week, {plural(likely.length, 'bird')} {likely.length === 1 ? 'is' : 'are'} likely here{change}</strong>{#if possible.length}, and {number(possible.length)}
				more {possible.length === 1 ? 'is' : 'are'} possible{/if}.
			{asideUnder > 0 ? 'Any other bird is unlikely this week and will be set aside if it’s heard.' : 'No birds are set aside.'}
		</p>
		{#if likely.length + possible.length}
			<button class="all" type="button" aria-expanded={open} aria-controls="expected-list" onclick={() => (open = !open)}>
				{open ? 'Hide them' : 'See which'}
			</button>
			{#if open}
				<!-- (A box that scrolls has to take the keyboard, or its end can't be reached without a mouse.) -->
				<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
				<div class="lists" id="expected-list" tabindex="0" role="group" aria-label="This week’s birds">
					{#each [{ title: 'Likely here', birds: likely, band: 'likely' }, { title: 'Possible', birds: possible, band: 'possible' }] as part (part.band)}
						{#if part.birds.length}
							<h4><i class={part.band} aria-hidden="true"></i>{part.title}</h4>
							<ul class="birds">
								{#each part.birds as bird (bird.sci_name)}
									<li>
										<span class="name">{bird.common_name}</span>
										{#if bird.heard_here}<span class="here" title="Heard at this station"><Icon name="check" size={12} weight={2.6} /><span class="visually-hidden">heard here</span></span>{/if}
										<span class="chance mono">{score(bird.probability)}</span>
									</li>
								{/each}
							</ul>
						{/if}
					{/each}
					<p class="foot">The number shows how likely each bird is this week, on the scale above. A check mark means it has been heard here before.</p>
				</div>
			{/if}
		{/if}
	</div>
{/if}

<style>
	.preview {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 12px 14px;
		border-radius: 12px;
		background: var(--sunken);
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.says strong {
		color: var(--ink);
	}
	.lists {
		display: flex;
		flex-direction: column;
		gap: 6px;
		max-height: 220px;
		padding-right: 8px;
		overflow-y: auto;
	}
	h4 {
		display: flex;
		align-items: center;
		gap: 7px;
		margin-top: 4px;
		font-size: 13px;
		font-weight: 650;
		color: var(--ink);
	}
	h4 i {
		width: 10px;
		height: 10px;
		border-radius: 3px;
	}
	i.likely {
		background: var(--moss);
	}
	i.possible {
		background: var(--heat-2);
	}
	.birds {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
		gap: 2px 18px;
	}
	.birds li {
		display: flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
		padding: 3px 0;
		font-size: 13.5px;
		color: var(--ink);
	}
	.name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.here {
		display: inline-flex;
		color: var(--moss-ink);
		flex-shrink: 0;
	}
	.chance {
		margin-left: auto;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.all {
		align-self: flex-start;
		padding: 2px 0;
		border: 0;
		background: none;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.all:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.foot {
		font-size: 12.5px;
		color: var(--ink-3);
	}
</style>
