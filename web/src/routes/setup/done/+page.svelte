<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import WizardShell from '$components/WizardShell.svelte';
	import { api, type HistoryImport, type ModelFiles } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { number } from '$lib/format';
	import { settingsEditor } from '$lib/settings.svelte';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let files = $state<ModelFiles | null>(null);
	let history = $state<HistoryImport | null>(null);
	let busy = $state(false);
	let error = $state<string | null>(null);

	onMount(async () => {
		await settingsEditor.load(true).catch(() => {});
		[files, history] = await Promise.all([api.models().catch(() => null), api.historyImport().catch(() => null)]);
	});

	const s = $derived(settingsEditor.current);
	const lines = $derived.by(() => {
		if (!s) return [];
		const sources = s.sources.filter((x) => x.enabled);
		const birdnet = !files
			? null
			: files.model === 'fake'
				? { ok: true, text: 'Listening with the demo’s test tones' }
				: files.ready
					? { ok: true, text: 'BirdNET is here and checked' }
					: files.install.running
						? { ok: true, text: 'BirdNET is downloading. Listening starts when it’s done' }
						: { ok: false, text: 'BirdNET hasn’t been downloaded yet, so birds can’t be identified. Download it in Settings → Advanced' };
		return [
			{ ok: true, href: '/setup/station', text: `Called ${s.station_name}` },
			{
				ok: s.location.latitude !== null,
				href: '/setup/station',
				text: s.location.latitude !== null ? `Listening near ${s.location.latitude.toFixed(2)}, ${s.location.longitude?.toFixed(2)} (${s.location.timezone.replaceAll('_', ' ')})` : 'No location yet. Wrennie needs it for sunrise times and nearby birds'
			},
			{
				ok: true,
				href: '/setup/listening',
				text: sources.length ? `Listening to ${sources.map((x) => x.name).join(', ')}` : 'Listening to the connected microphone'
			},
			...(birdnet ? [{ ...birdnet, href: '/setup/birdnet' }] : []),
			...(history?.phase === 'done' && history.report?.detections !== undefined
				? [{ ok: true, href: '/setup/history', text: `${number(history.report.detections)} ${old} detections brought in` }]
				: history?.running && history.what !== 'recordings'
					? [{ ok: true, href: '/setup/history', text: `${old} history still coming in` }]
					: [])
		];
	});

	async function finish() {
		busy = true;
		error = null;
		try {
			await api.finishSetup();
			await auth.load();
			await goto('/', { replaceState: true });
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>Ready · Setting up · Wrennie</title></svelte:head>

<WizardShell step={5} title="Ready to listen" lead="Here’s how the station is set up. You can change any of it later in Station → Settings.">
	<ul class="summary">
		{#each lines as l (l.text)}
			<li class:ok={l.ok}>
				<Icon name={l.ok ? 'check' : 'help'} size={16} weight={l.ok ? 2.4 : 1.75} />
				<span>{l.text}</span>
				<a href={l.href}>Change</a>
			</li>
		{/each}
	</ul>
	<p class="note">
		You can add your family or share the station with friends in Settings → People &amp; sharing{auth.me?.user
			? `. You’re signed in as ${auth.me.user.name}`
			: ''}.
	</p>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#snippet actions()}
		<a class="btn btn-quiet" href="/setup/history">Back</a>
		<button class="btn btn-ink" type="button" onclick={finish} disabled={busy}>{busy ? 'Opening…' : 'Open Wrennie'}</button>
	{/snippet}
</WizardShell>

<style>
	.summary {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}
	.summary li {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: center;
		gap: 10px;
		padding: 12px 0;
		border-top: 1px solid var(--line);
		font-size: 14.5px;
		color: var(--ember);
	}
	/* The list opens the card: nothing is above its first line to rule off. */
	.summary li:first-child {
		padding-top: 0;
		border-top: 0;
	}
	.summary li.ok {
		color: var(--ink);
	}
	.summary li.ok :global(svg) {
		color: var(--moss);
	}
	.summary a {
		font-size: 13px;
		font-weight: 600;
	}
	.note {
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
</style>
