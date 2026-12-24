<script lang="ts">
	/**
	 * Choosing a bird by name, to say which bird something really was (Review's "No, another bird",
	 * a detection's page, Recordings) or which birds a setting is about: this station's birds first,
	 * then every other bird BirdNET knows. Arrow keys move, Enter chooses, Esc closes.
	 */
	import { tick } from 'svelte';
	import BirdArt from './BirdArt.svelte';
	import Icon from './Icon.svelte';
	import { api, type FoundBird } from '$lib/api';

	let {
		open = $bindable(false),
		title = 'Which bird is it?',
		lead = '',
		exclude = '',
		onchoose
	}: {
		open?: boolean;
		title?: string;
		lead?: string;
		/** A bird to leave out (the one it's filed under now), by scientific name. */
		exclude?: string;
		onchoose: (bird: FoundBird) => void;
	} = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let input = $state<HTMLInputElement | null>(null);
	let list = $state<HTMLDivElement | null>(null);
	let query = $state('');
	let found = $state<FoundBird[]>([]);
	let active = $state(0);
	let loading = $state(false);
	let failed = $state(false);
	let asked = 0;

	const shown = $derived(found.filter((b) => b.sci_name !== exclude));

	async function look(text: string) {
		const mine = ++asked;
		loading = true;
		failed = false;
		try {
			const answer = await api.searchBirds(text);
			if (mine === asked) {
				found = answer.items;
				active = 0;
			}
		} catch {
			if (mine === asked) failed = true;
		} finally {
			if (mine === asked) loading = false;
		}
	}

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			query = '';
			found = [];
			dialog.showModal();
			look('');
			tick().then(() => input?.focus());
		} else if (!open && dialog.open) dialog.close();
	});

	// Ask as they type, a moment after the last key.
	let waiting: ReturnType<typeof setTimeout> | null = null;
	function typed() {
		if (waiting) clearTimeout(waiting);
		const text = query;
		waiting = setTimeout(() => look(text), 140);
	}

	function choose(bird: FoundBird | undefined) {
		if (!bird) return;
		open = false;
		onchoose(bird);
	}

	function onKey(e: KeyboardEvent) {
		const n = shown.length;
		if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
			e.preventDefault();
			if (!n) return;
			active = (active + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
			tick().then(() => list?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' }));
		} else if (e.key === 'Enter') {
			e.preventDefault();
			choose(shown[active]);
		}
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog bind:this={dialog} aria-labelledby="picker-title" onclose={() => (open = false)} onclick={(e) => e.target === dialog && (open = false)}>
	<div class="box">
		<header>
			<h2 class="section-title" id="picker-title">{title}</h2>
			{#if lead}<p>{lead}</p>{/if}
		</header>
		<div class="ask">
			<Icon name="search" size={18} />
			<input
				bind:this={input}
				bind:value={query}
				oninput={typed}
				onkeydown={onKey}
				type="text"
				role="combobox"
				aria-label="Find a bird by name"
				aria-expanded="true"
				aria-controls="picker-results"
				aria-autocomplete="list"
				aria-activedescendant={shown.length ? `picker-bird-${active}` : undefined}
				placeholder="Type part of its name"
				autocomplete="off"
				spellcheck="false"
			/>
		</div>
		<div class="results" id="picker-results" role="listbox" aria-label="Birds" bind:this={list}>
			{#each shown as bird, i (bird.sci_name)}
				<!-- svelte-ignore a11y_click_events_have_key_events -->
				<div class="bird" class:on={i === active} id="picker-bird-{i}" role="option" tabindex="-1" aria-selected={i === active} onclick={() => choose(bird)} onmousemove={() => (active = i)}>
					<BirdArt sci={bird.sci_name} size={40} radius={10} />
					<span class="text">
						<span class="bird-name name">{bird.common_name}</span>
						<span class="latin sci">{bird.sci_name}</span>
					</span>
					{#if bird.heard_here}<span class="chip chip-moss">Heard here</span>{/if}
				</div>
			{:else}
				<p class="none">
					{#if failed}The list of birds couldn’t be read. Try again in a moment.
					{:else if loading}Looking…
					{:else if query.trim()}No bird BirdNET knows has “{query.trim()}” in its name.
					{:else}Type a name to find any bird BirdNET knows.{/if}
				</p>
			{/each}
		</div>
		<footer>
			<button class="btn btn-line" type="button" onclick={() => (open = false)}>Cancel</button>
		</footer>
	</div>
</dialog>

<style>
	dialog {
		width: min(520px, calc(100vw - 24px));
		max-height: min(620px, calc(100dvh - 24px));
		margin: 9vh auto auto;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: var(--radius-lg);
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow);
		overflow: hidden;
	}
	dialog::backdrop {
		background: color-mix(in oklab, var(--deep) 46%, transparent);
	}
	.box {
		display: flex;
		flex-direction: column;
		max-height: min(620px, calc(100dvh - 24px));
	}
	header {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 20px 22px 12px;
	}
	header p {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.ask {
		display: flex;
		align-items: center;
		gap: 10px;
		margin: 0 16px;
		padding: 0 14px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		color: var(--ink-2);
	}
	.ask:focus-within {
		outline: 2px solid var(--moss);
		outline-offset: 1px;
		border-color: transparent;
	}
	input {
		flex: 1;
		min-width: 0;
		height: 46px;
		border: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		font-size: 15.5px;
	}
	input:focus {
		outline: none;
	}
	.results {
		flex: 1;
		min-height: 120px;
		overflow-y: auto;
		padding: 8px;
		margin-top: 6px;
	}
	.bird {
		display: grid;
		grid-template-columns: 40px minmax(0, 1fr) auto;
		align-items: center;
		gap: 12px;
		min-height: 56px;
		padding: 6px 10px;
		border-radius: 12px;
		cursor: pointer;
	}
	.bird.on {
		background: var(--moss-soft);
	}
	.text {
		display: flex;
		flex-direction: column;
		min-width: 0;
		line-height: 1.3;
	}
	.name {
		font-size: 16.5px;
	}
	.sci {
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.none {
		padding: 20px 14px;
		font-size: 14px;
		color: var(--ink-2);
	}
	footer {
		display: flex;
		justify-content: flex-end;
		padding: 12px 16px;
		border-top: 1px solid var(--line);
	}
</style>
