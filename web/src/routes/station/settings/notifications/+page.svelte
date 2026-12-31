<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { page } from '$app/state';
	import { replaceState } from '$app/navigation';
	import AlertBirds from '$components/AlertBirds.svelte';
	import AlertPlaces from '$components/AlertPlaces.svelte';
	import AlertWording from '$components/AlertWording.svelte';
	import Icon from '$components/Icon.svelte';
	import OptionList from '$components/OptionList.svelte';
	import PhoneAlert from '$components/PhoneAlert.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { api, ApiError, type AlertChoices, type AlertPreview, type NotifyLevel, type NotifyListing, type NotifyTarget, type SentAlert } from '$lib/api';
	import { PLACE_ICONS, placeName, Popups } from '$lib/device.svelte';
	import { ago, clockTime } from '$lib/format';
	import { settingsEditor } from '$lib/settings.svelte';
	import { stands } from '$lib/stands';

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
	/** A place in the middle of a sentence. */
	const said = (t: NotifyTarget) => (t.kind === 'push' ? nameOf(t).replace(/^./, (c) => c.toLowerCase()) : t.name);

	/** The place whose settings the page shows. None is all of them at once, which is where it starts. */
	let chosen = $state<number | null>(null);
	const one = $derived(places.length === 1 ? places[0] : (places.find((t) => t.id === chosen) ?? null));
	const inView = $derived(one ? [one] : places);
	const whose = $derived(places.length > 1 ? ` · ${one ? nameOf(one) : 'All devices'}` : '');
	const HOW_MANY = ['', '', 'both', 'all three', 'all four', 'all five', 'all six', 'all seven', 'all eight', 'all nine'];

	/** A setting as the places in view have it: the first one's, and whether another has it differently. */
	function has<T>(of: NotifyTarget[], read: (t: NotifyTarget, choices: AlertChoices) => T): { value: T | undefined; varies: boolean } {
		const values = of.map((t) => read(t, (t.config ?? {}) as AlertChoices));
		return { value: values[0], varies: values.some((v) => JSON.stringify(v) !== JSON.stringify(values[0])) };
	}
	// The summary and the report go to places that take a longer message; a pop-up is a line or two.
	const readers = $derived(inView.filter((t) => t.kind !== 'push'));
	// (A phone's own alert service carries words; email and most others take a picture too.)
	const pictured = $derived(inView.filter((t) => ['email', 'push', 'apprise'].includes(t.kind)));
	const usualGap = $derived(listing?.defaults.gap_minutes ?? 30);
	const tells = $derived(has(inView, (t) => t.level));
	const possible = $derived(has(inView, (_, c) => !!c.possible));
	const gap = $derived(has(inView, (_, c) => c.gap_minutes ?? usualGap));
	const quiet = $derived(has(inView, (t) => (t.quiet_from && t.quiet_to ? { from: t.quiet_from, to: t.quiet_to } : null)));
	const daily = $derived(has(readers, (t) => !!t.daily_summary));
	const weekly = $derived(has(readers, (t) => !!t.weekly_report));
	const photo = $derived(has(pictured, (_, c) => !!c.photo));
	const wording = $derived(
		has(inView, (_, c) => ({ title: c.title ?? '', body: c.body ?? '', many_title: c.many_title ?? '', many_line: c.many_line ?? '', one_per_bird: !!c.one_per_bird }))
	);
	const choices = $derived<AlertChoices>(wording.value ?? {});
	const gaps = $derived(GAPS.includes(gap.value ?? usualGap) ? GAPS : [...GAPS, gap.value!].sort((x, y) => x - y));
	const ownWords = $derived(!!(choices.title || choices.body || choices.many_title || choices.many_line));

	// The level follows the station after every change, kept or not. ('' is none of them: they differ.)
	let level = $state<NotifyLevel | ''>('unusual');
	$effect(() => {
		level = tells.varies ? '' : (tells.value ?? 'unusual');
	});

	function choose(id: number | null) {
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
	/** Today's card about alerts on a phone leads straight to that phone's steps. (Said once: a reload, or Back, opens the page as it is.) */
	const toPhone = page.url.searchParams.get('add') === 'phone';
	onMount(() => {
		if (toPhone) void tick().then(() => replaceState(page.url.pathname + page.url.hash, page.state));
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

	type Change = Parameters<typeof api.changeNotifyTarget>[1];
	async function change(of: NotifyTarget[], to: Change) {
		for (const t of of) await api.changeNotifyTarget(t.id, to);
	}
	/** A choice for the places in view, saved as it is made. If the station says no, ``back`` puts the
	    control to what is kept: with several places, some may have it already. */
	async function set(to: Change, back?: () => void, of = inView) {
		if (await act(() => change(of, to))) return;
		await tick();
		back?.();
	}
	/** A switch. One that stands halfway, because the places differ, turns on for all of them. */
	const flip = (e: Event, now: () => { value: unknown; varies: boolean }, to: (on: boolean) => Change, of = inView) => {
		const box = e.currentTarget as HTMLInputElement;
		void set(
			to(box.checked),
			() => {
				box.checked = !now().varies && !!now().value;
				box.indeterminate = now().varies;
			},
			of
		);
	};
	/** Quiet hours to start with: ones that a place in view has already. */
	const hours = $derived(inView.find((t) => t.quiet_from && t.quiet_to) ?? { quiet_from: '22:00', quiet_to: '06:30' });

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
	// (Where the wording differs, the picture is the first place's, and says so.)
	const pictureOf = $derived(wording.varies && !live && inView[0] ? ` on ${said(inView[0])}` : '');
	const messages = $derived(shown ? (severalToo ? [shown.one, shown.several] : [shown.one]) : []);

	// The bird's photo is drawn only where it will really come along.
	const withPhoto = $derived(!!pictured.length && pictured.length === inView.length && !photo.varies && !!photo.value && !!listing?.photos);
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
		caption={shown ? `How an alert will look${pictureOf}, with the ${shown.bird} as the example.` : 'How an alert will look.'}
	/>
{/snippet}

{#snippet hint(setting: { varies: boolean }, text: string)}
	{#if setting.varies}<strong class="varies">Different on each device.</strong>{/if}
	{text}
{/snippet}

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

<!-- ("settings-wide" asks the settings layout for the whole width: the alert is drawn beside the settings.) -->
<div class="cols settings-wide" class:wide bind:clientWidth={width}>
		<div class="main">
			<AlertPlaces {listing} {loaded} {act} {popups} {toPhone} onadded={() => choose(null)} />

			{#if places.length > 1}
				<section class="card whose" aria-labelledby="whose-title">
					<h2 id="whose-title">Apply these settings to</h2>
					<div class="devices" role="group" aria-labelledby="whose-title">
						<button type="button" class="device" aria-pressed={!one} onclick={() => choose(null)}><Icon name="bell" size={18} />All devices</button>
						{#each places as p (p.id)}
							<button type="button" class="device" aria-pressed={one?.id === p.id} onclick={() => choose(p.id)}><Icon name={PLACE_ICONS[p.kind]} size={18} />{nameOf(p)}</button>
						{/each}
					</div>
					<p aria-live="polite">
						{#if one}
							Changes below apply only to {said(one)}. “Which birds” is the same for every device.
						{:else}
							Changes below apply to {HOW_MANY[places.length] ?? `all ${places.length}`}. To give one device its own settings, choose it here.
						{/if}
					</p>
				</section>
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
				{:else if places.length}
					<div class="how-much">
						<h3 id="how-much-title">How much to tell {one ? said(one) : 'you'}</h3>
						{#if tells.varies}<p class="hint"><strong class="varies">Different on each device.</strong> Choose one to use it for all of them.</p>{/if}
						<OptionList name="level" labelledby="how-much-title" options={LEVELS} bind:value={level} onchange={(v) => v && set({ level: v })} />
					</div>
					<SettingRow label control="switch" icon="help" title="A new bird waiting for your approval">
						{#snippet note()}{@render hint(possible, 'A bird that’s less likely here at this time of year, but was heard clearly. It isn’t counted yet. The alert opens Review so you can listen and decide.')}{/snippet}
						<input class="switch" type="checkbox" use:stands={possible} onchange={(e) => flip(e, () => possible, (on) => ({ config: { possible: on } }))} />
					</SettingRow>
				{:else}
					<div class="block nowhere">
						<p>After you choose where alerts go, you can pick how many you get here, from only the news above to every visit.</p>
					</div>
				{/if}
			</SettingGroup>

			{#if places.length}
				<SettingGroup title="How often{whose}" id="how-often">
					<SettingRow label icon="clock" title="Time between alerts about the same bird" hint="So a busy bird doesn’t fill your phone. News always arrives right away.">
						<select
							value={gap.varies ? '' : gap.value}
							onchange={(e) => {
								const list = e.currentTarget;
								void set({ config: { gap_minutes: Number(list.value) } }, () => (list.value = gap.varies ? '' : String(gap.value)));
							}}
						>
							{#if gap.varies}<option value="" disabled>Different on each device</option>{/if}
							{#each gaps as m (m)}<option value={m}>{gapWords(m)}{m === usualGap ? ' (usual)' : ''}</option>{/each}
						</select>
					</SettingRow>
					<SettingRow icon="moon" control={quiet.value && !quiet.varies ? 'pick' : 'switch'} title="Quiet hours">
						{#snippet note()}{@render hint(
								quiet,
								quiet.varies
									? `Turn this on to use ${hour(hours.quiet_from!)} to ${hour(hours.quiet_to!)} for all of them.`
									: quiet.value
										? `Alerts wait until ${hour(quiet.value.to)}, then arrive together.`
										: 'Alerts come at any hour.'
							)}{/snippet}
						{#if quiet.value && !quiet.varies}
							{@const { from, to } = quiet.value}
							<span class="hours">
								<input type="time" aria-label="Quiet from" value={from} onchange={(e) => set({ quiet_from: e.currentTarget.value, quiet_to: to })} />
								<span class="to">to</span>
								<input type="time" aria-label="Quiet until" value={to} onchange={(e) => set({ quiet_from: from, quiet_to: e.currentTarget.value })} />
							</span>
						{/if}
						<label class="press">
							<input
								class="switch"
								type="checkbox"
								aria-label="Quiet hours"
								use:stands={quiet}
								onchange={(e) => flip(e, () => quiet, (on) => (on ? { quiet_from: hours.quiet_from, quiet_to: hours.quiet_to } : { quiet_from: null, quiet_to: null }))}
							/>
						</label>
					</SettingRow>
					{#each [{ icon: 'calendar' as const, title: 'A summary of the day', what: `One message each evening at ${clockTime(20 * 60 + 30)}, with a short summary of the day.`, now: daily, at: () => daily, to: (on: boolean) => ({ daily_summary: on }) }, { icon: 'list' as const, title: 'A weekly report', what: 'One message every Sunday, with a summary of the week.', now: weekly, at: () => weekly, to: (on: boolean) => ({ weekly_report: on }) }] as r (r.title)}
						<SettingRow label control="switch" icon={r.icon} title={r.title}>
							{#snippet note()}{@render hint(
									r.now,
									!readers.length ? 'For your phone, email and other apps. It’s too long for a pop-up.' : readers.length < inView.length ? `${r.what} It’s too long for a pop-up, so it isn’t sent as one.` : r.what
								)}{/snippet}
							<input class="switch" type="checkbox" use:stands={r.now} disabled={!readers.length} onchange={(e) => flip(e, r.at, r.to, readers)} />
						</SettingRow>
					{/each}
				</SettingGroup>
			{/if}

			{#if places.length || (loaded && !wide)}
				<SettingGroup title="What an alert says{whose}" id="wording">
					<div class="block says" class:split={!wide}>
						<div class="wording">
							{#if places.length && editing && listing}
								{#key one?.id}
									<AlertWording
										config={wording.varies ? {} : choices}
										{listing}
										bind:live
										save={async (words) => {
											await change(inView, { config: { ...words } }).finally(load);
										}}
										onclose={() => {
											editing = false;
											live = null;
										}}
									/>
								{/key}
							{:else if places.length}
								<div class="more">
									<span class="more-text">
										<span class="more-title">{wording.varies ? 'Different on each device' : ownWords ? (one ? 'Its own wording' : 'Your own wording') : 'Wrennie’s own wording'}</span>
										<span class="hint">
											{#if wording.varies}If you change the wording here, all of them use the new one.{:else if choices.one_per_bird}Each bird gets its own message, even when several are heard at once.{:else}When several birds are heard at once, they’re sent in one message.{/if}
										</span>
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
					{#if pictured.length}
						<SettingRow label control="switch" title="Include a photo of the bird">
							{#snippet note()}{@render hint(
									photo,
									listing?.photos ? 'Adds a photo to alerts about a single bird, if the app that receives them can show pictures.' : 'Photos are turned off. Turn them on in Settings → Recordings & photos.'
								)}{/snippet}
							<input
								class="switch"
								type="checkbox"
								use:stands={listing?.photos ? photo : { value: false, varies: false }}
								disabled={!listing?.photos}
								onchange={(e) => flip(e, () => photo, (on) => ({ config: { photo: on } }), pictured)}
							/>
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

	/* Which device the settings under it are for, when alerts go to more than one: as plain to see as
	   the card above, so that nobody sets up one device and takes it for all of them. */
	.whose {
		padding: 18px 22px 16px;
	}
	.whose h2 {
		font-size: 20px;
		font-weight: 650;
		line-height: 1.25;
		letter-spacing: -0.015em;
	}
	.whose p {
		margin-top: 12px;
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.devices {
		display: flex;
		flex-wrap: wrap;
		gap: 10px;
		margin-top: 12px;
	}
	.device {
		display: inline-flex;
		align-items: center;
		gap: 9px;
		min-width: 0;
		min-height: 46px;
		padding: 8px 16px;
		border: 1.5px solid var(--line-2);
		border-radius: 14px;
		background: var(--surface);
		color: var(--ink-2);
		font-size: 15px;
		font-weight: 600;
		text-align: left;
		overflow-wrap: anywhere;
	}
	.device:hover {
		border-color: var(--moss);
		color: var(--ink);
	}
	.device[aria-pressed='true'] {
		border-color: var(--primary);
		background: var(--primary);
		color: var(--on-primary);
	}
	.varies {
		font-weight: 650;
		color: var(--ink);
	}
	.how-much .hint {
		padding: 0 22px 10px;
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
		.whose {
			padding: 16px;
		}
		.devices {
			flex-direction: column;
		}
		.how-much .hint {
			padding: 0 16px 8px;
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
