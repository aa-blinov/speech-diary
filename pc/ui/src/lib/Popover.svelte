<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		open = $bindable(false),
		trigger,
		children,
		align = 'left',
		panelClass = '',
		rootClass = ''
	}: {
		open?: boolean;
		trigger: Snippet<[{ toggle: () => void; open: boolean }]>;
		children: Snippet<[{ close: () => void }]>;
		align?: 'left' | 'right';
		panelClass?: string;
		rootClass?: string;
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

<div class="relative {rootClass}" bind:this={root}>
	{@render trigger({ toggle, open })}
	{#if open}
		<!-- phone: a bottom sheet over a scrim; desktop: a panel under the trigger -->
		<div class="anim-fade fixed inset-0 z-40 bg-black/60 sm:hidden" role="presentation" onclick={close}></div>
		<div
			class="anim-pop z-50 border border-line bg-surface p-4 shadow-[0_18px_44px_-12px_rgba(0,0,0,0.75)] max-sm:fixed max-sm:inset-x-0 max-sm:bottom-0 max-sm:max-h-[78dvh] max-sm:w-auto max-sm:overflow-y-auto max-sm:overscroll-contain max-sm:rounded-t-2xl max-sm:border-x-0 max-sm:border-b-0 max-sm:pb-[max(1rem,env(safe-area-inset-bottom))] sm:absolute sm:top-full sm:mt-2 sm:rounded-xl sm:p-3.5 {align === 'right' ? 'sm:right-0' : 'sm:left-0'} {panelClass}"
		>
			<div class="mx-auto mb-3 h-1 w-9 rounded-full bg-line sm:hidden" aria-hidden="true"></div>
			{@render children({ close })}
		</div>
	{/if}
</div>
