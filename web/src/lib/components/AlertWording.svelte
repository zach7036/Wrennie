<script lang="ts">
	/**
	 * What an alert says, in someone's own words, for one place alerts go or for all of them at once:
	 * the title and message (with what a message can say, a click away), and how they read for several
	 * birds at once, or a message for each bird instead. The page's picture of the alert follows as you
	 * type (``live``); nothing changes until Save.
	 */
	import { untrack } from 'svelte';
	import { api, ApiError, type AlertChoices, type AlertPreview, type NotifyListing } from '$lib/api';

	let {
		config: before,
		listing,
		live = $bindable(null),
		save: keep,
		onclose
	}: {
		/** The wording as it stands. */
		config: AlertChoices;
		/** What a message can say. */
		listing: NotifyListing;
		/** How the wording reads as it stands, as the station answers, for whoever draws the alert. */
		live?: { preview: AlertPreview; several: boolean } | null;
		/** Keep the wording; what the station says is wrong with it is thrown. */
		save: (wording: AlertChoices) => Promise<void>;
		onclose: () => void;
	} = $props();

	const config = untrack(() => before);
	const uid = $props.id();
	let title = $state(config.title ?? '');
	let body = $state(config.body ?? '');
	let manyTitle = $state(config.many_title ?? '');
	let manyLine = $state(config.many_line ?? '');
	let several = $state(!!(config.many_title || config.many_line));
	let onePerBird = $state(config.one_per_bird ?? false);
	let saving = $state(false);
	let error = $state<string | null>(null);
	let shown = $state<AlertPreview | null>(null);

	// A placeholder goes in wherever the cursor last was (the message, unless another field was used).
	type Field = 'title' | 'body' | 'manyTitle' | 'manyLine';
	let last = $state<Field>('body');
	const inputs: Partial<Record<Field, HTMLInputElement | HTMLTextAreaElement>> = {};

	// The ones most messages use come first; the rest wait behind "more", so the list stays short.
	const COMMON = new Set(['bird', 'scientific', 'reason', 'headline', 'time', 'confidence', 'link', 'station']);
	let all = $state(false);
	/** The placeholder being pointed at or last chosen: what it says is written under the list. */
	let told = $state<string | null>(null);
	const first = $derived(listing.placeholders.filter((p) => COMMON.has(p.name) || (several && p.name === 'count')));
	const rest = $derived(listing.placeholders.filter((p) => !first.some((f) => f.name === p.name)));
	const offered = $derived(all ? [...first, ...rest] : first);
	const telling = $derived(listing.placeholders.find((p) => p.name === told) ?? null);

	function put(name: string) {
		told = name;
		const el = inputs[last];
		const text = `{${name}}`;
		const value = { title, body, manyTitle, manyLine }[last];
		const at = el ? (el.selectionStart ?? value.length) : value.length;
		const next = value.slice(0, at) + text + value.slice(el ? (el.selectionEnd ?? at) : at);
		if (last === 'title') title = next;
		else if (last === 'body') body = next;
		else if (last === 'manyTitle') manyTitle = next;
		else manyLine = next;
		queueMicrotask(() => {
			el?.focus();
			el?.setSelectionRange(at + text.length, at + text.length);
		});
	}

	// The station is asked how the wording reads, a moment after the last key.
	let asked = 0;
	$effect(() => {
		const wording = { title, body, many_title: manyTitle, many_line: manyLine };
		const mine = ++asked;
		const wait = setTimeout(async () => {
			try {
				const answer = await api.previewAlert(wording);
				if (mine === asked) shown = answer;
			} catch {
				/* the preview is a help, not a need: saving still says what's wrong */
			}
		}, 250);
		return () => clearTimeout(wait);
	});
	$effect(() => {
		live = shown ? { preview: shown, several: several && !onePerBird } : null;
	});

	const usesLink = $derived([title, body, manyTitle, manyLine].some((t) => /\{(link|listen_link)\}/.test(t)));

	async function save() {
		saving = true;
		error = null;
		try {
			await keep({
				title,
				body,
				many_title: several && !onePerBird ? manyTitle : '',
				many_line: several && !onePerBird ? manyLine : '',
				one_per_bird: onePerBird
			});
			onclose();
		} catch (e) {
			error = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			saving = false;
		}
	}
</script>

