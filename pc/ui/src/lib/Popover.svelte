<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		open = $bindable(false),
		trigger,
		children,
		align = 'left',
		panelClass = ''
	}: {
		open?: boolean;
		trigger: Snippet<[{ toggle: () => void; open: boolean }]>;
		children: Snippet<[{ close: () => void }]>;
		align?: 'left' | 'right';
		panelClass?: string;
	} = $props();

	let root: HTMLElement | undefined = $state();
	const toggle = () => (open = !open);
	const close = () => (open = false);

	$effect(() => {
		if (!open) return;
		const down = (e: PointerEvent) => {
			if (root && !root.contains(e.target as Node)) open = false;
		};
		const key = (e: KeyboardEvent) => {
			if (e.key === 'Escape') {
				e.stopPropagation();
				const inside = !!root && root.contains(document.activeElement);
				open = false;
				// the focused control inside the panel is about to disappear:
				// hand focus back to the trigger instead of dropping it to <body>
				if (inside) {
					queueMicrotask(() => root?.querySelector<HTMLElement>('button,[tabindex]')?.focus());
				}
			}
		};
		window.addEventListener('pointerdown', down);
		window.addEventListener('keydown', key, true);
		return () => {
			window.removeEventListener('pointerdown', down);
			window.removeEventListener('keydown', key, true);
		};
	});
</script>

<div class="relative" bind:this={root}>
	{@render trigger({ toggle, open })}
	{#if open}
		<div
			class="absolute top-full z-50 mt-2 border border-[#26313a] bg-[#0b0f13] p-3 max-sm:fixed max-sm:inset-x-3 max-sm:top-24 max-sm:mt-0 max-sm:w-auto max-sm:max-h-[70vh] max-sm:overflow-y-auto {align === 'right' ? 'right-0' : 'left-0'} {panelClass}"
		>
			{@render children({ close })}
		</div>
	{/if}
</div>
