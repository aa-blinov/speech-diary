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
		<p class="py-10 text-center text-[13px] text-[#bcb6a6]">Введите хотя бы два символа. Поиск идёт по всем дням.</p>
	{:else if status === 'error' && hits.length === 0}
		<p class="py-10 text-center text-[13px] text-[#bcb6a6]">Поиск не ответил. <button onclick={onretry} class="text-[#e2674c] underline underline-offset-4">Повторить</button></p>
	{:else if status === 'loading' && hits.length === 0}
		<p class="py-10 text-center text-[13px] text-[#a49e8e]">ищу…</p>
	{:else if status === 'ok' && hits.length === 0}
		<p class="py-10 text-center text-[13px] text-[#bcb6a6]">По запросу «{q}» ничего не найдено. Поиск идёт по всем дням.</p>
	{:else}
		<div class="border-b border-[#26313a] pb-2 text-[12px] text-[#bcb6a6]">
			«{q}» · показано <span class="tabular-nums">{hits.length}</span> из <span class="tabular-nums">{total}</span>
		</div>
		{#each groups as g (g.date + g.rows[0].t)}
			<h2 class="sticky top-11 z-10 sm:top-14 border-b border-[#1e272f] bg-[#070a0e] pb-1 pt-4 text-[12px] tabular-nums text-[#a49e8e]">{fmtDay(g.date)} <span class="text-[#8a8576]">· {g.date}</span></h2>
			<ul class="divide-y divide-[#1e272f]">
				{#each g.rows as h (h.date + h.t + h.text)}
					<li>
						<a
							href={dayHash(h.date, h.t, q.trim())}
							onclick={onopen}
							class="flex items-baseline gap-3 py-2.5 transition-colors hover:bg-[#0d1216] sm:gap-4 sm:py-2"
						>
							<span class="w-[52px] shrink-0 pl-1 font-mono text-[11px] tabular-nums text-[#bcb6a6] sm:w-[58px] sm:text-[12px]">{h.t}</span>
							<span class="min-w-0 max-w-[68ch] flex-1 text-[14px] leading-relaxed text-[#f2ecdd] sm:text-[15px]">
								{#each splitHits(h.text, q) as part}{#if part.hit}<mark class="rounded-[2px] bg-[#e2674c]/30 text-[#f8f2e6]">{part.s}</mark>{:else}{part.s}{/if}{/each}
							</span>
						</a>
					</li>
				{/each}
			</ul>
		{/each}
		{#if hits.length < total}
			<div use:inview={{ fn: onmore, key: hits.length }} class="py-3 text-center text-[11px] text-[#a49e8e]">
				{#if status === 'error'}Не загрузилось. <button onclick={onmore} class="text-[#e2674c] underline underline-offset-4">Повторить</button>{:else}загружаю…{/if}
			</div>
		{:else}
			<p class="py-3 text-center text-[11px] text-[#8a8576]">это все совпадения</p>
		{/if}
	{/if}
</section>
