<script lang="ts" module>
	import type { IconName } from './Icon.svelte';

	export type SettingsKey = 'station' | 'listening' | 'detection' | 'notifications' | 'recordings' | 'appearance' | 'people' | 'backups' | 'account' | 'advanced';

	/**
	 * The pages of Settings, in the one order they are listed everywhere (the Station page, the list
	 * down the side of a settings page, the trail above it): what each is called and what it is for.
	 */
	export const SETTINGS_PAGES: { key: SettingsKey; href: string; label: string; icon: IconName; admin: boolean; lede: string }[] = [
		{ key: 'station', href: '/station/settings/station', label: 'Station', icon: 'place', admin: true, lede: 'The station’s name and place, its web address, the weather it keeps and what it adds to Today.' },
		{ key: 'listening', href: '/station/settings/listening', label: 'Listening', icon: 'mic', admin: true, lede: 'The microphones and streams the station listens to, and who may hear them live.' },
		{ key: 'detection', href: '/station/settings/detection', label: 'Detection', icon: 'settings', admin: true, lede: 'How sure the station must be before it counts a bird, and which birds it listens for.' },
		{ key: 'notifications', href: '/station/settings/notifications', label: 'Notifications', icon: 'bell', admin: true, lede: 'Wrennie speaks up only when something is worth your attention.' },
		{ key: 'recordings', href: '/station/settings/recordings', label: 'Recordings & photos', icon: 'headphones', admin: true, lede: 'What is kept of each recording and for how long, and where birds’ photos come from.' },
		{ key: 'appearance', href: '/station/settings/appearance', label: 'Appearance & units', icon: 'sun', admin: true, lede: 'How Wrennie looks and reads for everyone who uses this station.' },
		{ key: 'people', href: '/station/settings/people', label: 'People & sharing', icon: 'users', admin: true, lede: 'Who can sign in and what each can do, with links for visitors and tokens for other programs.' },
		{ key: 'backups', href: '/station/settings/backups', label: 'Backups', icon: 'storage', admin: true, lede: 'Copies of what the station has heard and how it is set up, to keep and to put back.' },
		{ key: 'account', href: '/station/settings/account', label: 'Your account', icon: 'user', admin: false, lede: 'Your own corner: how Wrennie looks and sounds for you, your password, and where you’re signed in.' },
		{ key: 'advanced', href: '/station/settings/advanced', label: 'Advanced', icon: 'cpu', admin: true, lede: 'The fine detail of how the station listens. The defaults suit almost every station.' }
	];

	/** A time zone as people say it ("Central time"), or its own name where the browser has no words for it. */
	function zoneWords(tz: string): string {
		try {
			const parts = new Intl.DateTimeFormat('en-US', { timeZone: tz, timeZoneName: 'longGeneric' as 'long' }).formatToParts(Date.now());
			const name = parts.find((p) => p.type === 'timeZoneName')?.value;
			if (name && !name.startsWith('GMT')) return name.replace(/ Time$/, ' time');
		} catch {
			/* an older browser: the zone's own name will do */
		}
		return tz.replace(/_/g, ' ');
	}
</script>

