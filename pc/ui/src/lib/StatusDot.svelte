<script lang="ts">
	import { RefreshCw } from 'lucide-svelte';
	import Popover from './Popover.svelte';
	import type { State } from './types';
	import { ago, clock } from './format';

	let { st, err, onrefresh }: { st: State | null; err: string; onrefresh: () => void } = $props();
	let open = $state(false);

	const beat = $derived(st?.phone.beatAge ?? null);
	const beatLive = $derived(beat != null && beat < (st?.phone.beatSrc === 'file' ? 90 : 32));
	// "пишет" needs a fresh heartbeat; without any heartbeat only a chunk that
	// arrived in the last 90 seconds counts, so a stale beat cannot look live
	const live = $derived(beatLive || (beat == null && st?.phone.lastAge != null && st.phone.lastAge < 90));
	const warn = $derived(!live && ((beat != null && beat < 900) || (st?.phone.lastAge != null && st.phone.lastAge < 1800)));
	const label = $derived(err ? 'нет связи' : live ? 'пишет' : warn ? 'молчит' : 'не на связи');

	// The server reports the chunk age every few seconds; tick locally so the
	// counter moves once per second instead of jumping.
	let nowMs = $state(Date.now());
	$effect(() => {
		const id = setInterval(() => (nowMs = Date.now()), 1000);
		return () => clearInterval(id);
	});
	let baseAge = $state<number | null>(null);
	let baseAt = $state(0);
	$effect(() => {
		const age = st?.phone.chunkAge;
		if (age != null) {
			baseAge = age;
			baseAt = Date.now();
		}
	});
	const ageNow = $derived(baseAge == null ? null : baseAge + (nowMs - baseAt) / 1000);
</script>

<Popover bind:open align="right" panelClass="w-[min(340px,calc(100vw-2rem))]">
	{#snippet trigger({ toggle })}
		<button onclick={toggle} aria-expanded={open} aria-label="Состояние записи: {label}" class="flex h-9 items-center gap-2 px-1.5 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:min-h-10 max-sm:min-w-10 max-sm:justify-center max-sm:px-2">
			<span class="size-2 rounded-full {err ? 'bg-[#5b5446] ring-1 ring-[#e2674c]' : live ? 'bg-[#e2674c]' : warn ? 'bg-[#d9a441]' : 'bg-[#5b5446]'}" class:animate-pulse={live && !err}></span>
			<span class="hidden sm:inline">{label}</span>
		</button>
	{/snippet}
	{#snippet children()}
		<div class="flex items-baseline justify-between text-[12px]">
			<span class="text-[#f2ecdd]">{label}
				{#if live && ageNow != null}
					{@const len = st.phone.chunkLen || 60}
					<span class="tabular-nums text-[#bcb6a6]">· {ageNow < len + 2 ? `${clock(ageNow)} / ${clock(len)}` : 'новый кусок'}</span>
				{:else if !live}
					<span class="tabular-nums text-[#bcb6a6]">· {ago(beat ?? st?.phone.lastAge ?? null)}</span>
				{/if}
			</span>
			<button onclick={onrefresh} aria-label="Обновить" class="grid size-7 place-items-center text-[#bcb6a6] hover:text-[#f2ecdd] max-sm:size-10"><RefreshCw size={14} /></button>
		</div>
		{#if err}<p class="mt-1 text-[12px] text-[#e08a78]">{err}</p>{/if}
		<dl class="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 border-t border-[#26313a] pt-2 text-[12px]">
			<dt class="text-[#a49e8e]">синхронизация</dt>
			<dd class="text-right text-[#f2ecdd]">{st?.phone.synced ? 'есть' : 'нет'}</dd>
			<dt class="text-[#a49e8e]">очередь</dt>
			<dd class="text-right tabular-nums text-[#f2ecdd]">{st?.pipeline.pending ?? 0}</dd>
			<dt class="text-[#a49e8e]">кусков в архиве</dt>
			<dd class="text-right tabular-nums text-[#f2ecdd]">{st?.phone.chunks ?? 0}</dd>
			{#if st?.diskFreeGB != null}
				<dt class="text-[#a49e8e]">свободно на диске</dt>
				<dd class="text-right tabular-nums text-[#f2ecdd]">{st.diskFreeGB} ГБ</dd>
			{/if}
			<dt class="text-[#a49e8e]">голос</dt>
			<dd class="text-right {st?.profile ? 'text-[#a9bb95]' : 'text-[#f2ecdd]'}">
				{#if st?.rating?.running}считаю {st.rating.done}/{st.rating.total}{:else if st?.profile}профиль есть{:else}профиль не задан{/if}
			</dd>
		</dl>
		<div class="mt-2 border-t border-[#26313a] pt-2 text-[11px] text-[#a49e8e]">журнал обработки</div>
		<pre class="mt-1 max-h-40 overflow-auto whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-[#8a8576]">{(st?.pipeline.tail ?? []).join('\n') || 'пусто'}</pre>
		<p class="mt-2 text-[11px] text-[#a49e8e]">звук и текст остаются на твоих устройствах</p>
	{/snippet}
</Popover>
