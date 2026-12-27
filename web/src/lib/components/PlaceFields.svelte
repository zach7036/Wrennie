<script lang="ts">
	import Icon from './Icon.svelte';

	let {
		latitude = $bindable(),
		longitude = $bindable(),
		timezone = $bindable(),
		error = () => undefined
	}: {
		latitude: string;
		longitude: string;
		timezone: string;
		/** A plain message for a field (``location.latitude`` and so on), from the last save. */
		error?: (field: string) => string | undefined;
	} = $props();

	let locating = $state(false);
	let locateError = $state<string | null>(null);

	const zones: string[] = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : [];
	const deviceZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

	function useThisDevice() {
		locateError = null;
		if (!('geolocation' in navigator)) {
			locateError = 'This browser can’t share its location.';
			return;
		}
		locating = true;
		navigator.geolocation.getCurrentPosition(
			(pos) => {
				latitude = pos.coords.latitude.toFixed(4);
				longitude = pos.coords.longitude.toFixed(4);
				if (zones.includes(deviceZone)) timezone = deviceZone;
				locating = false;
			},
			(err) => {
				locating = false;
				locateError =
					err.code === err.PERMISSION_DENIED
						? 'Your browser blocked the location. Allow it for this page, or type the numbers in.'
						: 'Browsers only share your location over a secure (https) address. Type the numbers in instead. Any map app can show them.';
			},
			{ timeout: 10_000 }
		);
	}
</script>

<div class="field-row">
	<label class="field">
		<span class="label">Latitude</span>
		<input bind:value={latitude} inputmode="decimal" placeholder="38.6270" />
		{#if error('location.latitude')}<span class="form-error">{error('location.latitude')}</span>{/if}
	</label>
	<label class="field">
		<span class="label">Longitude</span>
		<input bind:value={longitude} inputmode="decimal" placeholder="-90.1994" />
		{#if error('location.longitude')}<span class="form-error">{error('location.longitude')}</span>{/if}
	</label>
</div>
<div class="locate">
	<button class="btn btn-line" type="button" onclick={useThisDevice} disabled={locating}>
		<Icon name="globe" size={16} />{locating ? 'Finding you…' : 'Use this device’s location'}
	</button>
	{#if locateError}<span class="hint">{locateError}</span>{/if}
</div>
<label class="field">
	<span class="label">Time zone</span>
	<select bind:value={timezone}>
		{#if !zones.includes(timezone)}<option value={timezone}>{timezone}</option>{/if}
		{#each zones as z (z)}<option value={z}>{z.replaceAll('_', ' ')}</option>{/each}
	</select>
	{#if timezone !== deviceZone && zones.includes(deviceZone)}
		<span class="hint">
			This device is on {deviceZone.replaceAll('_', ' ')}.
			<button class="link" type="button" onclick={() => (timezone = deviceZone)}>Use that</button>
		</span>
	{/if}
	{#if error('location.timezone')}<span class="form-error">{error('location.timezone')}</span>{/if}
</label>

<style>
	.locate {
		display: flex;
		align-items: center;
		gap: 12px;
		flex-wrap: wrap;
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.link {
		border: 0;
		background: none;
		padding: 0 0 0 4px;
		color: var(--moss-ink);
		font-weight: 600;
	}
</style>
