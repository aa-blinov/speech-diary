<script lang="ts">
	import { flushSync } from 'svelte';
	import { ArrowLeft, Search, X } from 'lucide-svelte';

	let {
		value = $bindable(''),
		active = $bindable(false),
		pinned = false,
		oninput,
		onsubmit,
		onescape
	}: {
		value?: string;
		/** phone only: the field has taken over the header row */
		active?: boolean;
		/** the search view is open, so the field must stay visible */
		pinned?: boolean;
		oninput: (v: string) => void;
		onsubmit: (v: string) => void;
		onescape: () => void;
	} = $props();
	let el: HTMLInputElement | undefined = $state();
	let focused = $state(false);
	let expanded = $state(false);

	$effect(() => {
		active = pinned || expanded;
	});
	// leaving the search view (a result was opened) folds the field back into its icon
	$effect(() => {
		if (!pinned && document.activeElement !== el) expanded = false;
	});

	export function focus() {
		// the field is display:none on a phone until expanded; render it first so
		// focus() still happens inside the tap and the keyboard opens
		flushSync(() => (expanded = true));
		el?.focus();
		el?.select();
	}

	function back() {
		expanded = false;
		el?.blur();
		if (pinned) onescape();
	}

	function clear() {
		value = '';
		oninput(value);
		el?.focus();
	}
</script>

<button type="button" onclick={focus} aria-label="Поиск по всем дням" class="icon-btn relative sm:hidden {pinned || expanded ? 'hidden' : ''}">
	<Search size={18} aria-hidden="true" />
	{#if value}<span class="absolute right-2 top-2.5 size-1.5 rounded-full bg-ember" aria-hidden="true"></span>{/if}
</button>

<div class="min-w-0 flex-1 items-center gap-1 sm:flex sm:max-w-md {pinned || expanded ? 'flex' : 'max-sm:hidden'}">
	<button type="button" onmousedown={(e) => e.preventDefault()} onclick={back} aria-label="Закрыть поиск" class="icon-btn -ml-1 sm:hidden">
		<ArrowLeft size={18} aria-hidden="true" />
	</button>
	<div class="relative min-w-0 flex-1">
		<Search size={15} class="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" aria-hidden="true" />
		<input
			bind:this={el}
			bind:value
			oninput={() => oninput(value)}
			onfocus={() => (focused = true)}
			onblur={() => {
				focused = false;
				if (!pinned) expanded = false;
			}}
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
			class="field min-h-10 rounded-xl bg-surface pl-9 pr-9 sm:min-h-9"
		/>
		{#if value}
			<button
				type="button"
				onmousedown={(e) => e.preventDefault()}
				onclick={clear}
				aria-label="Очистить поиск"
				class="absolute right-1 top-1/2 grid size-8 -translate-y-1/2 place-items-center rounded-lg text-muted transition-colors hover:text-paper"
			>
				<X size={15} aria-hidden="true" />
			</button>
		{:else if !focused}
			<kbd class="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded-md border border-line px-1.5 font-mono text-[11px] leading-5 text-faint sm:block">/</kbd>
		{/if}
	</div>
</div>
