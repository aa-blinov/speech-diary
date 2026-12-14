<script lang="ts">
	let { hours, nowHour = null, onpick }: { hours: number[]; nowHour?: number | null; onpick: (h: number) => void } = $props();
	const max = $derived(Math.max(...hours, 1));
</script>

<div class="max-sm:-mx-4 max-sm:overflow-x-auto max-sm:px-4">
	<div class="max-sm:min-w-[1000px] sm:min-w-0">
		<div class="flex h-10 items-end gap-[2px]" role="group" aria-label="Линейка суток">
			{#each hours as s, h}
				<button
					onclick={() => onpick(h)}
					disabled={s <= 0}
					aria-label="{h}:00 — {Math.round(s / 60)} мин"
					title="{String(h).padStart(2, '0')}:00 — {Math.round(s / 60)} мин"
					class="group flex h-full flex-1 items-end disabled:cursor-default max-sm:min-w-10"
				>
					<span
						class="w-full rounded-t-[1px] transition-colors {s > 0 ? (h === nowHour ? 'bg-[#e2674c]' : 'bg-[#e2674c]/70 group-hover:bg-[#e2674c]') : 'bg-[#1e272f]'}"
						style="height: {s > 0 ? Math.max(8, (s / max) * 100) : 4}%"
					></span>
				</button>
			{/each}
		</div>
		<div class="mt-1 flex justify-between font-mono text-[9px] tabular-nums text-[#a49e8e]">
			<span>0</span><span>3</span><span>6</span><span>9</span><span>12</span><span>15</span><span>18</span><span>21</span><span>24</span>
		</div>
	</div>
</div>
