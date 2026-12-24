<script lang="ts">
	/**
	 * Which birds anyone is told about: every bird but the ones named here, or only the birds on a
	 * list. Any bird BirdNET knows can be chosen, heard here yet or not. A change applies at once;
	 * each place alerts go still makes its own choices after this. It stands in a settings group
	 * (SettingGroup), as that group's rows.
	 */
	import { onMount } from 'svelte';
	import BirdArt from './BirdArt.svelte';
	import BirdPicker from './BirdPicker.svelte';
	import Icon from './Icon.svelte';
	import OptionList from './OptionList.svelte';
	import { api, ApiError, type AlertBirds, type FoundBird, type RuleBird } from '$lib/api';
	import { settingsEditor } from '$lib/settings.svelte';

	let birds = $state<AlertBirds | null>(null);
	/** The choice shown: what the station goes by, or the one being saved. */
	let mode = $state<'all' | 'listed'>('all');
	let failed = $state<string | null>(null);
	let said = $state<{ ok: boolean; text: string } | null>(null);
	let busy = $state(false);
	let pickerOpen = $state(false);
	let adding = $state<'never' | 'listed'>('never');

	const MODES: { value: 'all' | 'listed'; title: string; text: string }[] = [
		{ value: 'all', title: 'Every bird', text: '…except any you name below.' },
		{ value: 'listed', title: 'Only the birds on a list', text: 'Nothing about any other bird, a new one included.' }
	];

	async function load() {
		try {
			birds = await api.alertBirds();
			mode = birds.mode;
			failed = null;
		} catch (e) {
			failed = e instanceof ApiError ? e.message : 'The lists couldn’t be loaded.';
		}
	}
	onMount(load);

	async function act(work: () => Promise<unknown>, text: string) {
		busy = true;
		said = null;
		try {
			await work();
			await load();
			said = { ok: true, text };
		} catch (e) {
			said = { ok: false, text: e instanceof ApiError ? e.message : 'That didn’t save. Is the station online?' };
		} finally {
			busy = false;
		}
	}

	// The station's choice between the two is one of its settings; it is saved the moment it changes.
	async function setMode() {
		const chosen = mode;
		await act(
			async () => {
				await settingsEditor.load(true);
				if (!(await settingsEditor.save((d) => (d.alerts.birds = chosen)))) throw new ApiError(0, settingsEditor.error ?? 'That didn’t save.');
			},
			chosen === 'listed' ? 'From now on, alerts are only about the birds on the list.' : 'From now on, alerts are about every bird again.'
		);
		if (birds) mode = birds.mode; // what the station goes by, whether or not that saved
	}

	function add(list: 'never' | 'listed') {
		adding = list;
		pickerOpen = true;
	}

	const chosen = (bird: FoundBird) =>
		adding === 'never'
			? act(() => api.setAlertBird(bird.sci_name, { never: true }), `No one will be told about the ${bird.common_name}.`)
			: act(() => api.setAlertBird(bird.sci_name, { listed: true }), `The ${bird.common_name} is on the list.`);

	const remove = (bird: RuleBird, list: 'never' | 'listed') =>
		list === 'never'
			? act(() => api.setAlertBird(bird.sci_name, { never: false }), `The ${bird.common_name} is told about again, like other birds.`)
			: act(() => api.setAlertBird(bird.sci_name, { listed: false }), `The ${bird.common_name} is off the list.`);
</script>

{#if failed}
	<div class="block"><p class="form-error" role="alert">{failed}</p></div>
{:else if !birds}
	<div class="block"><div class="skeleton" style="height: 120px" aria-hidden="true"></div></div>
{:else}
	<OptionList name="alert-birds" label="Which birds alerts are about" options={MODES} bind:value={mode} disabled={busy} onchange={setMode} />

	{#snippet list(key: 'never' | 'listed', title: string, none: string)}
		<div class="block list">
			<div class="list-head">
				<h3>{title}</h3>
				<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => add(key)}><Icon name="plus" size={15} />Add a bird</button>
			</div>
			{#if birds && birds[key].length}
				<ul class="birds" aria-label={title}>
					{#each birds[key] as bird (bird.sci_name)}
						<li>
							<BirdArt sci={bird.sci_name} size={32} radius={9} />
							<a class="bird-name" href="/birds/{bird.species_id}">{bird.common_name}</a>
							<button class="x" type="button" disabled={busy} onclick={() => remove(bird, key)} aria-label="Take the {bird.common_name} off “{title}”">
								<Icon name="x" size={14} />
							</button>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="none">{none}</p>
			{/if}
		</div>
	{/snippet}

	{#if birds.mode === 'listed'}
		{@render list('listed', 'The birds you hear about', 'No bird is on the list yet, so no alerts about birds are sent.')}
	{/if}
	<!-- With a list of birds to hear about, every other bird is quiet already: this one only shows what it still overrides. -->
	{#if birds.mode === 'all' || birds.never.length}
		{@render list('never', 'Never tell anyone about', 'No bird is left out.')}
	{/if}
	{#if said}<div class="block"><p class={said.ok ? 'saved' : 'form-error'} role="status">{said.text}</p></div>{/if}
{/if}

<BirdPicker
	bind:open={pickerOpen}
	title={adding === 'never' ? 'Which bird should stay quiet?' : 'Which bird do you want to hear about?'}
	lead={adding === 'never' ? 'It is still detected and counted; there are just no alerts about it.' : 'Alerts will be about this bird and the others on the list, and no other.'}
	onchoose={chosen}
/>

<style>
	.list {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.list-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 14px;
	}
	h3 {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
	}
	.list-head .btn {
		flex-shrink: 0;
	}
	.none {
		font-size: 13.5px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.birds {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.birds li {
		display: flex;
		align-items: center;
		gap: 9px;
		padding: 4px 4px 4px 5px;
		border: 1px solid var(--line);
		border-radius: 13px;
		background: var(--surface);
		font-size: 15.5px;
	}
	.birds a {
		color: var(--ink);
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
		.x {
			width: 44px;
			height: 44px;
		}
	}
</style>
