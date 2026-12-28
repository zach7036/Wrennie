<script lang="ts">
	import { onMount } from 'svelte';
	import FrontPageSettings, { frontDirty, frontDraft, frontToSave, type FrontDraft } from '$components/FrontPageSettings.svelte';
	import PlaceFields from '$components/PlaceFields.svelte';
	import SaveBar from '$components/SaveBar.svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { api } from '$lib/api';
	import { degrees } from '$lib/place';
	import { settingsEditor } from '$lib/settings.svelte';
	import { station } from '$lib/station.svelte';

	let name = $state('');
	let latitude = $state('');
	let longitude = $state('');
	let timezone = $state('UTC');
	let weatherOn = $state(false);
	let webAddress = $state('');
	// The station's own sensors, through Home Assistant. The token is only ever sent: a new one
	// replaces the one stored, an empty box keeps it, and "Forget" clears it.
	let haUrl = $state('');
	let haTemperature = $state('');
	let haWeather = $state('');
	let haToken = $state('');
	let forgetToken = $state(false);
	let probing = $state(false);
	let probe = $state<{ ok: boolean; message: string } | null>(null);
	/** The sensors' fields stay folded away until a station has, or wants, sensors of its own. */
	let sensorsOpen = $state(false);
	let here = $state('');
	// What the station adds to its own front page: a note, and a picture.
	let front = $state<FrontDraft>({ note: '', picture: 'none', cameraUrl: '', cameraUser: '', cameraPassword: '', forgetPassword: false, caption: '' });

	function reset() {
		const s = settingsEditor.current;
		if (!s) return;
		name = s.station_name;
		latitude = s.location.latitude === null ? '' : String(s.location.latitude);
		longitude = s.location.longitude === null ? '' : String(s.location.longitude);
		timezone = s.location.timezone;
		weatherOn = s.weather;
		webAddress = s.web_address ?? '';
		haUrl = s.home_assistant.url;
		haTemperature = s.home_assistant.temperature;
		haWeather = s.home_assistant.weather;
		haToken = '';
		forgetToken = false;
		probe = null;
		sensorsOpen = s.home_assistant.url !== '';
		front = frontDraft(s);
	}

	const open = () => settingsEditor.open(reset);
	onMount(() => {
		// The address this page was opened at is worth offering, unless it only works on this device.
		here = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname) ? '' : location.origin;
		void open();
	});

	let place = $state<{ ready(): boolean } | null>(null);
	const tokenSet = $derived(!!settingsEditor.current?.home_assistant.token_set);
	const dirty = $derived.by(() => {
		const s = settingsEditor.current;
		if (!s) return false;
		return (
			name !== s.station_name ||
			degrees(latitude, 'latitude') !== s.location.latitude ||
			degrees(longitude, 'longitude') !== s.location.longitude ||
			timezone !== s.location.timezone ||
			weatherOn !== s.weather ||
			webAddress.trim() !== (s.web_address ?? '') ||
			haUrl.trim() !== s.home_assistant.url ||
			haTemperature.trim() !== s.home_assistant.temperature ||
			haWeather.trim() !== s.home_assistant.weather ||
			haToken !== '' ||
			forgetToken ||
			frontDirty(front, s)
		);
	});

	async function save() {
		if (!place?.ready()) return;
		const ok = await settingsEditor.save((d) => {
			d.station_name = name.trim();
			d.location = { latitude: degrees(latitude, 'latitude') ?? null, longitude: degrees(longitude, 'longitude') ?? null, timezone };
			d.weather = weatherOn;
			d.web_address = webAddress.trim() || null;
			d.home_assistant = {
				url: haUrl.trim(),
				temperature: haTemperature.trim(),
				weather: haWeather.trim(),
				token: forgetToken ? '' : haToken === '' ? null : haToken
			};
			d.front_page = frontToSave(front);
		});
		if (ok) {
			reset();
			void station.load(); // the note and picture on Today come with the station's details
		}
	}

	async function readSensors() {
		probing = true;
		probe = null;
		try {
			probe = await api.testSensors({ url: haUrl.trim(), temperature: haTemperature.trim(), weather: haWeather.trim(), token: haToken === '' ? null : haToken });
		} catch (e) {
			probe = { ok: false, message: e instanceof Error ? e.message : String(e) };
		} finally {
			probing = false;
		}
	}

	const error = (field: string) => settingsEditor.fieldErrors[field];
	// The weather is asked for the station's place: without one there is nothing to ask about, and
	// the record (on as a station comes) starts once there is one.
	const noPlace = $derived(latitude.trim() === '' || longitude.trim() === '');
</script>

<svelte:head><title>Station · Settings · Wrennie</title></svelte:head>

