<script lang="ts">
	import { ChevronLeft, ChevronRight } from 'lucide-svelte';
	import Popover from './Popover.svelte';
	import Calendar from './Calendar.svelte';
	import { addDays, fmtDay } from './route';

	let { day, today, onpick }: { day: string; today: string; onpick: (d: string) => void } = $props();
	let open = $state(false);
	const isToday = $derived(day === today);

	function pick(d: string, close: () => void) {
		close();
		onpick(d);
	}
</script>

<div class="flex shrink-0 items-center">
	<button onclick={() => onpick(addDays(day, -1))} aria-label="Предыдущий день" class="grid size-9 place-items-center text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:size-10"><ChevronLeft size={18} /></button>
	<Popover bind:open>
		{#snippet trigger({ toggle })}
			<button onclick={toggle} aria-expanded={open} aria-label="Выбрать день" class="h-9 whitespace-nowrap px-1 text-[14px] tabular-nums text-[#f2ecdd] transition hover:text-white max-sm:h-10">
				{fmtDay(day)}
			</button>
		{/snippet}
		{#snippet children({ close })}
			<Calendar {day} {today} onpick={(d) => pick(d, close)} />
		{/snippet}
	</Popover>
	<button onclick={() => onpick(addDays(day, 1))} disabled={day >= today} aria-label="Следующий день" class="grid size-9 place-items-center text-[#bcb6a6] transition hover:text-[#f2ecdd] disabled:opacity-30 max-sm:size-10"><ChevronRight size={18} /></button>
	{#if !isToday}
		<button onclick={() => onpick(today)} class="ml-1 hidden h-9 px-2 text-[12px] text-[#e2674c] transition hover:text-[#f08b73] sm:block">сегодня</button>
	{/if}
</div>
