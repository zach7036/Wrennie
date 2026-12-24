<script lang="ts">
	/**
	 * The eBird checklists, before they are downloaded: the dates, where they were made, what kind
	 * of checklist they are and who was listening, with a look at the file's first lines. What is
	 * typed here is remembered on this device, for the next time.
	 */
	import Icon from './Icon.svelte';
	import { api, type EbirdOptions, type EbirdPreview } from '$lib/api';
	import { longDate, number, plural } from '$lib/format';
	import { station } from '$lib/station.svelte';

	let { open = $bindable(false), from, to }: { open?: boolean; from: string; to: string } = $props();

	type Kept = Pick<EbirdOptions, 'location' | 'state' | 'country' | 'protocol' | 'observers' | 'comments'>;
	const KEY = 'wrennie.ebird';
	const fresh = (): Kept => ({ location: '', state: '', country: '', protocol: 'stationary', observers: 1, comments: '' });
	const KINDS: { value: Kept['protocol']; title: string; hint: string }[] = [
		{ value: 'stationary', title: 'Stationary', hint: 'A checklist for each hour, as long as the station really listened in it.' },
		{ value: 'incidental', title: 'Incidental', hint: 'No claim about how long: for when the station wasn’t listening all the while.' }
	];

	let dialog = $state<HTMLDialogElement | null>(null);
	let first = $state('');
	let last = $state('');
	let kept = $state<Kept>(fresh());
	let preview = $state<EbirdPreview | null>(null);
	let error = $state<string | null>(null);

	/** What was typed the last time, as far as it still makes sense. */
	function remembered(): Kept {
		const out = fresh();
		try {
			const v = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Kept> | null;
			if (v && typeof v === 'object') {
				for (const k of ['location', 'state', 'country', 'comments'] as const) if (typeof v[k] === 'string') out[k] = v[k];
				if (v.protocol === 'incidental') out.protocol = 'incidental';
				if (Number.isInteger(v.observers) && v.observers! >= 1 && v.observers! <= 99) out.observers = v.observers!;
			}
		} catch {
			/* nothing remembered on this device */
		}
		return out;
	}

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			first = from;
			last = to;
			kept = remembered();
			if (!kept.location) kept.location = station.info?.name ?? '';
			preview = null;
			error = null;
			dialog.showModal();
		} else if (!open && dialog.open) dialog.close();
	});

	const today = $derived(station.info?.local_date ?? '');
	const problems = $derived.by(() => {
		const out: Partial<Record<'dates' | 'state' | 'country' | 'observers', string>> = {};
		if (!first || !last || first > last) out.dates = 'Choose a first day and a last day, in that order.';
		if (!/^[A-Za-z0-9]{0,3}$/.test(kept.state.trim())) out.state = 'eBird’s code for it: two or three letters, like NY or ON.';
		if (!/^([A-Za-z]{2})?$/.test(kept.country.trim())) out.country = 'Two letters, like US, CA or GB.';
		if (!Number.isInteger(kept.observers) || kept.observers < 1 || kept.observers > 99) out.observers = 'A number from 1 to 99.';
		return out;
	});
	const valid = $derived(Object.keys(problems).length === 0);
	const options = $derived<EbirdOptions>({
		from: first,
		to: last,
		location: kept.location.trim(),
		state: kept.state.trim().toUpperCase(),
		country: kept.country.trim().toUpperCase(),
		protocol: kept.protocol,
		observers: kept.observers,
		comments: kept.comments.trim()
	});

	// A look at what the file will hold, a moment after the typing stops.
	$effect(() => {
		if (!open || !valid) return;
		const asked = options;
		const timer = setTimeout(() => {
			api.ebirdPreview(asked).then(
				(got) => {
					if (asked !== options) return;
					preview = got;
					error = null;
				},
				(e) => {
					if (asked === options) error = e instanceof Error ? e.message : String(e);
				}
			);
		}, 250);
		return () => clearTimeout(timer);
	});

	const SHOWN = ['Common name', 'Date', 'Start time', 'Minutes', 'Protocol', 'Location name'];
	const columns = $derived(SHOWN.map((name) => ({ name, at: preview?.columns.indexOf(name) ?? -1 })).filter((c) => c.at >= 0));
	const ready = $derived(valid && !!preview && preview.lines > 0);

	function remember() {
		try {
			localStorage.setItem(KEY, JSON.stringify({ ...kept, location: kept.location.trim(), state: options.state, country: options.country, comments: options.comments }));
		} catch {
			/* not remembered on this device; the file still downloads */
		}
		open = false;
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog bind:this={dialog} aria-labelledby="ebird-title" onclose={() => (open = false)} onclick={(e) => e.target === dialog && (open = false)}>
	<form class="box" onsubmit={(e) => e.preventDefault()}>
		<header>
			<h2 id="ebird-title">Checklists for eBird</h2>
			<p class="lead">
				One checklist for each hour with a bird you confirmed in Review. eBird asks that a person identified every bird, so the station’s own
				guesses stay out. The file goes in at eBird → Submit → Import data, as “eBird Record Format (Extended)”.
			</p>
		</header>

		<div class="body">
			<div class="grid">
				<label class="field">
					<span class="label">From</span>
					<input type="date" bind:value={first} max={last || today || undefined} />
				</label>
				<label class="field">
					<span class="label">To</span>
					<input type="date" bind:value={last} min={first || undefined} max={today || undefined} />
				</label>
				{#if problems.dates}<span class="form-error wide">{problems.dates}</span>{/if}

				<label class="field wide">
					<span class="label">Location name</span>
					<input bind:value={kept.location} maxlength="120" autocomplete="off" />
					<span class="hint">Give it the name of one of your eBird locations, and the checklists join it.</span>
				</label>
				<label class="field">
					<span class="label">State or province <span class="optional">if eBird asks</span></span>
					<input bind:value={kept.state} maxlength="3" placeholder="NY" autocomplete="off" autocapitalize="characters" spellcheck="false" />
					{#if problems.state}<span class="form-error">{problems.state}</span>{/if}
				</label>
				<label class="field">
					<span class="label">Country <span class="optional">if eBird asks</span></span>
					<input bind:value={kept.country} maxlength="2" placeholder="US" autocomplete="off" autocapitalize="characters" spellcheck="false" />
					{#if problems.country}<span class="form-error">{problems.country}</span>{/if}
				</label>

				<fieldset class="wide kinds">
					<legend class="label">Kind of checklist</legend>
					{#each KINDS as k (k.value)}
						<label class:on={kept.protocol === k.value}>
							<input type="radio" name="ebird-protocol" value={k.value} bind:group={kept.protocol} />
							<span><strong>{k.title}</strong><span class="hint">{k.hint}</span></span>
						</label>
					{/each}
				</fieldset>

				<label class="field">
					<span class="label">People listening</span>
					<input type="number" min="1" max="99" step="1" bind:value={kept.observers} />
					{#if problems.observers}<span class="form-error">{problems.observers}</span>{/if}
				</label>
				<label class="field wide">
					<span class="label">Comments <span class="optional">if you like</span></span>
					<input bind:value={kept.comments} maxlength="400" autocomplete="off" placeholder="Feeder microphone under the maple" />
					<span class="hint">Added to every checklist, before a line saying the birds were identified by BirdNET and confirmed by listening.</span>
				</label>
			</div>

			<section class="preview" aria-label="What the file will hold" aria-live="polite">
				{#if error}
					<p class="said">Couldn’t look at the file just now: {error}</p>
				{:else if !valid}
					<p class="said">Put right what is marked above, and the file’s first lines appear here.</p>
				{:else if !preview}
					<div class="skeleton" style="height: 84px; border-radius: 12px" aria-hidden="true"></div>
				{:else if preview.lines === 0}
					<p class="said">
						No birds were confirmed in these dates, so there is nothing to send. <a href="/review">Confirm some in Review</a>, or choose other
						dates.
					</p>
				{:else}
					<p class="said">
						<strong>{plural(preview.lines, 'line')}</strong> in {plural(preview.checklists, 'checklist')}: {plural(preview.birds, 'bird')},
						{#if preview.first_date === preview.last_date}on {longDate(preview.first_date ?? '')}{:else}from {longDate(preview.first_date ?? '')} to {longDate(
								preview.last_date ?? ''
							)}{/if}.
					</p>
					<!-- On a narrow screen the table scrolls sideways: the keyboard must be able to reach it to do so. -->
					<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
					<div class="table-scroll" role="region" aria-label="The first lines of the file" tabindex="0">
						<table>
							<thead>
								<tr>{#each columns as c (c.name)}<th scope="col">{c.name}</th>{/each}</tr>
							</thead>
							<tbody>
								{#each preview.rows as row, i (i)}
									<tr>{#each columns as c (c.name)}<td>{row[c.at] || '—'}</td>{/each}</tr>
								{/each}
							</tbody>
						</table>
					</div>
					{#if preview.lines > preview.rows.length}<p class="more">…and {number(preview.lines - preview.rows.length)} more.</p>{/if}
				{/if}
			</section>
		</div>

		<footer>
			<button class="btn btn-line" type="button" onclick={() => (open = false)}>Cancel</button>
			{#if ready}
				<a class="btn btn-ink" href={api.ebirdCsvUrl(options)} download="wrennie-ebird.csv" onclick={remember}><Icon name="download" size={16} />Download the file</a>
			{:else}
				<button class="btn btn-ink" type="button" disabled><Icon name="download" size={16} />Download the file</button>
			{/if}
		</footer>
	</form>
</dialog>

<style>
	dialog {
		width: min(680px, calc(100vw - 24px));
		max-height: calc(100dvh - 24px);
		margin: auto;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: var(--radius-lg);
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow-lg);
		overflow: hidden;
	}
	dialog::backdrop {
		background: color-mix(in oklab, var(--deep) 46%, transparent);
	}
	/* The heading and the two buttons stay put; what is filled in scrolls between them, so the
	   way out and the download are in reach however short the window. */
	.box {
		display: flex;
		flex-direction: column;
		max-height: calc(100dvh - 26px);
	}
	header {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 22px 24px 14px;
	}
	h2 {
		font-size: 22px;
		line-height: 1.2;
		letter-spacing: -0.02em;
	}
	.lead {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.body {
		display: flex;
		flex-direction: column;
		gap: 18px;
		min-height: 0;
		padding: 4px 24px 18px;
		overflow-y: auto;
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 14px 16px;
	}
	.wide {
		grid-column: 1 / -1;
	}
	.optional {
		font-weight: 400;
		color: var(--ink-3);
	}
	.hint {
		font-size: 12.5px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.kinds {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 8px;
		margin: 0;
		padding: 0;
		border: 0;
		min-width: 0;
	}
	.kinds legend {
		padding: 0;
		margin-bottom: 8px;
		font-size: 13.5px;
		font-weight: 600;
	}
	.kinds label {
		display: flex;
		align-items: flex-start;
		gap: 12px;
		padding: 11px 14px;
		border: 1px solid var(--line-2);
		border-radius: 14px;
		cursor: pointer;
	}
	.kinds label.on {
		border-color: var(--moss);
		background: var(--moss-soft);
	}
	.kinds input {
		margin-top: 3px;
		accent-color: var(--moss);
	}
	.kinds label > span {
		display: flex;
		flex-direction: column;
		gap: 2px;
		font-size: 14px;
	}
	.preview {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 14px 16px;
		border-radius: 14px;
		background: var(--sunken);
	}
	.said {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.said strong {
		color: var(--ink);
	}
	.said a {
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.table-scroll {
		overflow-x: auto;
		overflow-y: hidden;
	}
	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 13px;
	}
	th,
	td {
		padding: 6px 14px 6px 0;
		text-align: left;
		white-space: nowrap;
		border-top: 1px solid var(--line);
	}
	th {
		border-top: 0;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.more {
		font-size: 12.5px;
		color: var(--ink-3);
	}
	footer {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 10px;
		padding: 14px 24px 18px;
		border-top: 1px solid var(--line);
	}
	@media (max-width: 560px) {
		header {
			padding: 18px 18px 12px;
		}
		.body {
			padding: 4px 18px 16px;
		}
		footer {
			padding: 12px 18px 16px;
		}
		.grid,
		.kinds {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
