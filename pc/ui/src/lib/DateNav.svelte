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

<div class="flex min-w-0 items-center gap-1.5 sm:shrink-0">
	<!-- one stepper: ‹ date › reads as a single control -->
	<div class="flex h-10 min-w-0 items-stretch rounded-xl border border-line bg-surface sm:h-9">
		<button
			onclick={() => onpick(addDays(day, -1))}
			aria-label="Предыдущий день"
			class="grid w-8 shrink-0 place-items-center rounded-l-[11px] text-muted transition-colors hover:bg-raised hover:text-paper"
		>
			<ChevronLeft size={17} aria-hidden="true" />
		</button>
		<Popover bind:open rootClass="flex min-w-0">
			{#snippet trigger({ toggle })}
				<button
					onclick={toggle}
					aria-expanded={open}
					aria-label="Выбрать день"
					title="Выбрать день"
					class="min-w-0 truncate whitespace-nowrap border-x border-line px-2 text-[14px] font-medium tabular-nums text-paper transition-colors hover:bg-raised sm:px-3"
				>
					{fmtDay(day)}
				</button>
			{/snippet}
			{#snippet children({ close })}
				<Calendar {day} {today} onpick={(d) => pick(d, close)} />
			{/snippet}
		</Popover>
		<button
			onclick={() => onpick(addDays(day, 1))}
			disabled={day >= today}
			aria-label="Следующий день"
			class="grid w-8 shrink-0 place-items-center rounded-r-[11px] text-muted transition-colors hover:bg-raised hover:text-paper disabled:pointer-events-none disabled:opacity-30"
		>
			<ChevronRight size={17} aria-hidden="true" />
		</button>
	</div>
	{#if !isToday}
		<button onclick={() => onpick(today)} class="btn btn-sm hidden text-ember hover:bg-ember/10 sm:inline-flex">сегодня</button>
	{/if}
</div>
