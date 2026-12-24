<script lang="ts">
	import { onMount } from 'svelte';
	import AlertBirds from '$components/AlertBirds.svelte';
	import AlertWording from '$components/AlertWording.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import OptionList from '$components/OptionList.svelte';
	import PhoneAlert from '$components/PhoneAlert.svelte';
	import PushToggle from '$components/PushToggle.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { api, ApiError, type AlertChoices, type AlertPreview, type NotifyKind, type NotifyLevel, type NotifyListing, type NotifyTarget, type SentAlert } from '$lib/api';
	import { ago, clockTime, time } from '$lib/format';
	import { settingsEditor } from '$lib/settings.svelte';
	import { station } from '$lib/station.svelte';

	let targets = $state<NotifyTarget[]>([]);
	let listing = $state<NotifyListing | null>(null);
	let available = $state<Record<NotifyKind, boolean>>({ webhook: true, apprise: false, mqtt: false, birdweather: true, monitor: true });
	let locationSet = $state(true);
	let recent = $state<SentAlert[]>([]);
	let loaded = $state(false);
	let error = $state<string | null>(null);
	let testing = $state<number | null>(null);
	let tested = $state<Record<number, { ok: boolean; message: string }>>({});
	let removing = $state<number | null>(null);
	let madeKey = $state<string | null>(null);

	let adding = $state<NotifyKind | null>(null);
	let saving = $state(false);
	let form = $state(blank());

	function blank() {
		return { name: '', url: '', urls: '', host: '', port: 1883, username: '', password: '', topic: '', tls: false, discovery: true, token: '', every_minutes: 5 };
	}

	const KINDS: { kind: NotifyKind; title: string; text: string; icon: IconName }[] = [
		{ kind: 'apprise', title: 'Phone or chat app', text: 'ntfy, Pushover, Telegram, Discord, email and many more, through Apprise.', icon: 'bell' },
		{ kind: 'mqtt', title: 'Home Assistant', text: 'Over MQTT, with a “last bird” sensor that sets itself up.', icon: 'home' },
		{ kind: 'webhook', title: 'Webhook', text: 'A signed message to an address of your own, for automations.', icon: 'link' },
		{ kind: 'birdweather', title: 'BirdWeather', text: 'Share each counted bird, with its recording, on BirdWeather’s map.', icon: 'globe' },
		{ kind: 'monitor', title: 'Uptime monitor', text: 'Tells Uptime Kuma, healthchecks.io or the like that the station is listening, so its silence raises the alarm.', icon: 'now' }
	];
	const kindTitle = (k: string) => (k === 'push' ? 'Browsers and phones' : (KINDS.find((x) => x.kind === k)?.title ?? k));
	const kindIcon = (k: string): IconName => (k === 'push' ? 'screen' : (KINDS.find((x) => x.kind === k)?.icon ?? 'bell'));
	const MONITOR_MINUTES = [1, 2, 5, 10, 15, 30, 60];

	// How much a place hears. What is news comes to every place that hears of birds at all; each
	// step down adds to it (the station has these four and no others).
	const LEVELS: { value: NotifyLevel; title: string; text: string }[] = [
		{ value: 'unusual', title: 'Only what is news', text: 'The three above and nothing else. Most people keep this.' },
		{ value: 'firsts', title: 'News, and each bird’s first visit of the day', text: 'One alert a day for every bird that turns up.' },
		{ value: 'everything', title: 'Every visit', text: 'Each time a bird comes by. “How often” keeps a busy bird from filling your phone.' },
		{ value: 'reports', title: 'No birds', text: 'Only the summary of the day or the weekly report, if you ask for one below. A bird set to alert on its own page still does.' }
	];
	const GAPS = [0, 5, 10, 15, 30, 60, 120, 360, 720, 1440];
	const gapWords = (m: number) => (m === 0 ? 'every visit (no wait)' : m < 60 ? `${m} minutes` : m === 60 ? 'an hour' : m < 1440 ? `${m / 60} hours` : 'a day');

	/** Whether a place hears about birds (BirdWeather is sent every counted bird; a monitor only that the station listens). */
	const hears = (t: NotifyTarget) => t.kind !== 'birdweather' && t.kind !== 'monitor';
	const places = $derived(targets.filter(hears));
	/** The place whose choices the page shows: the first, until another is chosen. */
	let chosen = $state<number | null>(null);
	const place = $derived(places.find((t) => t.id === chosen) ?? places[0] ?? null);
	const choices = $derived((place?.config ?? {}) as AlertChoices);
	const usualGap = $derived(listing?.defaults.gap_minutes ?? 30);
	const gap = $derived(choices.gap_minutes ?? usualGap);
	const gaps = $derived(GAPS.includes(gap) ? GAPS : [...GAPS, gap].sort((a, b) => a - b));
	const ownWords = $derived(!!(choices.title || choices.body || choices.many_title || choices.many_line));
	const takesPhoto = $derived(place?.kind === 'apprise' || place?.kind === 'push');
	// The summary and the report go to places that take a longer message; a browser's alert is a line or two.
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
			available = t.available;
			locationSet = t.location_set;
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

	async function add(e: SubmitEvent) {
		e.preventDefault();
		if (!adding) return;
		const kind = adding;
		const f = form;
		const config: Record<string, unknown> =
			kind === 'mqtt'
				? { host: f.host.trim(), port: Number(f.port) || 1883, username: f.username.trim(), topic: f.topic.trim(), tls: f.tls, discovery: f.discovery }
				: kind === 'monitor'
					? { every_minutes: Number(f.every_minutes) }
					: {};
		const secret: Record<string, string> =
			kind === 'webhook' || kind === 'monitor'
				? { url: f.url.trim() }
				: kind === 'apprise'
					? { urls: f.urls.trim() }
					: kind === 'mqtt'
						? { password: f.password }
						: { token: f.token.trim() };
		saving = true;
		let made: number | null = null;
		const ok = await act(async () => {
			// A new place starts with what is news and nothing more; its choices are made above once it is there.
			const answer = await api.addNotifyTarget({
				kind,
				name: f.name.trim() || kindTitle(kind),
				level: 'unusual',
				daily_summary: false,
				weekly_report: false,
				quiet_from: null,
				quiet_to: null,
				config,
				secret
			});
			madeKey = answer.signing_key ?? null;
			made = answer.target.id;
		});
		saving = false;
		if (ok) {
			adding = null;
			form = blank();
			if (made !== null && kind !== 'birdweather' && kind !== 'monitor') choose(made);
		}
	}

	async function test(t: NotifyTarget) {
		testing = t.id;
		try {
			tested = { ...tested, [t.id]: await api.testNotifyTarget(t.id) };
		} catch (e) {
			tested = { ...tested, [t.id]: { ok: false, message: e instanceof Error ? e.message : String(e) } };
		} finally {
			testing = null;
			await load();
		}
	}

	function stateLine(t: NotifyTarget): { tone: 'ok' | 'warn' | 'quiet'; text: string } {
		const now = Date.now();
		if (!t.enabled) return { tone: 'quiet', text: 'Turned off' };
		if (t.paused_until_utc_ms && t.paused_until_utc_ms > now && t.paused_until_utc_ms - now <= 5 * 60_000)
			return { tone: 'warn', text: `Trying again at ${time(t.paused_until_utc_ms, station.tz)}: ${t.last_error ?? ''}` };
		if (t.paused_until_utc_ms && t.paused_until_utc_ms > now)
			return { tone: 'warn', text: `Paused until ${time(t.paused_until_utc_ms, station.tz)} after failing: ${t.last_error ?? ''}` };
		if (t.failures > 0) return { tone: 'warn', text: `The last try failed: ${t.last_error ?? ''}` };
		if (t.kind === 'push' && t.last_error) return { tone: 'quiet', text: t.last_error };
		if (t.last_sent_utc_ms) return { tone: 'ok', text: `Last sent ${ago(Math.max(0, Math.round((now - t.last_sent_utc_ms) / 1000)))}` };
		return { tone: 'quiet', text: 'Nothing sent yet' };
	}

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
			{#if places.length > 1 && place}
				<div class="whose">
					<span class="overline" id="whose-label">Choices for</span>
					<div class="seg" role="group" aria-labelledby="whose-label">
						{#each places as p (p.id)}
							<button type="button" class:on={p.id === place.id} aria-pressed={p.id === place.id} onclick={() => choose(p.id)}>{p.name}</button>
						{/each}
					</div>
				</div>
			{/if}

			<SettingGroup title="Tell me about" id="tell">
				<SettingRow icon="sparkle" title="A bird new to this station" hint="The first time it is ever heard here." />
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
						<h3 id="how-much-title">How much to tell {place.name}</h3>
						<OptionList name="level" labelledby="how-much-title" options={LEVELS} bind:value={level} onchange={(v) => set({ level: v })} />
					</div>
					<SettingRow label control="switch" icon="help" title="A new bird waiting for your yes" hint="One that is only possible here at that time of year, heard clearly. It isn’t counted yet: the alert takes you to Review to listen and say.">
						<input class="switch" type="checkbox" checked={!!choices.possible} onchange={(e) => flip(e, (on) => ({ config: { possible: on } }))} />
					</SettingRow>
				{:else}
					<div class="block nowhere">
						<p>
							That is the news. It has nowhere to go yet: add this device or another place, then choose how much it hears, from only this
							news to every visit.
						</p>
						<a class="btn btn-ink sm" href="#where-title">Choose where alerts go</a>
					</div>
				{/if}
			</SettingGroup>

			{#if place}
				<SettingGroup title={places.length > 1 ? `How often · ${place.name}` : 'How often'} id="how-often">
					<SettingRow label icon="clock" title="The same bird again, at most every" hint="So a busy bird doesn’t fill your phone. News always comes at once.">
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
						hint={place.quiet_from && place.quiet_to ? `Alerts wait until ${hour(place.quiet_to)}, then come together.` : 'Alerts come at any hour.'}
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
						hint={takesReports ? `One message each evening at ${clockTime(20 * 60 + 30)}, with the day in a few lines.` : 'For phone and chat apps, Home Assistant and webhooks: browsers aren’t sent it.'}
					>
						<input class="switch" type="checkbox" checked={takesReports && place.daily_summary} disabled={!takesReports} onchange={(e) => flip(e, (on) => ({ daily_summary: on }))} />
					</SettingRow>
					<SettingRow
						label
						control="switch"
						icon="list"
						title="A weekly report"
						hint={takesReports ? 'One message on Sundays, with the week.' : 'For phone and chat apps, Home Assistant and webhooks: browsers aren’t sent it.'}
					>
						<input class="switch" type="checkbox" checked={takesReports && place.weekly_report} disabled={!takesReports} onchange={(e) => flip(e, (on) => ({ weekly_report: on }))} />
					</SettingRow>
				</SettingGroup>
			{/if}

			<SettingGroup title="Where alerts go" titleId="where-title" lead="No alert leaves the station until you add somewhere here.">
				{#if madeKey}
					<div class="block">
						<div class="made">
							<span class="made-title">The webhook’s signing key: copy it now, it won’t be shown again.</span>
							<code>{madeKey}</code>
							<span class="hint">Each message carries X-Wrennie-Signature: sha256 of “timestamp.body” with this key, so your end can check it came from here.</span>
							<div class="row-actions"><button class="btn btn-line sm" type="button" onclick={() => (madeKey = null)}>Done</button></div>
						</div>
					</div>
				{/if}

				<PushToggle row id="device-title" onchange={load} />

				{#if !loaded}
					<div class="block"><div class="skeleton" style="height: 64px" aria-hidden="true"></div></div>
				{:else}
					{#if targets.length}
						<ul class="targets">
							{#each targets as t (t.id)}
								{@const s = stateLine(t)}
								<li class="target" class:off={!t.enabled}>
									<div class="target-line">
										<span class="icon-tile"><Icon name={kindIcon(t.kind)} size={20} /></span>
										<span class="who">
											<span class="name">{t.name}</span>
											<span class="sub">{t.kind === 'push' ? 'Every browser and phone with alerts turned on' : kindTitle(t.kind)} · <span class="state {s.tone}">{s.text}</span></span>
										</span>
										<span class="actions">
											{#if removing === t.id}
												<span class="ask">Remove {t.name}?</span>
												<button class="btn btn-line sm" type="button" onclick={() => (removing = null)}>Keep</button>
												<button class="btn btn-danger sm" type="button" onclick={() => act(() => api.removeNotifyTarget(t.id)).then(() => (removing = null))}>Remove</button>
											{:else}
												<button class="btn btn-line sm" type="button" onclick={() => test(t)} disabled={testing === t.id || !t.enabled}>
													{testing === t.id ? 'Sending…' : 'Send a test'}
												</button>
												<button class="btn btn-quiet sm" type="button" onclick={() => (removing = t.id)}>Remove</button>
												<label class="press">
													<input
														class="switch"
														type="checkbox"
														aria-label="Send to {t.name}"
														checked={t.enabled}
														onchange={(e) => {
															const box = e.currentTarget;
															void act(() => api.changeNotifyTarget(t.id, { enabled: box.checked })).then((ok) => !ok && (box.checked = !box.checked));
														}}
													/>
												</label>
											{/if}
										</span>
									</div>
									{#if tested[t.id]}
										<p class="probe" class:ok={tested[t.id].ok} role="status">{tested[t.id].message}</p>
									{/if}
									{#if t.kind === 'monitor'}
										{@const every = (t.config as AlertChoices).every_minutes ?? listing?.defaults.every_minutes ?? 5}
										<div class="every">
											<label>
												<span class="every-label">Tell it the station is listening every</span>
												<select
													value={every}
													onchange={(e) => {
														const list = e.currentTarget;
														void act(() => api.changeNotifyTarget(t.id, { config: { every_minutes: Number(list.value) } })).then((ok) => !ok && (list.value = String(every)));
													}}
												>
													{#each MONITOR_MINUTES as m (m)}<option value={m}>{m === 1 ? 'minute' : `${m} minutes`}</option>{/each}
												</select>
											</label>
											<span class="hint">Nothing is sent while the station isn’t listening, or hears no sound from its microphone or stream: set the monitor to expect a call a little less often than this.</span>
										</div>
									{/if}
								</li>
							{/each}
						</ul>
					{/if}

					{#if adding}
						<form class="block add-form" onsubmit={add}>
							<h3>{kindTitle(adding)}</h3>
							<label class="field"><span class="label">Name</span><input bind:value={form.name} placeholder={kindTitle(adding)} maxlength="60" /></label>
							{#if adding === 'apprise'}
								<label class="field">
									<span class="label">Apprise addresses</span>
									<textarea class="code" bind:value={form.urls} rows="3" spellcheck="false" placeholder="ntfy://my-yard-birds&#10;pover://user@token" required></textarea>
									<span class="hint">One or more, in Apprise’s format. They’re kept on the station and never shown again.</span>
								</label>
							{:else if adding === 'webhook'}
								<label class="field">
									<span class="label">Address</span>
									<input bind:value={form.url} type="url" spellcheck="false" placeholder="https://homeassistant.local:8123/api/webhook/…" required />
									<span class="hint">Kept on the station and never shown again (a webhook’s address is often its password).</span>
								</label>
							{:else if adding === 'mqtt'}
								<div class="field-row">
									<label class="field"><span class="label">Broker</span><input bind:value={form.host} placeholder="homeassistant.local" spellcheck="false" required /></label>
									<label class="field"><span class="label">Port</span><input bind:value={form.port} type="number" min="1" max="65535" /></label>
								</div>
								<div class="field-row">
									<label class="field"><span class="label">User name</span><input bind:value={form.username} autocomplete="off" spellcheck="false" /></label>
									<label class="field"><span class="label">Password</span><input bind:value={form.password} type="password" autocomplete="new-password" /></label>
								</div>
								<label class="field"><span class="label">Topic <span class="optional">optional</span></span><input bind:value={form.topic} placeholder="wrennie/{(station.info?.name ?? 'station').toLowerCase().replace(/[^a-z0-9]+/g, '_')}" spellcheck="false" /></label>
								<label class="check"><input type="checkbox" bind:checked={form.discovery} />Show a “last bird” sensor in Home Assistant</label>
								<label class="check"><input type="checkbox" bind:checked={form.tls} />Use TLS</label>
							{:else if adding === 'monitor'}
								<label class="field">
									<span class="label">The monitor’s address</span>
									<input bind:value={form.url} type="url" spellcheck="false" placeholder="https://uptime.example/api/push/…" required />
									<span class="hint">
										The “push” or “heartbeat” address your monitor gives you. Kept on the station and never shown again. The station calls it
										while it is listening, and stops when it isn’t.
									</span>
								</label>
								<label class="field">
									<span class="label">Tell it every</span>
									<select bind:value={form.every_minutes}>
										{#each MONITOR_MINUTES as m (m)}<option value={m}>{m === 1 ? 'minute' : `${m} minutes`}{m === 5 ? ' (usual)' : ''}</option>{/each}
									</select>
								</label>
							{:else if adding === 'birdweather'}
								<label class="field">
									<span class="label">Station token</span>
									<input bind:value={form.token} spellcheck="false" autocomplete="off" required />
									<span class="hint">From your station’s page on app.birdweather.com. Counted birds with a recording are shared, with the station’s place to about a kilometer.</span>
								</label>
							{/if}
							{#if adding !== 'birdweather' && adding !== 'monitor'}
								<p class="hint">It starts with only what is news. Once it is added, choose how much it hears, and how often, at the top of this page.</p>
							{/if}
							<div class="row-actions">
								<button class="btn btn-line" type="button" onclick={() => ((adding = null), (form = blank()))}>Cancel</button>
								<button class="btn btn-ink" type="submit" disabled={saving}>{saving ? 'Adding…' : 'Add'}</button>
							</div>
						</form>
					{:else}
						<div class="kinds">
							<h3>Add somewhere</h3>
							{#each KINDS as k (k.kind)}
								{@const ready = available[k.kind] && (k.kind !== 'birdweather' || locationSet)}
								<button class="kind" type="button" onclick={() => (adding = k.kind)} disabled={!ready}>
									<span class="icon-tile"><Icon name={k.icon} size={20} /></span>
									<span class="kind-text">
										<span class="kind-title">{k.title}</span>
										<span class="hint">
											{#if !available[k.kind]}Not installed on this station yet{:else if k.kind === 'birdweather' && !locationSet}Set the station’s place first (Settings → Station){:else}{k.text}{/if}
										</span>
									</span>
									<span class="set-up">Set up</span>
								</button>
							{/each}
						</div>
					{/if}
				{/if}
			</SettingGroup>

			{#if place || (loaded && !wide)}
				<SettingGroup title={places.length > 1 && place ? `What an alert says · ${place.name}` : 'What an alert says'} id="wording">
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
										<span class="hint">{choices.one_per_bird ? 'A message for each bird, even when several come at once.' : 'Several birds at once come in one message.'}</span>
									</span>
									<button class="btn btn-line sm" type="button" aria-expanded="false" onclick={() => (editing = true)}>Change the wording</button>
								</div>
							{:else}
								<div class="more">
									<span class="more-text">
										<span class="more-title">Wrennie’s own wording</span>
										<span class="hint">Each place alerts go can have words of its own, once it is added.</span>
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
							title="Send the bird’s photo along"
							hint={listing?.photos ? 'With an alert about one bird, where the app that shows it takes pictures.' : 'Photos are off: turn them on in Settings → Recordings & photos.'}
						>
							<input class="switch" type="checkbox" checked={!!choices.photo && !!listing?.photos} disabled={!listing?.photos} onchange={(e) => flip(e, (on) => ({ config: { photo: on } }))} />
						</SettingRow>
					{/if}
				</SettingGroup>
			{/if}

			<SettingGroup title="Which birds" id="alert-birds" titleId="birds-title" quiet lead="For everywhere alerts go at once. A bird left out here is still heard, counted and recorded; each bird’s own page can also set how often you hear about it.">
				<AlertBirds />
			</SettingGroup>

			{#if loaded}
				<SettingGroup title="Sent lately" titleId="recent-title" quiet>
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

			<p class="saved-note"><Icon name="check" size={15} weight={2.2} />Changes on this page are saved as you make them.</p>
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
	.how-much h3,
	.kinds h3 {
		padding: 16px 22px 8px;
	}
	.nowhere {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 12px 20px;
	}
	.nowhere p {
		flex: 1 1 320px;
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

	/* Where alerts go: each place a row, then the kinds of place that can be added. */
	.targets {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.target {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 14px 22px;
		border-top: 1px solid var(--line);
	}
	.target:first-child {
		border-top: 0;
	}
	.target-line {
		display: grid;
		grid-template-columns: 40px minmax(0, 1fr) auto;
		align-items: center;
		gap: 10px 16px;
	}
	.target.off .icon-tile,
	.target.off .who {
		opacity: 0.6;
	}
	.who {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.name,
	.kind-title,
	.more-title {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
		color: var(--ink);
	}
	.sub {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
		overflow-wrap: anywhere;
	}
	.state.ok {
		color: var(--moss-ink);
	}
	.state.warn {
		color: var(--ember);
	}
	.actions {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 8px;
	}
	.ask {
		font-size: 13.5px;
		font-weight: 600;
		color: var(--danger);
	}
	.probe {
		padding: 10px 14px;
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
	.every {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding-left: 56px;
	}
	.every label {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 12px;
	}
	.every-label {
		font-size: 14px;
		font-weight: 600;
	}
	.every select {
		height: 40px;
		padding: 0 12px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
		color: var(--ink);
		font-size: 14px;
		font-weight: 600;
	}
	.kinds {
		display: flex;
		flex-direction: column;
	}
	.kind {
		display: grid;
		grid-template-columns: 40px minmax(0, 1fr) auto;
		align-items: center;
		gap: 16px;
		padding: 12px 22px;
		border: 0;
		border-top: 1px solid var(--line);
		background: transparent;
		color: var(--ink);
		text-align: left;
	}
	.kinds h3 + .kind {
		border-top: 0;
	}
	.kind:hover:not(:disabled) {
		background: var(--sunken);
	}
	.kind:focus-visible {
		outline-offset: -2px;
	}
	.kind-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.set-up {
		display: inline-flex;
		align-items: center;
		height: 36px;
		padding: 0 15px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		font-size: 13.5px;
		font-weight: 650;
		white-space: nowrap;
	}
	.add-form {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.add-form h3 {
		font-size: 15px;
		font-weight: 650;
		letter-spacing: -0.005em;
		color: var(--ink);
	}
	.add-form textarea {
		font-size: 13px;
		resize: vertical;
	}
	.optional {
		font-weight: 400;
		color: var(--ink-3);
	}
	.check {
		display: flex;
		align-items: center;
		gap: 10px;
		min-height: 28px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.check input {
		width: 18px;
		height: 18px;
		margin: 0;
		accent-color: var(--moss);
	}
	.row-actions {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 10px;
	}
	.made {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 14px;
		border-radius: 14px;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.made-title {
		font-size: 14px;
		font-weight: 600;
	}
	.made .hint {
		color: var(--ink-2);
	}
	.made code {
		padding: 10px 12px;
		border-radius: 10px;
		background: var(--surface);
		color: var(--ink);
		font-family: var(--code);
		font-size: 12.5px;
		word-break: break-all;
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
		.every select {
			height: 44px;
		}
		.how-much h3,
		.kinds h3 {
			padding: 14px 16px 6px;
		}
		.target {
			padding: 14px 16px;
		}
		.target-line {
			grid-template-columns: 40px minmax(0, 1fr);
		}
		.actions {
			grid-column: 1 / -1;
			justify-content: flex-start;
		}
		.every {
			padding-left: 0;
		}
		.kind {
			grid-template-columns: 40px minmax(0, 1fr);
			padding: 12px 16px;
		}
		.set-up {
			grid-column: 2;
			justify-self: start;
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
