<script lang="ts">
	import Popover from './Popover.svelte';
	import type { State } from './types';
	import { fmtDur, plural } from './format';

	let { st }: { st: State | null } = $props();
	let open = $state(false);
	const mat = $derived(st?.profanity?.total ?? 0);
	const n = $derived(st?.segments ?? 0);
</script>

<p class="flex flex-wrap items-baseline gap-x-2 text-[13px] tabular-nums text-[#bcb6a6]">
	<span>речи <span class="text-[#f2ecdd]">{st ? fmtDur(st.totalSec) : '—'}</span></span>
	<span aria-hidden="true">·</span>
	<span>{st ? n : '—'} {plural(n, 'фраза', 'фразы', 'фраз')}</span>
	<span aria-hidden="true">·</span>
	{#if st && mat > 0}
		<Popover bind:open panelClass="w-[min(320px,calc(100vw-2rem))]">
			{#snippet trigger({ toggle })}
				<button onclick={toggle} aria-expanded={open} class="underline decoration-[#3a464f] decoration-dotted underline-offset-4 transition hover:text-[#f2ecdd] max-sm:inline-flex max-sm:min-h-10 max-sm:items-center max-sm:px-1">мат <span class="text-[#f2ecdd]">{mat}</span></button>
			{/snippet}
			{#snippet children()}
				<ul class="space-y-1 text-[12px]">
					{#each st.profanity?.classes ?? [] as c (c.key)}
						<li class="flex items-baseline justify-between gap-3" title="{c.label}: {c.examples}">
							<span class="text-[#bcb6a6]">{c.label}</span>
							<span class="font-mono tabular-nums text-[#f2ecdd]">{c.count}</span>
						</li>
					{/each}
				</ul>
				<div class="mt-3 border-t border-[#26313a] pt-2 text-[11px] text-[#a49e8e]">что сюда попадает</div>
				<ul class="mt-1.5 space-y-1.5 text-[11px] text-[#a49e8e]">
					{#each st.profanity?.legend ?? [] as c (c.key)}
						<li class="leading-snug"><span class="text-[#bcb6a6]">{c.label}</span> — {c.examples}</li>
					{/each}
				</ul>
			{/snippet}
		</Popover>
	{:else}
		<span>мат {st ? mat : '—'}</span>
	{/if}
</p>