<script lang="ts">
	/**
	 * Settings as a list that shows its values: one row for each settings page, with what is set
	 * there now, so a station's setup can be read without opening anything. A value comes from what
	 * the station already says of its settings; a page with nothing to sum up says what it holds.
	 */
	import Icon from './Icon.svelte';
	import type { AdminSettings } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { clockTime, fixed, plural } from '$lib/format';

	let {
		settings,
		access = null,
		targets = null
	}: {
		/** Everything set on the station (only its admins are told). */
		settings: AdminSettings | null;
		/** How many people can sign in, and how many share links work. */
		access?: { people: number; links: number } | null;
		/** Where alerts go. */
		targets?: { name: string; kind: string; enabled: boolean }[] | null;
	} = $props();

	// (Someone visiting with a share link, or not signed in at all, has no account to look after.)
	const shown = $derived(SETTINGS_PAGES.filter((p) => (p.admin ? auth.can('admin') : !auth.guest && auth.can('viewer'))));

	const values = $derived.by((): Partial<Record<SettingsKey, string>> => {
		const out: Partial<Record<SettingsKey, string>> = {};
		if (auth.me?.user?.name) out.account = `Signed in as ${auth.me.user.name}`;
		const s = settings;
		if (!s) return out;

		out.station = `${s.station_name} · ${zoneWords(s.location.timezone)}${s.location.latitude === null ? ' · no place set yet' : ''}`;

		// With none set up, the station listens to its computer's default microphone.
		const on = s.sources.filter((x) => x.enabled);
		const heard = !s.sources.length
			? 'The default microphone'
			: !on.length
				? 'Every microphone and stream is turned off'
				: on.length <= 2
					? on.map((x) => x.name).join(' and ')
					: `${on.length} microphones and streams`;
		out.listening = (on.length || !s.sources.length) && s.live_audio ? `${heard} · can be heard live` : heard;

		out.detection = `Counts a bird that scores ${fixed(s.detection.min_conf, 2)} or more${s.detection.aside_under > 0 ? ' · unlikely birds set aside' : ''}`;

		if (targets) {
			const to = targets.filter((t) => t.enabled).map((t) => t.name);
			out.notifications = !to.length ? 'Alerts go nowhere yet' : `Alerts go to ${to.length <= 2 ? to.join(' and ') : `${to[0]} and ${to.length - 1} more`}`;
		}

		out.recordings = s.storage.tidy
			? `Everything for ${s.storage.keep_all_days} days, then the best ${s.storage.keep_best} of each bird`
			: 'Every recording is kept';

		const a = s.appearance;
		const look = [
			a.theme === 'light' ? 'Always light' : a.theme === 'dark' ? 'Always dark' : null,
			a.clock ? `${a.clock}-hour clock` : null,
			a.temperature === 'f' ? '°F' : a.temperature === 'c' ? '°C' : null
		].filter(Boolean);
		out.appearance = look.length ? look.join(' · ') : 'Follows each person’s own device';

		if (access) out.people = `${plural(access.people, 'person', 'people')} can sign in${access.links ? ` · ${plural(access.links, 'share link')}` : ''}`;

		out.backups = `Every night at ${clockTime(3 * 60 + 15)}${s.storage.backup_secrets ? ' · with passwords' : ''}`;
		return out;
	});
</script>

<div class="kv list">
	{#each shown as p (p.key)}
		<a href={p.href}>
			<span class="icon-tile" aria-hidden="true"><Icon name={p.icon} size={20} /></span>
			<span class="name">{p.label}</span>
			<span class="value">{values[p.key] ?? p.lede}</span>
			<span class="chev" aria-hidden="true"><Icon name="chevRight" size={16} /></span>
		</a>
	{/each}
</div>
{#if !auth.can('admin')}
	<p class="only">Only the station’s admins can change how it listens. Here you can look after your own account.</p>
{/if}

<style>
	.list {
		container-type: inline-size;
	}
	/* Each row runs the width of its card, so the hairlines between them do too. */
	.list > a {
		display: grid;
		grid-template-columns: 40px minmax(0, 172px) minmax(0, 1fr) 16px;
		gap: 16px;
		padding: 12px 22px;
		color: var(--ink);
		transition: background-color 0.16s ease;
	}
	.list > a:first-child {
		padding-top: 12px;
	}
	.list > a:last-child {
		padding-bottom: 14px;
	}
	.list > a:hover {
		background: color-mix(in oklab, var(--sunken) 55%, transparent);
	}
	.list > a:focus-visible {
		outline-offset: -3px;
		border-radius: 14px;
	}
	.name {
		font-size: 15px;
		font-weight: 650;
		letter-spacing: -0.005em;
	}
	.value {
		font-size: 14.5px;
		color: var(--ink-2);
	}
	.chev {
		display: grid;
		color: var(--ink-3);
	}
	.only {
		padding: 14px 22px 18px;
		border-top: 1px solid var(--line);
		font-size: 13.5px;
		color: var(--ink-3);
	}
	/* Where there isn't room for a name and its value side by side, the value goes under the name. */
	@container (max-width: 520px) {
		.list > a {
			grid-template-columns: 40px minmax(0, 1fr) 16px;
			gap: 0 14px;
			padding-left: 16px;
			padding-right: 16px;
		}
		.list .icon-tile {
			grid-row: span 2;
		}
		.name {
			grid-column: 2;
			align-self: end;
		}
		.value {
			grid-column: 2;
			grid-row: 2;
			align-self: start;
			font-size: 13.5px;
		}
		.chev {
			grid-column: 3;
			grid-row: 1 / span 2;
		}
	}
</style>
