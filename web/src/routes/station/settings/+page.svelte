<script lang="ts">
	/**
	 * Settings, all of them: one row for each page, saying what is set there now. It is where the
	 * trail's "Settings" leads, and how a phone (with no list down the side) goes from one page to
	 * another.
	 */
	import { onMount } from 'svelte';
	import SettingsList from '$components/SettingsList.svelte';
	import { api, type AdminSettings } from '$lib/api';
	import { auth } from '$lib/auth.svelte';

	let settings = $state<AdminSettings | null>(null);
	let access = $state<{ people: number; links: number } | null>(null);
	let targets = $state<{ name: string; kind: string; enabled: boolean }[] | null>(null);

	onMount(() => {
		if (!auth.can('admin')) return;
		// Each line fills in as its answer arrives; one that never does says what its page is for.
		api
			.adminSettings()
			.then((s) => (settings = s))
			.catch(() => {});
		Promise.all([api.people(), api.shareLinks()])
			.then(([p, l]) => (access = { people: p.items.filter((x) => !x.disabled).length, links: l.items.length }))
			.catch(() => {});
		api
			.notifyTargets()
			.then((t) => (targets = t.items.filter((x) => x.kind !== 'push' || t.devices).map((x) => ({ name: x.kind === 'push' ? 'pop-ups' : x.name, kind: x.kind, enabled: x.enabled }))))
			.catch(() => {});
	});
</script>

<svelte:head><title>Settings · Station · Wrennie</title></svelte:head>

<section class="card list-card" aria-label="Settings">
	<SettingsList {settings} {access} {targets} />
</section>

<style>
	.list-card {
		overflow: hidden;
		padding: 8px 0 4px;
	}
</style>
