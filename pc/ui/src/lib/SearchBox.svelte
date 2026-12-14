<script lang="ts">
	import { Search } from 'lucide-svelte';

	let {
		value = $bindable(''),
		oninput,
		onsubmit,
		onescape
	}: { value?: string; oninput: (v: string) => void; onsubmit: (v: string) => void; onescape: () => void } = $props();
	let el: HTMLInputElement | undefined = $state();
	let focused = $state(false);

	export function focus() {
		el?.focus();
		el?.select();
	}
</script>

<div class="relative min-w-0 flex-1 sm:max-w-sm">
	<Search size={14} class="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[#a49e8e]" />
	<input
		bind:this={el}
		bind:value
		oninput={() => oninput(value)}
		onfocus={() => (focused = true)}
		onblur={() => (focused = false)}
		onkeydown={(e) => {
			if (e.key === 'Enter') onsubmit(value);
			else if (e.key === 'Escape') {
				el?.blur();
				onescape();
			}
		}}
		type="text"
		enterkeyhint="search"
		autocomplete="off"
		spellcheck="false"
		placeholder="поиск по дням"
		aria-label="Поиск по всем дням"
		class="h-10 w-full rounded-md border border-[#26313a] bg-transparent pl-8 pr-3 text-[13px] text-[#f2ecdd] placeholder:text-[#8a8576] focus:border-[#a9bb95] focus:outline-none sm:h-9 sm:pr-7"
	/>
	{#if !focused && !value}
		<kbd class="pointer-events-none absolute right-2 top-1/2 hidden -translate-y-1/2 rounded border border-[#26313a] px-1.5 font-mono text-[10px] text-[#a49e8e] sm:block">/</kbd>
	{/if}
</div>
