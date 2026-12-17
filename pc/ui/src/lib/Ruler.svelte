<script lang="ts">
	let { hours, nowHour = null, onpick }: { hours: number[]; nowHour?: number | null; onpick: (h: number) => void } = $props();
	const max = $derived(Math.max(...hours, 1));

	// A phone cannot give 24 bars a finger each, so it shows only the stretch of
	// the day that has speech (padded to at least eight hours). Desktop keeps all 24.
	const range = $derived.by(() => {
		let lo = hours.findIndex((s) => s > 0);
		if (lo < 0) return { lo: 0, hi: 23 };
		let hi = hours.length - 1;
		while (hi > lo && hours[hi] <= 0) hi--;
		if (nowHour != null) hi = Math.max(hi, Math.min(23, nowHour));
		while (hi - lo < 7) {
			if (lo > 0) lo--;
			if (hi - lo < 7 && hi < 23) hi++;
		}
		return { lo, hi };
	});
	const span = $derived(range.hi - range.lo + 1);
	const pad = (h: number) => String(h).padStart(2, '0');
</script>

<div role="group" aria-label="Линейка суток">
	<div class="flex h-11 items-end gap-[3px] sm:h-12 sm:gap-[2px]">
		{#each hours as s, h}
			<button
				onclick={() => onpick(h)}
				disabled={s <= 0}
				aria-label="{h}:00 — {Math.round(s / 60)} мин"
				title="{pad(h)}:00 — {Math.round(s / 60)} мин"
				class="group flex h-full min-w-0 flex-1 items-end rounded-[4px] disabled:cursor-default {h < range.lo || h > range.hi ? 'max-sm:hidden' : ''}"
			>
				<span
					class="w-full rounded-t-[3px] transition-colors {s > 0
						? h === nowHour
							? 'bg-ember'
							: 'bg-ember/55 group-hover:bg-ember group-focus-visible:bg-ember'
						: 'bg-line'}"
					style="height: {s > 0 ? Math.max(10, (s / max) * 100) : 5}%"
				></span>
			</button>
		{/each}
	</div>
	<div class="mt-1.5 flex gap-[3px] text-[11px] tabular-nums leading-none text-faint sm:gap-[2px]" aria-hidden="true">
		{#each hours as _, h}
			<span
				class="min-w-0 flex-1 text-center {h === nowHour ? 'text-ember' : ''} {h < range.lo || h > range.hi ? 'max-sm:hidden' : ''} {h % 3 && h !== nowHour
					? 'sm:invisible'
					: ''} {span > 12 && h % 2 ? 'max-sm:invisible' : ''}"
			>{h}</span>
		{/each}
	</div>
</div>
