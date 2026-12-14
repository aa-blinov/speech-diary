<script lang="ts">
	import { onMount } from 'svelte';
	import type { Build, Insights } from './types';
	import { hhmmss } from './format';

	let { day }: { day: string } = $props();

	let ins = $state<Insights | null>(null);
	let builds = $state<Build[]>([]);
	let tasksDone = $state<Record<string, boolean>>({});
	let loaded = $state(false);
	let gen = 0;

	async function load() {
		const my = ++gen;
		const date = encodeURIComponent(day);
		try {
			const [i, b, t] = await Promise.all([
				fetch('/api/insights?date=' + date).then((r) => r.json()),
				fetch('/api/builds?date=' + date).then((r) => r.json()),
				fetch('/api/tasks?date=' + date).then((r) => r.json())
			]);
			if (my !== gen) return;
			ins = i;
			builds = b.builds ?? [];
			tasksDone = t.tasks ?? {};
		} catch {
			if (my === gen) ins = null;
		} finally {
			if (my === gen) loaded = true;
		}
	}

	$effect(() => {
		day;
		ins = null;
		builds = [];
		tasksDone = {};
		loaded = false;
		load();
	});

	onMount(() => {
		const id = setInterval(() => {
			if (ins?.status === 'running') load();
		}, 5000);
		return () => clearInterval(id);
	});

	async function build(force = true) {
		const date = day;
		ins = { status: 'running', date, data: ins?.data };
		try {
			await fetch('/api/insights', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ date, force })
			});
		} catch {
			load();
		}
	}

	async function toggleTask(text: string) {
		const date = day;
		const done = !tasksDone[text];
		tasksDone = { ...tasksDone, [text]: done };
		try {
			const r = await fetch('/api/tasks', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ date, text, done })
			});
			if (!r.ok) throw new Error();
		} catch {
			if (date === day) tasksDone = { ...tasksDone, [text]: !done };
		}
	}

	function insError(d: Insights) {
		const e = d.errors?.[0];
		if (e?.status === 401) return 'Не собралось: ключ OpenCode Go не принят — вставь свежий в config.local.json';
		if (e?.status === 403) return 'Не собралось: ключ OpenCode Go отклонён';
		if (e?.status === 429) return 'Не собралось: free-модели заняты. Попробовать позже';
		return 'Не получилось собрать итоги';
	}
	function buildDur(b: Build) {
		if (!b.finished) return '—';
		const s = Math.round(b.finished - b.started);
		return s < 60 ? `${s} с` : `${Math.floor(s / 60)} мин ${s % 60} с`;
	}
	const data = $derived(ins?.data ?? null);
	const running = $derived(ins?.status === 'running');
</script>

<section aria-label="Итоги дня" class="min-w-0">
	<div class="flex items-baseline gap-3 border-b border-[#26313a] pb-2">
		<h2 class="text-[14px] text-[#f2ecdd]">Итоги дня</h2>
		<button
			onclick={() => build(true)}
			disabled={running}
			class="ml-auto px-1 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd] disabled:opacity-50 max-sm:min-h-9"
		>
			пересобрать
		</button>
	</div>

	{#if running}
		<p class="mt-3 inline-flex items-center gap-2 text-[12px] text-[#a9bb95]"><span class="size-1.5 animate-pulse rounded-full bg-[#a9bb95]"></span> Собираем…</p>
	{:else if ins?.status === 'error'}
		<p class="mt-3 text-[12px] text-[#e0a08a]">{insError(ins)}</p>
	{:else if ins?.status === 'empty'}
		<p class="mt-3 text-[12px] text-[#a49e8e]">За день мало речи для итогов.</p>
	{:else if loaded && (!ins || ins.status === 'none')}
		<p class="mt-3 text-[12px] text-[#a49e8e]">Итогов за этот день ещё нет. <button onclick={() => build(false)} class="text-[#e2674c] underline underline-offset-4">Собрать</button></p>
	{/if}

	{#if data}
		<div class={running ? 'opacity-50' : ''}>
			<p class="mt-3 text-[14px] leading-relaxed text-[#e7dfcf]">{data.summary}</p>
			{#if data.topics?.length}<p class="mt-2 text-[11px] text-[#a49e8e]">{data.topics.join(' · ')}</p>{/if}

			{#if data.tasks?.length}
				<div class="mt-5 border-t border-[#26313a] pt-3">
					<div class="text-[10px] uppercase tracking-[0.12em] text-[#6f7768]">задачи</div>
					<ul class="mt-2 space-y-1.5">
						{#each data.tasks as it (it)}
							<li>
								<label class="flex cursor-pointer items-start gap-2.5 text-[13px] leading-snug">
									<input
										type="checkbox"
										checked={!!tasksDone[it]}
										onchange={() => toggleTask(it)}
										class="mt-0.5 size-3.5 shrink-0 cursor-pointer appearance-none rounded-[3px] border border-[#3a464f] bg-transparent checked:border-[#a9bb95] checked:bg-[#a9bb95]"
									/>
									<span class={tasksDone[it] ? 'text-[#6f7768] line-through' : 'text-[#f2ecdd]'}>{it}</span>
								</label>
							</li>
						{/each}
					</ul>
				</div>
			{/if}

			{#each [['обещания', data.promises ?? []], ['решения', data.decisions ?? []], ['идеи', data.ideas ?? []]] as g (g[0])}
				{#if g[1].length}
					<div class="mt-5 border-t border-[#26313a] pt-3">
						<div class="text-[10px] uppercase tracking-[0.12em] text-[#6f7768]">{g[0]}</div>
						<ul class="mt-1.5 space-y-1">
							{#each g[1] as it (it)}<li class="text-[12px] leading-snug text-[#e7dfcf]">{it}</li>{/each}
						</ul>
					</div>
				{/if}
			{/each}

			<div class="mt-5 flex items-baseline gap-3 border-t border-[#26313a] pt-3 text-[11px] text-[#6f7768]">
				<span>собрано {ins?.at ? hhmmss(ins.at) : ''}</span>
				<span class="truncate">{ins?.model ?? ''}</span>
			</div>
		</div>
	{/if}

	{#if loaded}
		<details class="mt-3 text-[11px] text-[#a49e8e]">
			<summary class="cursor-pointer select-none hover:text-[#bcb6a6]">что собрано</summary>
			{#if builds.length === 0}
				<p class="mt-2">Сборок ещё не было.</p>
			{:else}
				<ul class="mt-2 space-y-1">
					{#each builds as b (b.id)}
						<li class="flex items-baseline gap-2">
							<span class="w-[56px] shrink-0 font-mono tabular-nums">{hhmmss(b.started)}</span>
							<span class="w-[48px] shrink-0">{b.status === 'ok' ? 'успех' : b.status === 'running' ? 'идёт' : 'ошибка'}</span>
							<span class="w-[54px] shrink-0 tabular-nums">{buildDur(b)}</span>
							<span class="min-w-0 flex-1 truncate">{b.error ?? b.model ?? ''}</span>
						</li>
					{/each}
				</ul>
			{/if}
		</details>
	{/if}
</section>
