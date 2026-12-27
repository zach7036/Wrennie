<script lang="ts">
	/**
	 * Which birds the station counts: birds never counted, birds always allowed past the location
	 * filter, the birds it listens for when it listens only for some, and birds counted from a score
	 * of their own. Any bird BirdNET knows can be chosen, heard here yet or not. A change applies at
	 * once (the station takes it up within a few seconds); there is nothing to save. It stands in a
	 * settings group (SettingGroup), as that group's rows.
	 */
	import { onMount } from 'svelte';
	import BirdArt from './BirdArt.svelte';
	import BirdPicker from './BirdPicker.svelte';
	import ConfirmDialog from './ConfirmDialog.svelte';
	import Icon from './Icon.svelte';
	import { api, ApiError, type BirdRule, type FoundBird, type RuleBird, type Rules } from '$lib/api';
	import { fixed, plural } from '$lib/format';

	type ListKey = 'never' | 'always' | 'only';

	let {
		rules = $bindable(null)
	}: {
		/** The lists as the station has them, for a page that says what is in force. */
		rules?: Rules | null;
	} = $props();

	let failed = $state<string | null>(null);
	let said = $state<{ ok: boolean; text: string } | null>(null);
	let busy = $state(false);
	let pickerOpen = $state(false);
	let adding = $state<ListKey | 'score'>('never');
	// The first bird on "Listen only for" silences every other bird: ask before doing that.
	let onlyFirst = $state<FoundBird | null>(null);
	let onlyOpen = $state(false);

	const LISTS: { key: ListKey; title: string; hint: string; none: string; pick: string }[] = [
		{
			key: 'never',
			title: 'Never listen for',
			hint: 'For a bird BirdNET keeps detecting by mistake. It won’t be detected or recorded at all. To keep its recordings and only leave it out of your counts, use “Never count this bird” on its page instead.',
			none: 'No birds on this list.',
			pick: 'Which bird should the station never listen for?'
		},
		{
			key: 'always',
			title: 'Always allow',
			hint: 'These birds count even when they’re unlikely here. They’re never set aside and never wait for your approval.',
			none: 'No birds on this list.',
			pick: 'Which bird should always be allowed?'
		},
		{
			key: 'only',
			title: 'Listen only for',
			hint: 'If you add any birds here, the station ignores all others. Nothing else is detected or recorded.',
			none: 'The station listens for every bird.',
			pick: 'Which bird should the station listen for?'
		}
	];
	const SCORES = [0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95];

	async function load() {
		try {
			rules = await api.rules();
			failed = null;
		} catch (e) {
			failed = e instanceof ApiError ? e.message : 'The lists couldn’t be loaded.';
		}
	}
	onMount(load);

	async function change(bird: { sci_name: string; common_name: string }, what: { rule?: BirdRule; min_conf?: number | null }, text: string) {
		busy = true;
		said = null;
		try {
			await api.setRule(bird.sci_name, what);
			await load();
			said = { ok: true, text };
		} catch (e) {
			said = { ok: false, text: e instanceof ApiError ? e.message : 'That didn’t save. Is the station online?' };
		} finally {
			busy = false;
		}
	}

	function add(key: ListKey | 'score') {
		adding = key;
		pickerOpen = true;
	}

	function chosen(bird: FoundBird) {
		if (adding === 'score') {
			// A little under the station's own score to start from; the list lets it be set exactly.
			const start = SCORES.reduce((best, s) => (Math.abs(s - (rules!.min_conf - 0.1)) < Math.abs(best - (rules!.min_conf - 0.1)) ? s : best));
			change(bird, { min_conf: start }, `The ${bird.common_name} now needs a score of ${fixed(start, 2)} to count.`);
			return;
		}
		if (adding === 'only' && rules && !rules.only.length) {
			onlyFirst = bird;
			onlyOpen = true;
			return;
		}
		const words: Record<ListKey, string> = {
			never: `The station won’t listen for the ${bird.common_name} from now on.`,
			always: `The ${bird.common_name} is always allowed now.`,
			only: `The station now listens for the ${bird.common_name}.`
		};
		change(bird, { rule: adding }, words[adding]);
	}

	async function listenOnly() {
		const bird = onlyFirst;
		onlyOpen = false;
		if (bird) await change(bird, { rule: 'only' }, `The station now listens only for the ${bird.common_name}.`);
	}

	const remove = (bird: RuleBird, key: ListKey) =>
		change(bird, { rule: 'auto' }, key === 'only' ? `The ${bird.common_name} is off the list.` : `The ${bird.common_name} now follows the station’s usual rules.`);

	const picker = $derived.by(() => {
		if (adding === 'score') return { title: 'Which bird gets its own score?', lead: 'Use a lower score for a quiet bird you know is here, or a higher one for a bird that’s often a mistake.' };
		const list = LISTS.find((l) => l.key === adding)!;
		return { title: list.pick, lead: list.hint };
	});
</script>

