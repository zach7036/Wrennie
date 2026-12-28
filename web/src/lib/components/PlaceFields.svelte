<script lang="ts">
	/**
	 * Where the station is. The page that holds it asks ``ready()`` before it saves: a number that
	 * can't be read, or that is on the other side of the world from the time zone, is said here first.
	 */
	import Icon from './Icon.svelte';
	import { degrees, pair, problems, signDoubt, type Which } from '$lib/place';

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

	const typed = $derived([latitude, longitude, timezone].join('|'));
	const first = [latitude, longitude, timezone].join('|');
	/** What the person has said is right, as it is (and what was saved before is). */
	let settled = $state(first);
	/** Boxes someone has left, or tried to save. */
	let left = $state<Record<Which, boolean>>({ latitude: false, longitude: false });
	const wrong = $derived(problems(latitude, longitude));
	const doubt = $derived(typed === settled || typed === first ? null : signDoubt(latitude, longitude, timezone));
	const said = (n: number) => String(n).replace('-', '−');
	let box = $state<HTMLElement | null>(null);

	/** Whether the location can be saved as it stands. If not, what is wrong with it is shown. */
	export function ready(): boolean {
		left = { latitude: true, longitude: true };
		if (!wrong.latitude && !wrong.longitude && !doubt) return true;
		box?.scrollIntoView({ block: 'center' });
		const at = wrong.latitude ? 'latitude' : wrong.longitude ? 'longitude' : doubt!.which;
		box?.querySelector<HTMLInputElement>(`input[name=${at}]`)?.focus({ preventScroll: true });
		return false;
	}

	function put(which: Which, text: string) {
		const both = pair(text);
		if (both) ({ latitude, longitude } = both);
		else if (which === 'latitude') latitude = text;
		else longitude = text;
	}

	const ON_A_MAP = 'You can also find your home in Google Maps, right-click it (or press and hold on a phone), and copy the two numbers here.';
	let locating = $state(false);
	let locateError = $state<string | null>(null);

	const zones: string[] = typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : [];
	const deviceZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

	function useThisDevice() {
		locateError = null;
		if (!window.isSecureContext || !('geolocation' in navigator)) {
			locateError = window.isSecureContext ? `This browser can’t share its location. ${ON_A_MAP}` : `Browsers only share a location on secure (https) pages. ${ON_A_MAP}`;
			return;
		}
		locating = true;
		navigator.geolocation.getCurrentPosition(
			(pos) => {
				latitude = pos.coords.latitude.toFixed(4);
				longitude = pos.coords.longitude.toFixed(4);
				if (zones.includes(deviceZone)) timezone = deviceZone;
				settled = [latitude, longitude, timezone].join('|');
				locating = false;
			},
			(err) => {
				locating = false;
				locateError =
					err.code === err.PERMISSION_DENIED
						? `Your browser blocked the location. Allow it for this page and try again. ${ON_A_MAP}`
						: `This device couldn’t find its location. ${ON_A_MAP}`;
			},
			{ timeout: 10_000 }
		);
	}
</script>

{#snippet number(which: Which, label: string, value: string, example: string)}
	{@const message = (left[which] && wrong[which]) || error(`location.${which}`)}
	<label class="field">
		<span class="label">{label}</span>
		<!-- (No number pad: an iPhone's has no minus sign, and no letters for "87.63° W".) -->
		<input
			name={which}
			{value}
			placeholder={example}
			autocomplete="off"
			autocapitalize="off"
			spellcheck="false"
			aria-invalid={message ? 'true' : undefined}
			oninput={(e) => put(which, (e.target as HTMLInputElement).value)}
			onchange={(e) => (left[which] = (e.target as HTMLInputElement).value.trim() !== '')}
		/>
		{#if message}<span class="form-error" role="alert">{message}</span>{/if}
	</label>
{/snippet}

<div class="field-row" bind:this={box}>
	{@render number('latitude', 'Latitude', latitude, '38.6270')}
	{@render number('longitude', 'Longitude', longitude, '-90.1994')}
</div>
{#if doubt && (left.latitude || left.longitude)}
	{@const now = degrees(doubt.which === 'latitude' ? latitude : longitude, doubt.which)}
	<div class="doubt" role="alert">
		<p>
			A {doubt.which} of {said(now ?? 0)} is on the other side of the world from your time zone.
			{doubt.meant < 0 ? `Is the minus sign missing?` : `Is the minus sign there by mistake?`}
		</p>
		<div class="answers">
			<button class="btn btn-line" type="button" onclick={() => (doubt!.which === 'latitude' ? (latitude = String(doubt!.meant)) : (longitude = String(doubt!.meant)))}>
				Use {said(doubt.meant)}
			</button>
			<button class="btn btn-line" type="button" onclick={() => (settled = typed)}>Keep {said(now ?? 0)}</button>
		</div>
	</div>
{/if}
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
	.doubt {
		border: 1px solid var(--line);
		border-radius: 12px;
		padding: 12px 14px;
	}
	.doubt p {
		margin: 0 0 10px;
		font-size: 14px;
		line-height: 1.45;
	}
	.answers {
		display: flex;
		gap: 10px;
		flex-wrap: wrap;
	}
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
