<script lang="ts">
	import { onMount } from 'svelte';
	import AlertBirds from '$components/AlertBirds.svelte';
	import AlertPlaces from '$components/AlertPlaces.svelte';
	import AlertWording from '$components/AlertWording.svelte';
	import Icon from '$components/Icon.svelte';
	import OptionList from '$components/OptionList.svelte';
	import PhoneAlert from '$components/PhoneAlert.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { api, ApiError, type AlertChoices, type AlertPreview, type NotifyLevel, type NotifyListing, type NotifyTarget, type SentAlert } from '$lib/api';
	import { placeName, Popups } from '$lib/device.svelte';
	import { ago, clockTime } from '$lib/format';
	import { settingsEditor } from '$lib/settings.svelte';

	let targets = $state<NotifyTarget[]>([]);
	let listing = $state<NotifyListing | null>(null);
	const popups = new Popups(); // whether this browser is one of the places
	let recent = $state<SentAlert[]>([]);
	let loaded = $state(false);
	let error = $state<string | null>(null);
	// How much a place hears. What is news comes to every place that hears of birds at all; each
	// step down adds to it (the station has these four and no others).
	const LEVELS: { value: NotifyLevel; title: string; text: string }[] = [
		{ value: 'unusual', title: 'Only what is news', text: 'Only the three above. Most people choose this.' },
		{ value: 'firsts', title: 'News, and each bird’s first visit of the day', text: 'One alert a day for each bird that’s heard.' },
		{ value: 'everything', title: 'Every visit', text: 'An alert every time a bird visits. Use “How often” to limit alerts about busy birds.' },
		{ value: 'reports', title: 'No birds', text: 'Only the daily summary or weekly report, if you turn them on below. Birds with alerts turned on from their own page still send them.' }
	];
	const GAPS = [0, 5, 10, 15, 30, 60, 120, 360, 720, 1440];
	const gapWords = (m: number) => (m === 0 ? 'none (every visit)' : m < 60 ? `${m} minutes` : m === 60 ? 'an hour' : m < 1440 ? `${m / 60} hours` : 'a day');

	/** Whether a place hears about birds (BirdWeather is sent every counted bird; a monitor only that the station listens). */
	const hears = (t: NotifyTarget) => t.kind !== 'birdweather' && t.kind !== 'monitor';
	const places = $derived(targets.filter((t) => hears(t) && (t.kind !== 'push' || !!listing?.devices)));
	const nameOf = (t: NotifyTarget) => placeName(t, listing?.devices ?? 0, popups);
	/** The place whose choices the page shows: the first, until another is chosen. */
	let chosen = $state<number | null>(null);
	const place = $derived(places.find((t) => t.id === chosen) ?? places[0] ?? null);
	const choices = $derived((place?.config ?? {}) as AlertChoices);
	const usualGap = $derived(listing?.defaults.gap_minutes ?? 30);
	const gap = $derived(choices.gap_minutes ?? usualGap);
	const gaps = $derived(GAPS.includes(gap) ? GAPS : [...GAPS, gap].sort((a, b) => a - b));
	const ownWords = $derived(!!(choices.title || choices.body || choices.many_title || choices.many_line));
	// (A phone's own alert service carries words; email and most others take a picture too.)
	const takesPhoto = $derived(!!place && ['email', 'push', 'apprise'].includes(place.kind));
	// The summary and the report go to places that take a longer message; a pop-up is a line or two.
	const takesReports = $derived(!!place && place.kind !== 'push');

	// The level follows the station after every change, kept or not.
	let level = $state<NotifyLevel>('unusual');
	$effect(() => {
		level = place?.level ?? 'unusual';
	});

	function choose(id: number) {
		chosen = id;
		editing = false;
		live = null;
	}

	// What is news is the station's own meaning of "back" and "rare" (Settings → Detection).
	const counting = $derived(settingsEditor.current?.counting ?? null);

	async function load() {
		try {
			const [t, r] = await Promise.all([api.notifyTargets(), api.recentAlerts(20)]);
			listing = t;
			targets = t.items;
			recent = r.items;
			error = null;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loaded = true;
		}
	}
	onMount(() => {
		void load();
		void popups.check();
		void settingsEditor.load(true).catch(() => {});
	});

	async function act(action: () => Promise<unknown>) {
		let problem: string | null = null;
		try {
			await action();
		} catch (e) {
			problem = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		}
		await load();
		error = problem ?? error;
		return problem === null;
	}

	/** A choice of the place in view, saved as it is made; ``undo`` puts the control back if the station says no. */
	async function set(change: Parameters<typeof api.changeNotifyTarget>[1], undo?: () => void) {
		const id = place?.id;
		if (id === undefined) return;
		if (!(await act(() => api.changeNotifyTarget(id, change)))) undo?.();
	}
	const flip = (e: Event, change: (on: boolean) => Parameters<typeof api.changeNotifyTarget>[1]) => {
		const box = e.currentTarget as HTMLInputElement;
		void set(change(box.checked), () => (box.checked = !box.checked));
	};

	const STATUS: Record<SentAlert['status'], string> = {
		pending: 'waiting',
		sending: 'sending',
		sent: 'sent',
		failed: 'failed',
		expired: 'gave up',
		skipped: 'skipped'
	};
	const when = (ms: number) => ago(Math.max(0, Math.round((Date.now() - ms) / 1000)));
	/** "22:00", as the app writes a time of day. */
	const hour = (hhmm: string) => clockTime(Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5)));

	// How an alert will look: the station's own answer for the wording in view (the place's, or
	// Wrennie's own while there is nowhere yet), and for the wording being typed while it is open.
	let editing = $state(false);
	let live = $state<{ preview: AlertPreview; several: boolean } | null>(null);
	let preview = $state<AlertPreview | null>(null);
	const words = $derived(JSON.stringify([choices.title ?? '', choices.body ?? '', choices.many_title ?? '', choices.many_line ?? '']));
	$effect(() => {
		const [title, body, many_title, many_line] = JSON.parse(words) as string[];
		if (!loaded) return;
		let stale = false;
		api.previewAlert({ title, body, many_title, many_line })
			.then((answer) => {
				if (!stale) preview = answer;
			})
			.catch(() => {
				/* the picture is a help, not a need */
			});
		return () => {
			stale = true;
		};
	});
	const shown = $derived(live?.preview ?? preview);
	const severalToo = $derived(live ? live.several : !!(choices.many_title || choices.many_line) && !choices.one_per_bird);
	const messages = $derived(shown ? (severalToo ? [shown.one, shown.several] : [shown.one]) : []);

	// The bird's photo is drawn only where it will really come along.
	const withPhoto = $derived(!!place && takesPhoto && !!choices.photo && !!listing?.photos);
	let exampleSci = $state<string | null>(null);
	const example = $derived(shown?.bird ?? '');
	$effect(() => {
		const name = example;
		if (!name || !withPhoto) return;
		let stale = false;
		api.searchBirds(name)
			.then((found) => {
				if (!stale) exampleSci = found.items.find((b) => b.common_name === name)?.sci_name ?? null;
			})
			.catch(() => {});
		return () => {
			stale = true;
		};
	});

	// With room beside the settings the picture of the alert stays in view there; without, it
	// stands with the wording.
	let width = $state(0);
	const wide = $derived(width >= 860);
