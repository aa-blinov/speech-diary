<script lang="ts">
	import { untrack } from 'svelte';
	import { ChevronLeft, ChevronRight } from 'lucide-svelte';

	let { day, today, onpick }: { day: string; today: string; onpick: (d: string) => void } = $props();

	const MONTHS = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь'];
	let ym = $state(untrack(() => day.slice(0, 7)));
	let minutes = $state<Record<string, number>>({});
	let failed = $state(false);

	const y = $derived(+ym.slice(0, 4));
	const m = $derived(+ym.slice(5, 7));
	const lead = $derived((new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7);
	const count = $derived(new Date(Date.UTC(y, m, 0)).getUTCDate());
	const maxMin = $derived(Math.max(30, ...Object.values(minutes)));

	function shift(n: number) {
		const d = new Date(Date.UTC(y, m - 1 + n, 1));
		ym = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
	}

	$effect(() => {
		const month = ym;
		let stale = false;
		failed = false;
		fetch('/api/days?month=' + month)
			.then((r) => r.json())
			.then((d) => {
				if (!stale) minutes = d.days ?? {};
			})
			.catch(() => {
				if (!stale) {
					minutes = {};
					failed = true;
				}
			});
		return () => (stale = true);
	});

	const iso = (d: number) => `${ym}-${String(d).padStart(2, '0')}`;
</script>

<div class="w-full sm:w-[280px]">
	<div class="mb-2 flex items-center justify-between">
		<button onclick={() => shift(-1)} aria-label="Предыдущий месяц" class="icon-btn"><ChevronLeft size={17} aria-hidden="true" /></button>
		<span class="text-[14px] font-medium text-paper">{MONTHS[m - 1]} {y}</span>
		<button onclick={() => shift(1)} aria-label="Следующий месяц" class="icon-btn"><ChevronRight size={17} aria-hidden="true" /></button>
	</div>
	<div class="grid grid-cols-7 text-center text-[11px] text-faint">
		{#each ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'] as w}<span class="pb-1.5">{w}</span>{/each}
	</div>
	<div class="grid grid-cols-7 gap-0.5">
		{#each Array(lead) as _}<span></span>{/each}
		{#each Array(count) as _, i}
			{@const d = iso(i + 1)}
			{@const min = minutes[d] ?? 0}
			<button
				onclick={() => onpick(d)}
				disabled={d > today}
				title={min ? `${min} мин речи` : ''}
				aria-current={d === day ? 'date' : undefined}
				class="flex h-11 flex-col items-center justify-between rounded-lg pb-1 pt-1.5 text-[13px] tabular-nums transition-colors disabled:pointer-events-none disabled:text-[#3a464f] sm:h-10 {d === day
					? 'bg-ember/15 font-medium text-paper ring-1 ring-inset ring-ember/70'
					: d === today
						? 'text-paper ring-1 ring-inset ring-line hover:bg-raised'
						: 'text-paper-2 hover:bg-raised'}"
			>
				<span>{i + 1}</span>
				<span class="w-3.5 rounded-full {min ? 'bg-sage' : ''}" style="height: {min ? Math.max(2, Math.round((min / maxMin) * 10)) : 0}px"></span>
			</button>
		{/each}
	</div>
	<div class="mt-3 flex items-center justify-between gap-3 border-t border-line-soft pt-2.5">
		<span class="flex items-center gap-1.5 text-[11px] text-faint"><span class="h-2 w-3.5 rounded-full bg-sage"></span> минуты речи за день</span>
		<button onclick={() => onpick(today)} class="btn btn-sm btn-ghost">сегодня</button>
	</div>
	{#if failed}<p class="mt-2 text-[12px] text-rose">Минуты речи не загрузились</p>{/if}
</div>
