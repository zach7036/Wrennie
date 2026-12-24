<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import Icon from './Icon.svelte';
	import { api, type ModelFiles } from '$lib/api';
	import { bytes, modelName } from '$lib/format';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let { onchange }: { onchange?: (files: ModelFiles) => void } = $props();

	let m = $state<ModelFiles | null>(null);
	let error = $state<string | null>(null);
	let timer: ReturnType<typeof setTimeout> | null = null;

	let misses = 0; // checks in a row that didn't reach the station

	async function load() {
		timer = null;
		try {
			m = await api.models();
			misses = 0;
			error = null;
			onchange?.(m);
		} catch (e) {
			misses++;
			if (!m || misses >= 3) error = m ? 'Lost touch with the station. Still trying…' : e instanceof Error ? e.message : String(e);
		}
		if (m?.install.running || (misses > 0 && misses < 20)) timer = setTimeout(load, misses ? 2000 : 1000);
	}
	onMount(load);
	onDestroy(() => timer && clearTimeout(timer));

	async function start() {
		error = null;
		try {
			m = await api.installModels();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
		if (!timer) timer = setTimeout(load, 700);
	}

	const job = $derived(m?.install);
	const share = $derived(job?.running && job.total_bytes ? Math.max(0, Math.min(1, (job.done_bytes ?? 0) / job.total_bytes)) : 0);
	const toFetch = $derived(m ? m.files.filter((f) => f.state === 'missing' || f.state === 'wrong') : []);
	// The model by its name, and whether the station is on the light build of it (said in so many
	// words wherever the model is named: nobody should take the light one for the full one).
	const light = $derived(m?.model === 'birdnet-3.0' && m.size === 'light');
	const name = $derived(modelName(m?.model, m?.size));
</script>

<div class="model-files" aria-live="polite">
	{#if !m}
		{#if error}<p class="form-error">{error}</p>{:else}<div class="skeleton" style="height: 88px; border-radius: 12px" aria-hidden="true"></div>{/if}
	{:else if m.model === 'fake'}
		<p class="state quiet"><Icon name="check" size={16} />This is the demo station: it listens with test tones, so it doesn’t need BirdNET.</p>
	{:else}
		{#if !m.runtime}
			<p class="state warn">
				<Icon name="help" size={16} />The software that runs BirdNET isn’t installed on this computer. On a Raspberry Pi, Wrennie’s installer adds it.
			</p>
		{/if}
		{#if job?.running}
			<div class="progress-block">
				<span class="label">Downloading BirdNET… {bytes(job.done_bytes ?? 0)} of {bytes(job.total_bytes ?? m.total_bytes)}</span>
				<div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(share * 100)}>
					<span style:width="{share * 100}%"></span>
				</div>
				<span class="hint">Each file is checked as it arrives. Listening starts by itself when it is all here.</span>
				{#if job.file}<span class="hint code">{job.file}</span>{/if}
			</div>
		{:else if m.ready}
			<p class="state ok"><Icon name="check" size={16} weight={2.4} />{name}{light ? ',' : ''} is downloaded and checked ({bytes(m.total_bytes)}).</p>
			<p class="hint">
				Nothing more to do here: it is kept with the station’s own files, and names your birds without the internet.
				{#if light}
					The light build is under half the size of the full one and quicker, and a little less sure of what it hears: it is what a small
					computer can carry. Size, in Settings → Advanced, has the choice.
				{/if}
			</p>
		{:else}
			{#if job?.error}<p class="form-error" role="alert">{job.error}</p>{/if}
			<!-- What is missing and what that means, what the button does, then where it comes from. -->
			{#if toFetch.length}
				<p class="state warn">
					<Icon name="alert" size={16} />{m.beside && m.model === 'birdnet-3.0' ? 'The newer BirdNET that Wrennie uses' : 'BirdNET'} hasn’t been
					downloaded yet, so Wrennie can’t name any birds.
				</p>
				<p class="consent">
					Wrennie’s installer downloads it when it can; here that is still to do. Press the button and Wrennie downloads it from its makers
					({bytes(m.download_bytes)}), checks that it arrived whole, and starts listening by itself. It is downloaded once: after that,
					naming birds needs no internet.
				</p>
			{:else}
				<p class="state warn"><Icon name="alert" size={16} />BirdNET is downloaded, but hasn’t been checked yet, so Wrennie isn’t using it.</p>
				<p class="consent">Press the button and Wrennie checks that every file is whole and the right one, then starts listening by itself.</p>
			{/if}
			{#if m.beside && m.model === 'birdnet-3.0'}
				<p class="consent">
					<strong>Your {old} has BirdNET too, in an older version, and keeps it.</strong> Wrennie listens with the newer one,
					BirdNET+ V3.0, which {old} doesn’t have: that is why there is something to download.
				</p>
			{/if}
			{#if light}
				<p class="consent">
					<strong>This computer gets the light build:</strong> under half the size of the full one and quicker, and a little less sure of
					what it hears. It is what a small computer can carry (Size, in Settings → Advanced, has the choice).
				</p>
			{/if}
			<div class="actions">
				<button class="btn btn-ink" type="button" onclick={start}>
					<Icon name="download" size={16} />{toFetch.length ? `Download BirdNET (${bytes(m.download_bytes)})` : 'Check BirdNET'}
				</button>
			</div>
			<p class="hint about">
				BirdNET+ V3.0 is made by {m.makers}, and is free to use ({m.license}). It comes from {m.origin}.
			</p>
		{/if}
		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{/if}
</div>

<style>
	.model-files {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.state {
		display: flex;
		align-items: flex-start;
		gap: 9px;
		padding: 12px 14px;
		border-radius: var(--radius-sm);
		font-size: 14px;
		line-height: 1.45;
	}
	.state :global(svg) {
		flex: none;
		margin-top: 2px;
	}
	.state.ok {
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-weight: 600;
	}
	.state.warn {
		background: var(--ember-soft);
		color: var(--ember);
	}
	.state.quiet {
		background: var(--sunken);
		color: var(--ink-2);
	}
	.consent {
		font-size: 14px;
		line-height: 1.55;
		color: var(--ink-2);
	}
	.consent strong {
		color: var(--ink);
	}
	.actions {
		display: flex;
		gap: 10px;
		flex-wrap: wrap;
	}
	.progress-block {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.label {
		font-size: 14px;
		font-weight: 600;
	}
	.bar {
		height: 8px;
		border-radius: 999px;
		background: var(--sunken);
		overflow: hidden;
	}
	.bar span {
		display: block;
		height: 100%;
		border-radius: inherit;
		background: var(--moss);
		transition: width 0.4s ease;
	}
	.hint {
		font-size: 12px;
		line-height: 1.5;
		color: var(--ink-3);
	}
	@media (prefers-reduced-motion: reduce) {
		.bar span {
			transition: none;
		}
	}
</style>
