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

<div class="w-[262px]">
	<div class="mb-2 flex items-center justify-between text-[13px]">
		<button onclick={() => shift(-1)} aria-label="Предыдущий месяц" class="grid size-8 place-items-center text-[#bcb6a6] hover:text-[#f2ecdd]"><ChevronLeft size={16} /></button>
		<span class="text-[#f2ecdd]">{MONTHS[m - 1]} {y}</span>
		<button onclick={() => shift(1)} aria-label="Следующий месяц" class="grid size-8 place-items-center text-[#bcb6a6] hover:text-[#f2ecdd]"><ChevronRight size={16} /></button>
	</div>
	<div class="grid grid-cols-7 text-center text-[10px] text-[#a49e8e]">
		{#each ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'] as w}<span class="pb-1">{w}</span>{/each}
	</div>
	<div class="grid grid-cols-7 border-t border-[#26313a]">
		{#each Array(lead) as _}<span></span>{/each}
		{#each Array(count) as _, i}
			{@const d = iso(i + 1)}
			{@const min = minutes[d] ?? 0}
			<button
				onclick={() => onpick(d)}
				disabled={d > today}
				title={min ? `${min} мин речи` : ''}
				aria-current={d === day ? 'date' : undefined}
				class="flex h-10 flex-col items-center justify-between pb-0.5 pt-1 text-[12px] tabular-nums transition disabled:text-[#3a464f] {d === day
					? 'text-[#f2ecdd] shadow-[inset_0_0_0_1px_#e2674c]'
					: d === today
						? 'text-[#f2ecdd] hover:bg-[#0d1216]'
						: 'text-[#bcb6a6] hover:bg-[#0d1216]'}"
			>
				<span>{i + 1}</span>
				<span class="w-3 rounded-t-[1px] {min ? 'bg-[#a9bb95]' : ''}" style="height: {min ? Math.max(2, Math.round((min / maxMin) * 12)) : 0}px"></span>
			</button>
		{/each}
	</div>
	{#if failed}<p class="mt-2 text-[11px] text-[#e0a08a]">Минуты речи не загрузились</p>{/if}
	<button onclick={() => onpick(today)} class="mt-2 text-[12px] text-[#bcb6a6] hover:text-[#f2ecdd]">сегодня</button>
</div>