<div class="editor">
	<label class="field">
		<span class="label">Title</span>
		<input bind:this={inputs.title} bind:value={title} onfocus={() => (last = 'title')} maxlength="200" placeholder="Wrennie’s own wording" />
	</label>
	<label class="field">
		<span class="label">Message</span>
		<textarea bind:this={inputs.body} bind:value={body} onfocus={() => (last = 'body')} rows="2" maxlength="2000" placeholder="Wrennie’s own wording"></textarea>
	</label>
	<div class="places" role="group" aria-labelledby="{uid}-says">
		<span class="label" id="{uid}-says">Details you can add <span class="soft">(choose one to insert it)</span></span>
		<div class="chips">
			{#each offered as p (p.name)}
				<button type="button" class="place" class:on={told === p.name} onclick={() => put(p.name)} onmouseenter={() => (told = p.name)} onfocus={() => (told = p.name)}>
					{`{${p.name}}`}<span class="visually-hidden">: {p.text}</span>
				</button>
			{/each}
			{#if rest.length}
				<button type="button" class="place more" aria-expanded={all} onclick={() => (all = !all)}>{all ? 'Fewer' : `${rest.length} more`}</button>
			{/if}
		</div>
		{#if telling}<span class="hint" aria-hidden="true"><span class="name">{`{${telling.name}}`}</span> {telling.text}</span>{/if}
	</div>
	<label class="check">
		<input type="checkbox" bind:checked={onePerBird} />
		Send a separate message for each bird, even when several are heard at once
	</label>
	{#if !onePerBird}
		<label class="check">
			<input type="checkbox" bind:checked={several} />
			Use different wording when several birds are heard at once
		</label>
	{/if}
	{#if several && !onePerBird}
		<div class="field-row">
			<label class="field">
				<span class="label">Title for several</span>
				<input bind:this={inputs.manyTitle} bind:value={manyTitle} onfocus={() => (last = 'manyTitle')} maxlength="200" placeholder="Wrennie’s own wording" />
			</label>
			<label class="field">
				<span class="label">A line for each bird</span>
				<input bind:this={inputs.manyLine} bind:value={manyLine} onfocus={() => (last = 'manyLine')} maxlength="500" placeholder="Wrennie’s own wording" />
			</label>
		</div>
	{/if}

	<div class="reads" aria-live="polite">
		{#if shown?.unknown.length}
			<p class="warn">
				{shown.unknown.map((n) => `{${n}}`).join(', ')}
				{shown.unknown.length === 1 ? 'isn’t a detail' : 'aren’t details'} you can add. Choose from the list, or remove the braces.
			</p>
		{/if}
		{#if usesLink && shown && !shown.link}
			<p class="warn">Links stay empty until you set the station’s web address in <a href="/station/settings/station#address-title">Settings → Station</a>.</p>
		{/if}
		<span class="hint">Times and numbers use the station’s clock and units.</span>
	</div>

	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	<div class="row-actions">
		<button class="btn btn-line" type="button" onclick={onclose} disabled={saving}>Cancel</button>
		<button class="btn btn-ink" type="button" onclick={save} disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
	</div>
</div>

<style>
	.editor,
	.places,
	.reads {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.editor {
		gap: 12px;
	}
	.places,
	.reads {
		gap: 8px;
	}
	.label {
		font-size: 13.5px;
		font-weight: 600;
	}
	.soft {
		font-weight: 400;
		color: var(--ink-3);
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}
	.place {
		min-height: 30px;
		padding: 4px 10px;
		border: 1px solid var(--line-2);
		border-radius: 9px;
		background: var(--surface);
		color: var(--ink-2);
		font-family: var(--code);
		font-size: 12.5px;
	}
	.place:hover,
	.place.on {
		border-color: var(--moss);
		color: var(--ink);
	}
	.place.more {
		border-style: dashed;
		font-family: var(--sans);
		font-size: 13px;
		font-weight: 600;
	}
	.name {
		font-family: var(--code);
		font-size: 12.5px;
		color: var(--ink-2);
	}
	.check {
		display: flex;
		align-items: flex-start;
		gap: 10px;
		font-size: 14px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.check input {
		flex: none;
		width: 18px;
		height: 18px;
		margin: 1px 0 0;
		accent-color: var(--moss);
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.warn {
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 13.5px;
		line-height: 1.45;
	}
	.warn a {
		color: inherit;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.row-actions {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 10px;
	}
	textarea {
		resize: vertical;
	}
	@media (max-width: 600px) {
		.place {
			min-height: 44px;
			padding: 4px 12px;
		}
	}
</style>
