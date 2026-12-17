<script lang="ts">
	import { inview } from './inview';
	import { splitHits } from './format';
	import { dayHash, fmtDay } from './route';
	import type { Hit } from './types';

	let {
		q,
		hits,
		total,
		status,
		onretry,
		onmore,
		onopen
	}: {
		q: string;
		hits: Hit[];
		total: number;
		status: 'idle' | 'loading' | 'ok' | 'error';
		onretry: () => void;
		onmore: () => void;
		onopen: () => void;
	} = $props();

	const groups = $derived.by(() => {
		const out: { date: string; rows: Hit[] }[] = [];
		for (const h of hits) {
			const g = out[out.length - 1];
			if (g && g.date === h.date) g.rows.push(h);
			else out.push({ date: h.date, rows: [h] });
		}
		return out;
	});
</script>

<section aria-label="Результаты поиска">
	{#if q.trim().length < 2}
		<p class="py-14 text-center text-[15px] leading-relaxed text-paper-2">Введите хотя бы два символа. Поиск идёт по всем дням.</p>
	{:else if status === 'error' && hits.length === 0}
		<div class="py-14 text-center">
			<p class="text-[15px] text-paper-2">Поиск не ответил.</p>
			<button onclick={onretry} class="btn btn-outline mt-3">Повторить</button>
		</div>
	{:else if status === 'loading' && hits.length === 0}
		<div aria-busy="true" aria-label="ищу…">
			<p class="pb-2 text-[13px] text-muted">ищу…</p>
			{#each [70, 46, 82, 55, 64] as w}
				<div class="flex items-center gap-4 py-3">
					<span class="skeleton h-3 w-14 shrink-0"></span>
					<span class="skeleton h-3" style="width: {w}%"></span>
				</div>
			{/each}
		</div>
	{:else if status === 'ok' && hits.length === 0}
		<p class="py-14 text-center text-[15px] leading-relaxed text-paper-2">По запросу «{q}» ничего не найдено. Поиск идёт по всем дням.</p>
	{:else}
		<p class="text-[13px] text-muted">
			<span class="font-medium text-paper">«{q}»</span> · показано <span class="tabular-nums">{hits.length}</span> из <span class="tabular-nums">{total}</span>
		</p>
		{#each groups as g (g.date + g.rows[0].t)}
			<h2 class="sticky top-[52px] z-10 mt-3 flex items-baseline gap-2 border-b border-line bg-night pb-1.5 pt-3 text-[14px] font-medium text-paper lg:top-0">
				{fmtDay(g.date)} <span class="text-[12px] font-normal tabular-nums text-faint">{g.date}</span>
				<span class="ml-auto text-[12px] font-normal tabular-nums text-faint">{g.rows.length}</span>
			</h2>
			<ul>
				{#each g.rows as h (h.date + h.t + h.text)}
					<li>
						<a
							href={dayHash(h.date, h.t, q.trim())}
							onclick={onopen}
							class="-mx-2 flex items-baseline gap-3 rounded-lg px-2 py-2.5 transition-colors hover:bg-surface sm:py-1.5"
						>
							<span class="w-[60px] shrink-0 text-[12px] tabular-nums text-muted sm:w-[66px]">{h.t}</span>
							<span class="min-w-0 max-w-[70ch] flex-1 text-[15px] leading-[1.55] text-paper">
								{#each splitHits(h.text, q) as part}{#if part.hit}<mark class="rounded-[3px] bg-ember/30 text-[#fff8ea] [box-decoration-break:clone]">{part.s}</mark>{:else}{part.s}{/if}{/each}
							</span>
						</a>
					</li>
				{/each}
			</ul>
		{/each}
		{#if hits.length < total}
			<div use:inview={{ fn: onmore, key: hits.length }} class="py-4 text-center text-[12px] text-muted">
				{#if status === 'error'}Не загрузилось. <button onclick={onmore} class="link">Повторить</button>{:else}загружаю…{/if}
			</div>
		{:else}
			<p class="py-5 text-center text-[12px] text-faint">это все совпадения</p>
		{/if}
	{/if}
</section>
