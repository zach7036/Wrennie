<script lang="ts">
	/**
	 * The tabs along the foot of a phone: the four places people go most, and "More" for the rest
	 * (Insights, Review, the station and your own account), with a gold count on it while Review
	 * has something waiting.
	 */
	import { page } from '$app/state';
	import { auth } from '$lib/auth.svelte';
	import { station } from '$lib/station.svelte';
	import Icon, { type IconName } from './Icon.svelte';
	import LiveGlyph from './LiveGlyph.svelte';

	const tabs: { href: string; label: string; icon: IconName }[] = [
		{ href: '/', label: 'Today', icon: 'home' },
		{ href: '/journal', label: 'Journal', icon: 'calendar' },
		{ href: '/live', label: 'Live', icon: 'live' },
		{ href: '/birds', label: 'Birds', icon: 'birds' },
		{ href: '/more', label: 'More', icon: 'more' }
	];
	const REST = ['/more', '/insights', '/review', '/station', '/recordings'];
	const active = (href: string) =>
		href === '/' ? page.url.pathname === '/' : href === '/more' ? REST.some((p) => page.url.pathname.startsWith(p)) : page.url.pathname.startsWith(href);
	const waiting = $derived(auth.can('member') ? station.waiting : 0);
</script>

<nav aria-label="Main">
	{#each tabs as t (t.href)}
		<a href={t.href} class:active={active(t.href)} aria-current={active(t.href) ? 'page' : undefined}>
			{#if t.href === '/live'}<LiveGlyph size={22} />{:else}<Icon name={t.icon} size={22} />{/if}
			<span>{t.label}</span>
			{#if t.href === '/more' && waiting > 0}
				<span class="badge mono" aria-label="{waiting} to check in Review">{waiting}</span>
			{/if}
		</a>
	{/each}
</nav>

<style>
	nav {
		position: fixed;
		left: 0;
		right: 0;
		bottom: 0;
		z-index: 20;
		display: grid;
		grid-template-columns: repeat(5, minmax(0, 1fr));
		gap: 2px;
		padding: 6px 8px calc(8px + env(safe-area-inset-bottom));
		background: color-mix(in oklab, var(--surface) 94%, transparent);
		border-top: 1px solid var(--line);
		backdrop-filter: blur(14px);
		-webkit-backdrop-filter: blur(14px);
	}
	a {
		position: relative;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 3px;
		min-height: 52px;
		border-radius: 12px;
		/* (The bar is a little see-through. Its words are dark enough to read whatever is behind it.) */
		color: var(--ink-2);
		font-size: 11.5px;
		font-weight: 600;
	}
	a.active {
		color: var(--moss-ink);
	}
	.badge {
		position: absolute;
		/* Clear of the icon it counts for, up and to its right. */
		top: 1px;
		left: 50%;
		margin-left: 11px;
		min-width: 18px;
		height: 18px;
		padding: 0 5px;
		border-radius: 999px;
		display: grid;
		place-items: center;
		font-size: 10.5px;
		font-weight: 700;
		background: var(--gold);
		color: var(--on-gold);
	}
</style>