{#if !settingsEditor.current}
	<SettingsWaiting again={open} />
{:else}
	<SettingGroup title="Name" titleId="name-title">
		<SettingRow label title="Station name" hint="The station’s name, shown in the app and on anything you share." error={error('station_name')}>
			<input class="name" bind:value={name} maxlength="60" required />
		</SettingRow>
	</SettingGroup>

	<SettingGroup
		title="Where it listens"
		titleId="where-title"
		lead="Used for sunrise times, the local date and which birds live nearby. Your exact location stays on the station. The weather service and pages you share only get it to within about a kilometer."
	>
		<div class="block stack"><PlaceFields bind:this={place} bind:latitude bind:longitude bind:timezone {error} /></div>
	</SettingGroup>

	<SettingGroup
		title="Its web address"
		titleId="address-title"
		lead="The address people use to open this station. It’s used for share links and lets alerts link straight to a bird’s recording. Without it, alerts won’t have links."
	>
		<SettingRow
			label
			control="wide"
			title="Web address"
			hint="Use an address that works wherever you read alerts. At home, that’s the station’s address on your home network. Away from home, it’s the address from a VPN such as Tailscale."
			error={error('web_address')}
			below={here && webAddress.trim() !== here ? useHere : undefined}
		>
			<input bind:value={webAddress} type="url" inputmode="url" spellcheck="false" autocomplete="off" placeholder="http://wrennie.local:8390" maxlength="200" />
		</SettingRow>
	</SettingGroup>

	<SettingGroup title="Weather" titleId="weather-title">
		<SettingRow
			label
			control="switch"
			title="Keep a record of the weather here"
			hint="The station gets the temperature, sky and wind from Open-Meteo every hour for Insights → Weather. Only its location is sent, to within about a kilometer. The first time, it also gets the last three months."
			below={noPlace && weatherOn ? needsPlace : undefined}
		>
			<input class="switch" type="checkbox" bind:checked={weatherOn} />
		</SettingRow>

		<div class="block stack" id="sensors">
			<div class="own-head">
				<div class="own-text">
					<h3>Your own sensors</h3>
					<p class="hint">
						If Home Assistant measures the weather in your yard, the station can use those readings instead of an estimate.
					</p>
				</div>
				{#if !sensorsOpen}
					<button class="btn btn-line sm" type="button" aria-expanded="false" onclick={() => (sensorsOpen = true)}>Set them up</button>
				{/if}
			</div>
			{#if sensorsOpen}
				<p class="hint">
					The station checks them every ten minutes over your home network and uses them in place of Open-Meteo’s numbers. This works even
					if the weather setting above is off.
				</p>
				<label class="field">
					<span class="label">Home Assistant’s address</span>
					<input bind:value={haUrl} type="url" inputmode="url" spellcheck="false" autocomplete="off" placeholder="http://homeassistant.local:8123" maxlength="200" />
					{#if error('home_assistant.url')}<span class="form-error">{error('home_assistant.url')}</span>{/if}
				</label>
				<div class="field-row">
					<label class="field">
						<span class="label">A thermometer</span>
						<input bind:value={haTemperature} spellcheck="false" autocomplete="off" placeholder="sensor.garden_temperature" maxlength="120" />
						{#if error('home_assistant.temperature')}<span class="form-error">{error('home_assistant.temperature')}</span>{/if}
					</label>
					<label class="field">
						<span class="label">Sky and wind</span>
						<input bind:value={haWeather} spellcheck="false" autocomplete="off" placeholder="weather.home" maxlength="120" />
						{#if error('home_assistant.weather')}<span class="form-error">{error('home_assistant.weather')}</span>{/if}
					</label>
				</div>
				<label class="field">
					<span class="label">Access token</span>
					<input
						bind:value={haToken}
						type="password"
						autocomplete="off"
						spellcheck="false"
						maxlength="600"
						placeholder={tokenSet && !forgetToken ? 'One is set. Type another to replace it.' : 'A long-lived access token'}
					/>
					<span class="hint">You can create one on your profile page in Home Assistant, under Security → Long-lived access tokens. It’s saved on the station and never shown again.</span>
				</label>
				<div class="inline">
					<button class="btn btn-line sm" type="button" onclick={readSensors} disabled={probing || !haUrl.trim() || !(haTemperature.trim() || haWeather.trim())}>
						{probing ? 'Reading…' : 'Read them now'}
					</button>
					{#if tokenSet && !forgetToken}
						<button class="btn btn-quiet sm" type="button" onclick={() => ((forgetToken = true), (haToken = ''))}>Forget the token</button>
					{:else if forgetToken}
						<span class="hint">The token will be removed when you save.</span>
					{/if}
				</div>
				{#if probe}<p class="probe" class:ok={probe.ok} role="status">{probe.message}</p>{/if}
			{/if}
		</div>
	</SettingGroup>

	<FrontPageSettings bind:front {error} />

	<SaveBar {dirty} onsave={save} onreset={reset} />
{/if}

{#snippet useHere()}
	<div class="inline">
		<button class="btn btn-line sm" type="button" onclick={() => (webAddress = here)}>Use the address you’re on now</button>
		<span class="hint mono">{here}</span>
	</div>
{/snippet}

{#snippet needsPlace()}
	<p class="hint">This starts once you set the station’s location above.</p>
{/snippet}

<style>
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.name {
		width: 320px;
	}
	.stack {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.own-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 16px;
	}
	.own-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.own-head .btn {
		flex-shrink: 0;
	}
	h3 {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
	}
	.inline {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 12px;
	}
	.mono {
		font-family: var(--mono);
		font-size: 12.5px;
		overflow-wrap: anywhere;
	}
	.probe {
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 14px;
		line-height: 1.45;
	}
	.probe.ok {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
</style>
