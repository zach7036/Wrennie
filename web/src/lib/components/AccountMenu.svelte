<script lang="ts">
	/**
	 * Who is signed in, as a round button with their initial: it opens their own corner of the app
	 * (how it looks for them, their account, signing out), so none of that takes room in the menu.
	 */
	import { goto } from '$app/navigation';
	import { auth } from '$lib/auth.svelte';
	import { dismissable } from '$lib/dismiss';
	import { prefs, type ThemeMode } from '$lib/prefs.svelte';
	import Icon, { type IconName } from './Icon.svelte';

	let open = $state(false);

	const modes: { mode: ThemeMode; label: string; icon: IconName }[] = [
		{ mode: 'auto', label: 'Automatic', icon: 'auto' },
		{ mode: 'light', label: 'Light', icon: 'sun' },
		{ mode: 'dark', label: 'Dark', icon: 'moon' }
	];
	const roleText = $derived(
		auth.guest ? 'Visiting with a link' : auth.me?.role === 'admin' ? 'Runs the station' : auth.me?.role === 'member' ? 'Can review' : 'Can look'
	);
	const initial = $derived((auth.name.trim()[0] ?? '').toUpperCase());

	async function signOut() {
		open = false;
		await auth.logout();
		await goto('/login', { replaceState: true });
	}
</script>

<div class="account" use:dismissable={() => (open = false)}>
	<button class="avatar" type="button" onclick={() => (open = !open)} aria-expanded={open} aria-controls="account-menu" aria-label="You: {auth.name || 'your account'}">
		{#if initial && !auth.guest}<span aria-hidden="true">{initial}</span>{:else}<Icon name="user" size={18} />{/if}
	</button>
	{#if open}
		<div class="menu" id="account-menu" role="group" aria-label="You">
			<div class="who">
				<span class="who-name">{auth.name}</span>
				<span class="who-role">{roleText}</span>
			</div>
			<div class="look">
				<span class="look-label" id="look-label">Appearance</span>
				<div class="seg" role="group" aria-labelledby="look-label">
					{#each modes as m (m.mode)}
						<button type="button" class:on={prefs.theme === m.mode} aria-pressed={prefs.theme === m.mode} onclick={() => prefs.choose('theme', m.mode)}>
							<Icon name={m.icon} size={15} />{m.label}
						</button>
					{/each}
				</div>
			</div>
			{#if !auth.guest && auth.can('viewer')}
				<a class="item" href="/station/settings/account" onclick={() => (open = false)}><Icon name="user" size={18} />Your account</a>
			{/if}
			<button class="item" type="button" onclick={signOut}><Icon name="signOut" size={18} />{auth.guest ? 'Leave' : 'Sign out'}</button>
		</div>
	{/if}
</div>

<style>
	.account {
		position: relative;
	}
	.avatar {
		display: grid;
		place-items: center;
		width: 44px;
		height: 44px;
		padding: 0;
		border: 0;
		border-radius: 50%;
		background: var(--primary);
		color: var(--on-primary);
		font-size: 15px;
		font-weight: 700;
	}
	.menu {
		position: absolute;
		top: calc(100% + 10px);
		right: 0;
		z-index: 40;
		display: flex;
		flex-direction: column;
		gap: 4px;
		width: min(320px, calc(100vw - 24px));
		padding: 8px;
		border: 1px solid var(--line);
		border-radius: 20px;
		background: var(--surface);
		box-shadow: var(--shadow-lg);
	}
	.who {
		display: flex;
		flex-direction: column;
		padding: 10px 12px 8px;
	}
	.who-name {
		font-size: 15px;
		font-weight: 700;
		letter-spacing: -0.01em;
		overflow-wrap: anywhere;
	}
	.who-role {
		font-size: 13px;
		color: var(--ink-3);
	}
	.look {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 8px 12px 12px;
		border-bottom: 1px solid var(--line);
	}
	.look-label {
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.look .seg {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
	}
	.look .seg button {
		justify-content: center;
		padding: 0 6px;
		font-size: 13px;
	}
	.item {
		display: flex;
		align-items: center;
		gap: 12px;
		height: 44px;
		padding: 0 12px;
		border: 0;
		border-radius: 12px;
		background: transparent;
		color: var(--ink);
		font-size: 14.5px;
		font-weight: 550;
		text-align: left;
	}
	.item:hover {
		background: var(--sunken);
		color: var(--ink);
	}
	@media (max-width: 1023px) {
		.avatar {
			width: 40px;
			height: 40px;
		}
	}
</style>