</script>

<svelte:head><title>Notifications · Settings · Wrennie</title></svelte:head>

{#snippet phone()}
	<PhoneAlert
		{messages}
		sci={withPhoto ? exampleSci : null}
		caption={shown ? `How an alert will look, with the ${shown.bird} as the example.` : 'How an alert will look.'}
	/>
{/snippet}

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

<!-- ("settings-wide" asks the settings layout for the whole width: the alert is drawn beside the settings.) -->
<div class="cols settings-wide" class:wide bind:clientWidth={width}>
		<div class="main">
			<AlertPlaces {listing} {loaded} {act} {popups} onadded={choose} />

			{#if places.length > 1 && place}
				<div class="whose">
					<span class="overline" id="whose-label">Choices for</span>
					<div class="seg" role="group" aria-labelledby="whose-label">
						{#each places as p (p.id)}
							<button type="button" class:on={p.id === place.id} aria-pressed={p.id === place.id} onclick={() => choose(p.id)}>{nameOf(p)}</button>
						{/each}
					</div>
				</div>
			{/if}

			<SettingGroup title="What you’ll hear about" id="tell">
				<SettingRow icon="sparkle" title="A bird new to this station" hint="The first time it’s ever heard here." />
				<SettingRow icon="refresh" title="A bird back after a while">
					{#snippet note()}
						{#if counting}After {counting.back_after_days} days away.{:else}After a while away.{/if}
						<a href="/station/settings/detection#counting">Change the days</a>
					{/snippet}
				</SettingRow>
				<SettingRow icon="pin" title="A bird that is rare here">
					{#snippet note()}
						{#if counting}Heard on {counting.rare_days === 1 ? 'one day only' : `${counting.rare_days} days or fewer`}{:else}Heard on only a few days{/if}, or unusual for your
						area at this time of year.
						<a href="/station/settings/detection#counting">Change the days</a>
					{/snippet}
				</SettingRow>

				{#if !loaded}
					<div class="block"><div class="skeleton" style="height: 96px" aria-hidden="true"></div></div>
				{:else if place}
					<div class="how-much">
						<h3 id="how-much-title">How much to tell {place.kind === 'push' ? nameOf(place).replace(/^./, (c) => c.toLowerCase()) : place.name}</h3>
						<OptionList name="level" labelledby="how-much-title" options={LEVELS} bind:value={level} onchange={(v) => set({ level: v })} />
					</div>
					<SettingRow label control="switch" icon="help" title="A new bird waiting for your approval" hint="A bird that’s less likely here at this time of year, but was heard clearly. It isn’t counted yet. The alert opens Review so you can listen and decide.">
						<input class="switch" type="checkbox" checked={!!choices.possible} onchange={(e) => flip(e, (on) => ({ config: { possible: on } }))} />
					</SettingRow>
				{:else}
					<div class="block nowhere">
						<p>After you choose where alerts go, you can pick how many you get here, from only the news above to every visit.</p>
					</div>
				{/if}
			</SettingGroup>

			{#if place}
				<SettingGroup title={places.length > 1 ? `How often · ${nameOf(place)}` : 'How often'} id="how-often">
					<SettingRow label icon="clock" title="Time between alerts about the same bird" hint="So a busy bird doesn’t fill your phone. News always arrives right away.">
						<select
							value={gap}
							onchange={(e) => {
								const list = e.currentTarget;
								void set({ config: { gap_minutes: Number(list.value) } }, () => (list.value = String(gap)));
							}}
						>
							{#each gaps as m (m)}<option value={m}>{gapWords(m)}{m === usualGap ? ' (usual)' : ''}</option>{/each}
						</select>
					</SettingRow>
					<SettingRow
						icon="moon"
						control={place.quiet_from && place.quiet_to ? 'pick' : 'switch'}
						title="Quiet hours"
						hint={place.quiet_from && place.quiet_to ? `Alerts wait until ${hour(place.quiet_to)}, then arrive together.` : 'Alerts come at any hour.'}
					>
						{#if place.quiet_from && place.quiet_to}
							<span class="hours">
								<input
									type="time"
									aria-label="Quiet from"
									value={place.quiet_from}
									onchange={(e) => set({ quiet_from: e.currentTarget.value, quiet_to: place.quiet_to })}
								/>
								<span class="to">to</span>
								<input
									type="time"
									aria-label="Quiet until"
									value={place.quiet_to}
									onchange={(e) => set({ quiet_from: place.quiet_from, quiet_to: e.currentTarget.value })}
								/>
							</span>
						{/if}
						<label class="press">
							<input
								class="switch"
								type="checkbox"
								aria-label="Quiet hours"
								checked={!!(place.quiet_from && place.quiet_to)}
								onchange={(e) => flip(e, (on) => (on ? { quiet_from: '22:00', quiet_to: '06:30' } : { quiet_from: null, quiet_to: null }))}
							/>
						</label>
					</SettingRow>
					<SettingRow
						label
						control="switch"
						icon="calendar"
						title="A summary of the day"
						hint={takesReports ? `One message each evening at ${clockTime(20 * 60 + 30)}, with a short summary of the day.` : 'For your phone, email and other apps. It’s too long for a pop-up.'}
					>
						<input class="switch" type="checkbox" checked={takesReports && place.daily_summary} disabled={!takesReports} onchange={(e) => flip(e, (on) => ({ daily_summary: on }))} />
					</SettingRow>
					<SettingRow
						label
						control="switch"
						icon="list"
						title="A weekly report"
						hint={takesReports ? 'One message every Sunday, with a summary of the week.' : 'For your phone, email and other apps. It’s too long for a pop-up.'}
					>
						<input class="switch" type="checkbox" checked={takesReports && place.weekly_report} disabled={!takesReports} onchange={(e) => flip(e, (on) => ({ weekly_report: on }))} />
					</SettingRow>
				</SettingGroup>
			{/if}

			{#if place || (loaded && !wide)}
				<SettingGroup title={places.length > 1 && place ? `What an alert says · ${nameOf(place)}` : 'What an alert says'} id="wording">
					<div class="block says" class:split={!wide}>
						<div class="wording">
							{#if place && editing && listing}
								{#key place.id}
									<AlertWording
										target={place}
										{listing}
										bind:live
										onsaved={load}
										onclose={() => {
											editing = false;
											live = null;
										}}
									/>
								{/key}
							{:else if place}
								<div class="more">
									<span class="more-text">
										<span class="more-title">{ownWords ? 'Its own wording' : 'Wrennie’s own wording'}</span>
										<span class="hint">{choices.one_per_bird ? 'Each bird gets its own message, even when several are heard at once.' : 'When several birds are heard at once, they’re sent in one message.'}</span>
									</span>
									<button class="btn btn-line sm" type="button" aria-expanded="false" onclick={() => (editing = true)}>Change the wording</button>
								</div>
							{:else}
								<div class="more">
									<span class="more-text">
										<span class="more-title">Wrennie’s own wording</span>
										<span class="hint">After you add a place for alerts to go, you can change the wording for it.</span>
									</span>
								</div>
							{/if}
						</div>
						{#if !wide}<div class="in-card">{@render phone()}</div>{/if}
					</div>
					{#if place && takesPhoto}
						<SettingRow
							label
							control="switch"
							title="Include a photo of the bird"
							hint={listing?.photos ? 'Adds a photo to alerts about a single bird, if the app that receives them can show pictures.' : 'Photos are turned off. Turn them on in Settings → Recordings & photos.'}
						>
							<input class="switch" type="checkbox" checked={!!choices.photo && !!listing?.photos} disabled={!listing?.photos} onchange={(e) => flip(e, (on) => ({ config: { photo: on } }))} />
						</SettingRow>
					{/if}
				</SettingGroup>
			{/if}

			<SettingGroup title="Which birds" id="alert-birds" titleId="birds-title" quiet lead="These choices apply everywhere your alerts go. Birds you leave out here are still detected, counted and recorded. You can also change how often you get alerts about a bird on its own page.">
				<AlertBirds />
			</SettingGroup>

			{#if loaded}
				<SettingGroup title="Recently sent" titleId="recent-title" quiet>
					<ul class="recent">
						{#each recent as r (r.id)}
							<li>
								<span class="mono when">{when(r.created_utc_ms)}</span>
								<span>
									{r.about ?? r.kind} → {r.target} · <span class="status {r.status}">{STATUS[r.status]}</span>{#if r.error && r.status !== 'sent'}<span class="err"> · {r.error}</span>{/if}
								</span>
							</li>
						{:else}
							<li class="none">Nothing sent yet.</li>
						{/each}
					</ul>
				</SettingGroup>
			{/if}

			<p class="saved-note"><Icon name="check" size={15} weight={2.2} />Changes on this page are saved automatically.</p>
		</div>

		{#if wide}<aside class="side">{@render phone()}</aside>{/if}
</div>

<style>
	.cols {
		min-width: 0;
	}
	.cols.wide {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 300px;
		gap: 28px;
		align-items: start;
	}
	.main {
		display: flex;
		flex-direction: column;
		gap: 20px;
		min-width: 0;
	}
	.side {
		position: sticky;
		top: 20px;
	}

	/* Whose choices the page shows, when alerts go to more than one place. */
	.whose {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 12px;
	}

	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	h3 {
		font-size: 12.5px;
		font-weight: 600;
		line-height: 1.3;
		letter-spacing: 0.01em;
		color: var(--ink-3);
	}
	.how-much h3 {
		padding: 16px 22px 8px;
	}
	.nowhere p {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.hours {
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
	.hours input {
		width: 124px;
	}
	.to {
		font-size: 13.5px;
		color: var(--ink-3);
	}
	/* A switch that stands by itself (not in a row that is its label) gets room around it to press. */
	.press {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		cursor: pointer;
	}

	.more-title {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
		color: var(--ink);
	}
	/* What an alert says: the wording, and beside it the alert as a phone shows it. */
	.says.split {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(0, 280px);
		gap: 20px;
		align-items: start;
	}
	.more {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 10px 16px;
	}
	.more-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}

	.recent {
		list-style: none;
		margin: 0;
		padding: 6px 22px 16px;
	}
	.recent li {
		display: grid;
		grid-template-columns: 110px minmax(0, 1fr);
		gap: 10px;
		padding: 6px 0;
		font-size: 13.5px;
		color: var(--ink-2);
		overflow-wrap: anywhere;
	}
	.recent .none {
		display: block;
		color: var(--ink-3);
	}
	.when {
		font-size: 13px;
		color: var(--ink-3);
	}
	.status.sent {
		color: var(--moss-ink);
	}
	.status.failed,
	.status.expired,
	.err {
		color: var(--ember);
	}
	.saved-note {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 13px;
		color: var(--ink-3);
	}

	@media (max-width: 600px) {
		.whose .seg button {
			min-height: 44px;
		}
		.how-much h3 {
			padding: 14px 16px 6px;
		}
		.says.split {
			grid-template-columns: minmax(0, 1fr);
		}
		.recent {
			padding: 4px 16px 14px;
		}
		.recent li {
			grid-template-columns: minmax(0, 1fr);
			gap: 0;
		}
	}
</style>
