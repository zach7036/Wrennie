<script lang="ts">
	import { onMount } from 'svelte';
	import ChoiceRow from '$components/ChoiceRow.svelte';
	import SaveBar from '$components/SaveBar.svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { GUIDES, api, type Guide, type StationAppearance } from '$lib/api';
	import { CLOCKS, NUMBERS, TEMPERATURES, THEMES, WINDS, parseFormats, resolved, sample, type Formats } from '$lib/appearance';
	import { prefs } from '$lib/prefs.svelte';
	import { settingsEditor } from '$lib/settings.svelte';

	const NOTHING: StationAppearance = { theme: null, temperature: null, wind: null, clock: null, numbers: null, guides: [...GUIDES] };
	let draft = $state<StationAppearance>({ ...NOTHING });
	// Field guides elsewhere, for the links on each bird's page.
	const GUIDE_CHOICES: { key: Guide; title: string; hint: string }[] = [
		{ key: 'allaboutbirds', title: 'All About Birds', hint: 'The Cornell Lab’s guide to birds of the Americas. Only shown for stations in the Americas.' },
		{ key: 'wikipedia', title: 'Wikipedia', hint: 'In the same language as your station’s bird names.' },
		{ key: 'xenocanto', title: 'xeno-canto', hint: 'Recordings of the bird from all over the world.' }
	];
	const setGuide = (key: Guide, on: boolean) => (draft.guides = GUIDES.filter((g) => (g === key ? on : draft.guides.includes(g))));
	/** The customs of the station's place, which alerts follow for whatever is left automatic. */
	let place = $state<Formats | null>(null);

	function reset() {
		const s = settingsEditor.current;
		if (s) draft = { ...NOTHING, ...s.appearance, guides: [...(s.appearance.guides ?? GUIDES)] };
	}

	const open = () => settingsEditor.open(reset);
	onMount(async () => {
		await open();
		try {
			place = parseFormats((await api.myPrefs()).place);
		} catch {
			place = null; // the preview waits; the choices still work
		}
	});

	const keys = ['theme', 'clock', 'numbers', 'temperature', 'wind'] as const;
	const dirty = $derived.by(() => {
		const s = settingsEditor.current?.appearance;
		return !!s && (keys.some((k) => draft[k] !== s[k]) || draft.guides.join() !== (s.guides ?? GUIDES).join());
	});

	async function save() {
		const ok = await settingsEditor.save((d) => {
			d.appearance = { ...draft, guides: [...draft.guides] };
		});
		if (ok) {
			reset();
			prefs.stationChose(draft);
		}
	}

	// "Automatic" first, then the choices themselves.
	const withAuto = <T extends string>(options: readonly { value: T; label: string }[]) => [{ value: null, label: 'Automatic' }, ...options] as { value: T | null; label: string }[];
	const alerts = $derived(place ? sample(resolved(draft, place)) : null);
</script>

<svelte:head><title>Appearance & units · Settings · Wrennie</title></svelte:head>

{#if !settingsEditor.current}
	<SettingsWaiting again={open} />
{:else}
	<SettingGroup title="For everyone here" titleId="look-title">
		{#snippet intro()}
			Automatic follows each person’s own phone or computer, and anyone can choose differently for themselves in
			<a href="/station/settings/account">Your account</a>.
		{/snippet}
		<ChoiceRow label="Theme" hint="Use the light or dark theme all the time, or let it follow your device." options={withAuto(THEMES)} value={draft.theme} onchange={(v) => (draft.theme = v)} />
		<ChoiceRow label="Clock" hint="Shows times as 6:12 PM or 18:12." options={withAuto(CLOCKS)} value={draft.clock} onchange={(v) => (draft.clock = v)} />
		<ChoiceRow label="Numbers" hint="How commas and periods are used in large numbers and decimals." options={withAuto(NUMBERS)} value={draft.numbers} onchange={(v) => (draft.numbers = v)} />
		<ChoiceRow label="Temperature" hint="Used in the Journal and in Insights → Weather." options={withAuto(TEMPERATURES)} value={draft.temperature} onchange={(v) => (draft.temperature = v)} />
		<ChoiceRow label="Wind" hint="Miles per hour, kilometers per hour or meters per second." options={withAuto(WINDS)} value={draft.wind} onchange={(v) => (draft.wind = v)} />
	</SettingGroup>

	<SettingGroup
		title="In alerts"
		titleId="alerts-title"
		lead="Alerts use the choices above. Anything left on automatic uses what’s common where the station is."
	>
		{#if alerts}
			<div class="block">
				<p class="sample" aria-label="How times, numbers, temperature and wind will look in alerts"><span class="overline">Alerts will read</span><span class="mono">{alerts}</span></p>
			</div>
		{/if}
	</SettingGroup>

	<SettingGroup title="Field guides" titleId="guides-title" lead="Each bird’s page can link to more about it on other websites. Choose which ones to show.">
		{#each GUIDE_CHOICES as g (g.key)}
			<SettingRow label control="switch" title={g.title} hint={g.hint}>
				<input class="switch" type="checkbox" checked={draft.guides.includes(g.key)} onchange={(e) => setGuide(g.key, e.currentTarget.checked)} />
			</SettingRow>
		{/each}
	</SettingGroup>

	<SaveBar {dirty} onsave={save} onreset={reset} />
{/if}

<style>
	.sample {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 14px 16px;
		border-radius: var(--radius-sm);
		background: var(--sunken);
	}
	.sample .mono {
		font-size: 15px;
		color: var(--ink);
	}
</style>
