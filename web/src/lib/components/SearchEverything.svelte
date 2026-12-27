<script lang="ts">
	/**
	 * Search everything: one box for birds, days, pages, settings, a few things to do, and where
	 * what people knew from BirdNET-Pi lives now. Opened with Ctrl/⌘K or the search box in the top
	 * bar. The answers stand under small headings, the best one ready to open: arrow keys move,
	 * Enter opens, Esc closes, and the foot of the box says so.
	 *
	 * Birds are the station's own first, then any other bird the BirdNET model knows (asked of the
	 * station a moment after the last key, for anyone with an account). Each says which it is: “On
	 * your list” or “Not heard here yet”. Opening one never heard gives it a page of its own.
	 */
	import { goto } from '$app/navigation';
	import { tick } from 'svelte';
	import BirdArt from './BirdArt.svelte';
	import Icon from './Icon.svelte';
	import { api, type FoundBird } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { longDate } from '$lib/format';
	import { prefs, type ThemeMode } from '$lib/prefs.svelte';
	import { search, suggestions, type Hit } from '$lib/search';
	import { searchUI } from '$lib/search.svelte';
	import { station } from '$lib/station.svelte';
	import { named, oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let dialog = $state<HTMLDialogElement | null>(null);
	let input = $state<HTMLInputElement | null>(null);
	let list = $state<HTMLDivElement | null>(null);
	let query = $state('');
	let active = $state(0);

	const level = $derived(auth.me?.level ?? 'public');
	const today = $derived(station.info?.local_date ?? new Date().toISOString().slice(0, 10));
	const asked = $derived(query.trim() !== '');
	// Birds that aren't on the station's list, by name. (A share link's visitor sees the station's own.)
	const anyBird = $derived(auth.can('viewer'));
	let others = $state<FoundBird[]>([]);
	let asking = 0;
	let soon: ReturnType<typeof setTimeout> | null = null;
	$effect(() => {
		const text = query.trim();
		const may = anyBird && searchUI.open;
		if (soon) clearTimeout(soon);
		const mine = ++asking;
		if (!may || text.length < 2) {
			others = [];
			return;
		}
		soon = setTimeout(() => {
			api.searchBirds(text).then(
				(found) => {
					if (mine === asking) others = found.items.filter((b) => !b.heard_here);
				},
				() => {} // (offline, or the station busy: its own birds are still found)
			);
		}, 150);
	});
	const hits = $derived<Hit[]>(asked ? search(query, { level, birds: searchUI.birds, others, anyBird, today, dayLabel: longDate }) : suggestions(level));
	// The hits under their headings, each knowing its place in the whole list (for the arrow keys).
	// Before anything is typed they are places to go, and their heading says that.
	const groups = $derived.by(() => {
		const out: { name: string; items: { hit: Hit; index: number }[] }[] = [];
		hits.forEach((hit, index) => {
			const name = asked ? hit.group : 'Go to';
			const last = out[out.length - 1];
			if (last?.name === name) last.items.push({ hit, index });
			else out.push({ name, items: [{ hit, index }] });
		});
		return out;
	});

	$effect(() => {
		if (!dialog) return;
		if (searchUI.open && !dialog.open) {
			query = '';
			active = 0;
			dialog.showModal();
			tick().then(() => input?.focus());
		} else if (!searchUI.open && dialog.open) dialog.close();
	});

	// A new question starts at its best answer.
	$effect(() => {
		void query;
		active = 0;
	});

	async function choose(hit: Hit | undefined) {
		if (!hit) return;
		if (hit.action) {
			const [what, value] = [hit.action.slice(0, hit.action.indexOf(':')), hit.action.slice(hit.action.indexOf(':') + 1)];
			if (hit.action === 'signout') {
				searchUI.hide();
				await auth.logout();
				await goto('/login', { replaceState: true });
				return;
			}
			if (what === 'lookup') {
				// A bird the station has never heard: it is given its page, and that opens.
				searchUI.hide();
				try {
					const bird = await api.lookUpBird(value);
					await goto(`/birds/${bird.species_id}`);
				} catch {
					// (the station couldn't be asked: nothing opens, and the search can be tried again)
				}
				return;
			}
			if (what === 'theme') prefs.choose('theme', value as ThemeMode);
			else if (what === 'download') window.location.href = value;
			searchUI.hide();
			return;
		}
		if (!hit.href) return; // something left out of Wrennie, with nowhere to go: the row says why
		searchUI.hide();
		if (hit.href.startsWith('/api/')) window.open(hit.href, '_blank', 'noopener');
		else await goto(hit.href);
	}

	function onKey(e: KeyboardEvent) {
		const n = hits.length;
		if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
			e.preventDefault();
			if (!n) return;
			active = (active + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
			tick().then(() => list?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' }));
		} else if (e.key === 'Home' && n) {
			e.preventDefault();
			active = 0;
		} else if (e.key === 'End' && n) {
			e.preventDefault();
			active = n - 1;
		} else if (e.key === 'Enter') {
			e.preventDefault();
			choose(hits[active]);
		}
	}

	// A click on the dimmed page around the box closes it.
	function onBackdrop(e: MouseEvent) {
		if (e.target === dialog) searchUI.hide();
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog bind:this={dialog} aria-label="Search everything" onclose={() => searchUI.hide()} onclick={onBackdrop}>
	<div class="box">
		<div class="ask">
			<Icon name="search" size={21} />
			<input
				bind:this={input}
				bind:value={query}
				onkeydown={onKey}
				type="text"
				role="combobox"
				aria-label="Search birds, days, pages and settings"
				aria-expanded="true"
				aria-controls="search-results"
				aria-autocomplete="list"
				aria-activedescendant={hits.length ? `search-hit-${active}` : undefined}
				placeholder="Search birds, days and settings"
				autocomplete="off"
				autocapitalize="off"
				spellcheck="false"
			/>
			<button type="button" class="esc" onclick={() => searchUI.hide()} aria-label="Close search">Esc</button>
		</div>

		<div class="answers" bind:this={list}>
			<div class="results" id="search-results" role="listbox" aria-label="Results">
				{#each groups as g (g.name)}
					<div class="group" role="group" aria-label={named(g.name)}>
						<div class="group-name" aria-hidden="true">{named(g.name)}</div>
						{#each g.items as { hit, index } (index)}
							<!-- svelte-ignore a11y_click_events_have_key_events -->
							<div
								class="hit"
								class:on={index === active}
								class:still={!hit.href && !hit.action}
								id="search-hit-{index}"
								role="option"
								tabindex="-1"
								aria-selected={index === active}
								onclick={() => choose(hit)}
								onmousemove={() => (active = index)}
							>
								<span class="art" aria-hidden="true">
									{#if hit.group === 'Birds'}<BirdArt sci={hit.sub} size={44} radius={11} />{:else}<Icon name={hit.icon} size={20} />{/if}
								</span>
								<span class="text">
									<span class="title" class:bird-name={hit.group === 'Birds'}>{hit.title}</span>
									<span class="sub" class:latin={hit.group === 'Birds'}>{hit.sub}</span>
								</span>
								{#if hit.href || hit.action || hit.chip}
									<span class="end">
										{#if hit.chip}<span class="chip where chip-{hit.chip.tone}">{hit.chip.text}</span>{/if}
										{#if hit.href || hit.action}
											<span class="go" aria-hidden="true">
												{#if index === active}<kbd>Enter</kbd>{/if}
												{#if hit.href || hit.chip}<Icon name="chevRight" size={17} />{/if}
											</span>
										{/if}
									</span>
								{/if}
							</div>
						{/each}
					</div>
				{/each}
			</div>
			{#if !hits.length}
				<p class="aside alone">Nothing found for “{query.trim()}”. Try a bird’s name, a day like “yesterday” or “May 12”, or a setting.</p>
			{:else if !asked}
				<p class="aside">Coming from {old}? Search for the name you knew there, like “Apprise” or “Species Stats”.</p>
			{/if}
		</div>

		<p class="foot" aria-hidden="true">
			<span><kbd>↑</kbd><kbd>↓</kbd>move</span>
			<span><kbd>Enter</kbd>open</span>
			<span><kbd>Esc</kbd>close</span>
		</p>
	</div>
</dialog>

<style>
	dialog {
		--top: clamp(12px, 11vh, 96px);
		width: min(700px, calc(100vw - 24px));
		max-width: none; /* (the browser would hold a dialog further from the sides than a phone can spare) */
		max-height: min(680px, calc(100dvh - var(--top) - 24px));
		margin: var(--top) auto auto;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: 22px;
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow-lg);
		overflow: hidden;
	}
	dialog[open] {
		animation: rise 0.18s ease-out;
	}
	dialog::backdrop {
		background: color-mix(in oklab, var(--deep) 46%, transparent);
		backdrop-filter: blur(3px);
		-webkit-backdrop-filter: blur(3px);
	}
	.box {
		display: flex;
		flex-direction: column;
		max-height: min(680px, calc(100dvh - var(--top) - 24px));
	}
	.ask {
		display: flex;
		align-items: center;
		gap: 14px;
		flex: none;
		height: 66px;
		padding: 0 16px 0 22px;
		border-bottom: 1px solid var(--line);
		color: var(--ink-2);
	}
	input {
		flex: 1;
		min-width: 0;
		height: 100%;
		border: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		font-size: 19px;
		caret-color: var(--moss);
	}
	input:focus {
		outline: none;
	}
	input::placeholder {
		color: var(--ink-3);
	}
	input:placeholder-shown {
		text-overflow: ellipsis;
	}
	/* A key, drawn as one: in the row that is ready, at the foot, and the button that closes. */
	kbd,
	.esc {
		display: inline-grid;
		place-items: center;
		min-width: 24px;
		height: 22px;
		padding: 0 6px;
		border: 1px solid var(--line-2);
		border-radius: 6px;
		background: var(--surface);
		color: var(--ink-2);
		font-family: var(--sans);
		font-size: 11.5px;
		font-weight: 600;
		line-height: 1;
	}
	.esc {
		flex: none;
		min-width: 44px;
		height: 30px;
		border-radius: 8px;
		font-size: 12px;
	}
	.esc:hover {
		background: var(--sunken);
		color: var(--ink);
	}
	.answers {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		padding: 6px 10px 10px;
	}
	.group-name {
		padding: 10px 12px 6px;
		font-size: 12.5px;
		font-weight: 600;
		line-height: 1.3;
		color: var(--ink-3);
	}
	.hit {
		display: grid;
		grid-template-columns: 44px minmax(0, 1fr) auto;
		align-items: center;
		gap: 14px;
		min-height: 58px;
		padding: 7px 12px;
		border-radius: 14px;
		cursor: pointer;
	}
	.hit.still {
		cursor: default;
	}
	.hit.on {
		background: var(--moss-soft);
	}
	.art {
		display: grid;
		place-items: center;
		width: 44px;
		height: 44px;
		border-radius: 11px;
		background: var(--moss-soft);
		color: var(--moss-ink);
		overflow: hidden;
	}
	/* On the row that is ready the tile would vanish into its ground: it takes the card's. */
	.hit.on .art {
		background: var(--surface);
	}
	.text {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
		line-height: 1.3;
	}
	.title {
		font-size: 15px;
		font-weight: 650;
		color: var(--ink);
	}
	.title.bird-name {
		font-size: 18px;
		font-weight: 500;
		line-height: 1.2;
	}
	.sub {
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.sub.latin {
		font-size: 14.5px;
		color: var(--ink-3);
	}
	.end {
		display: inline-flex;
		align-items: center;
		gap: 10px;
	}
	/* Whether a bird is on the station's list. */
	.where {
		padding: 2px 9px;
		font-size: 12px;
		white-space: nowrap;
	}
	.hit.on .where {
		background: var(--surface);
	}
	.go {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		color: var(--ink-3);
	}
	.hit.on .go {
		color: var(--moss-ink);
	}
	.aside {
		padding: 12px 12px 6px;
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
	/* (Nothing was found: the line stands alone, so it is said at the size of an answer.) */
	.aside.alone {
		padding: 18px 12px 12px;
		font-size: 14.5px;
		color: var(--ink-2);
	}
	.foot {
		display: flex;
		flex: none;
		gap: 20px;
		padding: 12px 22px;
		border-top: 1px solid var(--line);
		background: var(--sunken);
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.foot span {
		display: inline-flex;
		align-items: center;
		gap: 5px;
	}
	.foot kbd + kbd {
		margin-left: -1px;
	}

	/* A phone: the box takes the top of the screen, and there are no keys to tell of. */
	@media (max-width: 640px) {
		dialog {
			--top: 12px;
			border-radius: 20px;
		}
		.ask {
			height: 58px;
			padding: 0 10px 0 16px;
			gap: 10px;
		}
		input {
			font-size: 17px;
		}
		.answers {
			padding: 4px 6px 8px;
		}
		.hit {
			gap: 12px;
			padding: 7px 10px;
		}
		.go kbd,
		.foot {
			display: none;
		}
		/* (A bird's name keeps the width of the row: what it is said to be goes under it.) */
		.hit:has(.where) {
			grid-template-columns: 44px minmax(0, 1fr);
			row-gap: 5px;
		}
		.hit:has(.where) .end {
			grid-column: 2;
		}
		.hit:has(.where) .go {
			display: none;
		}
	}
</style>
