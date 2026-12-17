<script lang="ts">
	import Popover from './Popover.svelte';
	import type { State } from './types';
	import { fmtDur, plural } from './format';

	let { st }: { st: State | null } = $props();
	let open = $state(false);
	const mat = $derived(st?.profanity?.total ?? 0);
	const n = $derived(st?.segments ?? 0);
</script>

<p class="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 text-[13px] tabular-nums text-muted">
	<span>речи <span class="font-medium text-paper">{st ? fmtDur(st.totalSec) : '—'}</span></span>
	<span class="text-line" aria-hidden="true">·</span>
	<span><span class="font-medium text-paper">{st ? n : '—'}</span> {plural(n, 'фраза', 'фразы', 'фраз')}</span>
	<span class="text-line" aria-hidden="true">·</span>
	{#if st && mat > 0}
		<Popover bind:open panelClass="sm:w-[320px]">
			{#snippet trigger({ toggle })}
				<button
					onclick={toggle}
					aria-expanded={open}
					class="rounded underline decoration-[#46535f] decoration-dotted underline-offset-4 transition-colors hover:text-paper max-sm:-my-2.5 max-sm:py-2.5"
				>мат <span class="font-medium text-paper">{mat}</span></button>
			{/snippet}
			{#snippet children()}
				<ul class="space-y-1.5 text-[13px]">
					{#each st.profanity?.classes ?? [] as c (c.key)}
						<li class="flex items-baseline justify-between gap-3" title="{c.label}: {c.examples}">
							<span class="text-paper-2">{c.label}</span>
							<span class="font-medium tabular-nums text-paper">{c.count}</span>
						</li>
					{/each}
				</ul>
				<div class="mt-3 border-t border-line-soft pt-3 text-[12px] font-medium text-muted">что сюда попадает</div>
				<ul class="mt-1.5 space-y-1.5 text-[12px] text-muted">
					{#each st.profanity?.legend ?? [] as c (c.key)}
						<li class="leading-snug"><span class="text-paper-2">{c.label}</span> — {c.examples}</li>
					{/each}
				</ul>
			{/snippet}
		</Popover>
	{:else}
		<span>мат {st ? mat : '—'}</span>
	{/if}
</p>
