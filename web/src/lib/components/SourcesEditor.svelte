<script lang="ts">
	/**
	 * The microphones and streams a station listens to, each in a box of its own with a way to try
	 * it. Nothing here is saved by itself: the page that holds it saves the rows (Settings →
	 * Listening, and the first-run setup).
	 */
	import Icon from './Icon.svelte';
	import { api } from '$lib/api';
	import { newRow, plainSource, type SourceRow } from '$lib/sources';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let {
		rows = $bindable(),
		error = () => undefined
	}: {
		rows: SourceRow[];
		/** A plain message for a row's field (``name``, ``device``, ``url``), from the last save. */
		error?: (index: number, field: string) => string | undefined;
	} = $props();

	async function test(row: SourceRow) {
		row.probe = 'testing';
		try {
			row.probe = await api.testSource(plainSource(row));
		} catch (e) {
			row.probe = { ok: false, seconds: 0, level_db: null, peak_db: null, message: e instanceof Error ? e.message : String(e) };
		}
	}
</script>

{#each rows as row, i (row.key)}
	<article class="source">
		<div class="source-head">
			<span class="kind"><span class="icon-tile"><Icon name={row.kind === 'alsa' ? 'mic' : 'globe'} size={20} /></span>{row.kind === 'alsa' ? 'Microphone' : 'Stream'}</span>
			<label class="switch-inline">
				<input class="switch" type="checkbox" bind:checked={row.enabled} aria-label="Listen to {row.name}" />
				<span>{row.enabled ? 'On' : 'Off'}</span>
			</label>
		</div>
		<div class="field-row">
			<label class="field">
				<span class="label">Name</span>
				<input bind:value={row.name} maxlength="40" />
			</label>
			{#if row.kind === 'alsa'}
				<label class="field">
					<span class="label">Device</span>
					<input bind:value={row.device} spellcheck="false" placeholder="default" />
					<span class="hint">Keep “default” to use the connected microphone, or enter a name like plughw:CARD=Device. The command arecord -L lists them.</span>
				</label>
			{:else}
				<label class="field">
					<span class="label">Address</span>
					<input bind:value={row.url} spellcheck="false" placeholder="http://birdnetpi.local/stream" />
				</label>
			{/if}
		</div>
		{#if row.kind === 'stream'}
			<div class="field-row">
				<label class="field">
					<span class="label">User name <span class="optional">if it asks for one</span></span>
					<input bind:value={row.username} autocomplete="off" spellcheck="false" />
				</label>
				<label class="field">
					<span class="label">Password</span>
					<input
						type="password"
						autocomplete="new-password"
						value={row.password ?? ''}
						oninput={(e) => (row.password = (e.target as HTMLInputElement).value)}
						placeholder={row.password_set ? 'Saved (type to change)' : ''}
					/>
					{#if row.password_set && row.password === null}
						<button class="link small" type="button" onclick={() => (row.password = '')}>Forget the saved password</button>
					{/if}
				</label>
			</div>
			<div class="field-row">
				<label class="field delay">
					<span class="label">Runs behind by <span class="optional">seconds</span></span>
					<input type="number" min="0" max="60" step="0.5" bind:value={row.delay_s} inputmode="decimal" />
					<span class="hint">Streams arrive a little late ({old}’s is often a few seconds behind). If you know the delay, enter it here so detections show when the bird actually sang.</span>
				</label>
				<label class="field">
					<span class="label">Listen to</span>
					<select bind:value={row.channel}>
						<option value="mix">Both sides, mixed</option>
						<option value="left">The left side only</option>
						<option value="right">The right side only</option>
					</select>
					<span class="hint">For a stereo microphone, or two microphones on one sound card. Choose the side that hears birds best.</span>
				</label>
			</div>
		{:else}
			<div class="field-row">
				<label class="field">
					<span class="label">Listen to</span>
					<select bind:value={row.channel}>
						<option value="mix">Both sides, mixed</option>
						<option value="left">The left side only</option>
						<option value="right">The right side only</option>
					</select>
					<span class="hint">For a stereo microphone, or two microphones on one sound card. Choose the side that hears birds best.</span>
				</label>
			</div>
		{/if}
		{#if error(i, 'url') || error(i, 'device') || error(i, 'name')}
			<p class="form-error">{error(i, 'url') ?? error(i, 'device') ?? error(i, 'name')}</p>
		{/if}
		<div class="source-actions">
			<button class="btn btn-line sm" type="button" onclick={() => test(row)} disabled={row.probe === 'testing'}>
				<Icon name="headphones" size={15} />{row.probe === 'testing' ? 'Listening…' : 'Test it'}
			</button>
			<button class="btn btn-quiet sm" type="button" onclick={() => (rows = rows.filter((r) => r.key !== row.key))}>
				<Icon name="trash" size={15} />Remove
			</button>
		</div>
		{#if row.probe && row.probe !== 'testing'}
			<div class="probe" class:ok={row.probe.ok} role="status">
				<Icon name={row.probe.ok ? 'check' : 'help'} size={15} />
				<span class="probe-text">
					{row.probe.message}
					{#if row.probe.detail}<span class="probe-detail">It said: {row.probe.detail}</span>{/if}
				</span>
			</div>
		{/if}
	</article>
{/each}

<div class="add">
	<button class="btn btn-line" type="button" onclick={() => (rows = [...rows, newRow('alsa', rows)])}><Icon name="plus" size={16} />Add a microphone</button>
	<button class="btn btn-line" type="button" onclick={() => (rows = [...rows, newRow('stream', rows)])}><Icon name="plus" size={16} />Add a stream</button>
</div>

<style>
	.source {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 16px;
		border: 1px solid var(--line);
		border-radius: 16px;
		background: var(--paper);
		min-width: 0;
	}
	.source-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	.kind {
		display: inline-flex;
		align-items: center;
		gap: 12px;
		font-size: 15px;
		font-weight: 650;
		letter-spacing: -0.005em;
		color: var(--ink);
	}
	.switch-inline {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		font-size: 13px;
		color: var(--ink-2);
	}
	.source-actions,
	.add {
		display: flex;
		gap: 10px;
		flex-wrap: wrap;
	}
	.probe {
		display: flex;
		align-items: flex-start;
		gap: 8px;
		padding: 10px 12px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 13.5px;
		line-height: 1.45;
	}
	.probe.ok {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.probe-text {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}
	.probe-detail {
		font-family: var(--mono);
		font-size: 11.5px;
		opacity: 0.8;
		overflow-wrap: anywhere;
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
	.link {
		align-self: flex-start;
		border: 0;
		background: none;
		padding: 0;
		color: var(--moss-ink);
		font-weight: 600;
	}
	.link.small {
		font-size: 12.5px;
	}
	.delay input {
		max-width: 140px;
	}
</style>