{#if failed}
	<div class="block"><p class="form-error" role="alert">{failed}</p></div>
{:else if !rules}
	<div class="block"><div class="skeleton" style="height: 180px" aria-hidden="true"></div></div>
{:else}
	{#if rules.only.length}
		<div class="block">
			<p class="only-on" role="note">
				<Icon name="headphones" size={17} />
				<span>
					The station is only listening for {rules.only.length === 1 ? 'this one bird' : `these ${plural(rules.only.length, 'bird')}`}.
					Every other bird is ignored until you clear the “Listen only for” list below.
				</span>
			</p>
		</div>
	{/if}
	{#each LISTS as list (list.key)}
		{@const birds = rules[list.key]}
		<div class="block list" id="rule-{list.key}">
			<div class="list-head">
				<div class="list-text">
					<h3>{list.title}</h3>
					<p class="hint">{list.hint}</p>
				</div>
				<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => add(list.key)}><Icon name="plus" size={15} />Add a bird</button>
			</div>
			{#if birds.length}
				<ul class="birds" aria-label={list.title}>
					{#each birds as bird (bird.sci_name)}
						<li>
							<BirdArt sci={bird.sci_name} size={32} radius={9} />
							<a class="bird-name" href="/birds/{bird.species_id}">{bird.common_name}</a>
							<button class="x" type="button" disabled={busy} onclick={() => remove(bird, list.key)} aria-label="Remove the {bird.common_name} from “{list.title}”">
								<Icon name="x" size={14} />
							</button>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="none">{list.none}</p>
			{/if}
		</div>
	{/each}
	<div class="block list" id="rule-score">
		<div class="list-head">
			<div class="list-text">
				<h3>Birds with their own score</h3>
				<p class="hint">
					Give a bird its own minimum score instead of the station’s ({fixed(rules.min_conf, 2)}). Use a lower score for a quiet bird you
					know is here, or a higher one for a bird that’s often a mistake. This only affects new detections.
				</p>
			</div>
			<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => add('score')}><Icon name="plus" size={15} />Add a bird</button>
		</div>
		{#if rules.thresholds.length}
			<ul class="scores" aria-label="Birds with a score of their own">
				{#each rules.thresholds as bird (bird.sci_name)}
					<li>
						<BirdArt sci={bird.sci_name} size={32} radius={9} />
						<a class="bird-name" href="/birds/{bird.species_id}">{bird.common_name}</a>
						<label>
							<span class="visually-hidden">Minimum score for the {bird.common_name}</span>
							<select
								value={bird.min_conf}
								disabled={busy}
								onchange={(e) => change(bird, { min_conf: Number(e.currentTarget.value) }, `The ${bird.common_name} now needs a score of ${fixed(Number(e.currentTarget.value), 2)} to count.`)}
							>
								{#if !SCORES.includes(bird.min_conf)}<option value={bird.min_conf}>{fixed(bird.min_conf, 2)}</option>{/if}
								{#each SCORES as s (s)}<option value={s}>{fixed(s, 2)}</option>{/each}
							</select>
						</label>
						<button class="x" type="button" disabled={busy} onclick={() => change(bird, { min_conf: null }, `The ${bird.common_name} uses the station’s score again.`)} aria-label="Give the {bird.common_name} the station’s score again">
							<Icon name="x" size={14} />
						</button>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="none">Every bird uses the station’s score.</p>
		{/if}
	</div>
	{#if said}<div class="block"><p class={said.ok ? 'saved' : 'form-error'} role="status">{said.text}</p></div>{/if}
{/if}

<BirdPicker bind:open={pickerOpen} title={picker.title} lead={picker.lead} onchoose={chosen} />

<ConfirmDialog bind:open={onlyOpen} title="Listen only for the {onlyFirst?.common_name ?? 'bird'}?" action="Listen only for it" {busy} onconfirm={listenOnly}>
	<p>
		The station will ignore every other bird. Nothing else will be detected, counted or recorded until this list is empty again. Earlier
		detections aren’t affected.
	</p>
	<p>You can add more birds to listen for afterwards.</p>
</ConfirmDialog>

<style>
	.only-on {
		display: flex;
		align-items: flex-start;
		gap: 10px;
		padding: 12px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 14px;
		font-weight: 600;
		line-height: 1.45;
	}
	.list {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.list-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 16px;
	}
	.list-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	h3 {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
	}
	.hint,
	.none {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.list-head .btn {
		flex-shrink: 0;
	}
	.birds,
	.scores {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.scores {
		flex-direction: column;
	}
	.birds li,
	.scores li {
		display: flex;
		align-items: center;
		gap: 9px;
		padding: 4px 4px 4px 5px;
		border: 1px solid var(--line);
		border-radius: 13px;
		background: var(--surface);
		font-size: 15.5px;
	}
	.birds a,
	.scores a {
		color: var(--ink);
	}
	.scores li a {
		flex: 1;
		min-width: 0;
	}
	.scores select {
		height: 36px;
		padding: 0 8px;
		border: 1px solid var(--line-2);
		border-radius: 10px;
		background: var(--surface);
		color: var(--ink);
		font: inherit;
		font-size: 13.5px;
		font-weight: 600;
	}
	.x {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 32px;
		height: 32px;
		border: 0;
		border-radius: 9px;
		background: transparent;
		color: var(--ink-3);
	}
	.x:hover:not(:disabled) {
		background: var(--sunken);
		color: var(--ink);
	}
	.saved {
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14px;
	}
	@media (max-width: 600px) {
		.list-head {
			flex-direction: column;
			gap: 10px;
		}
		.x {
			width: 44px;
			height: 44px;
		}
		.scores select {
			height: 44px;
		}
	}
</style>
