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
	const watcherAge = $derived(st?.phone.watcherAge ?? null);
	const watcherOk = $derived(watcherAge == null || watcherAge < 90);
	let notifyPerm = $state<string>(typeof Notification !== 'undefined' ? Notification.permission : 'unsupported');
	let prevLive: boolean | null = null;
	let lastAlert = 0;

	// one browser notification when recording or the watcher stops while the
	// tab was healthy; works where Notification is allowed (localhost / HTTPS)
	$effect(() => {
		const healthy = live && !err && watcherOk;
		if (prevLive === true && !healthy) {
			if (typeof Notification !== 'undefined' && Notification.permission === 'granted' && Date.now() - lastAlert > 600000) {
				lastAlert = Date.now();
				try {
					new Notification(watcherOk ? 'Дневник речи: телефон не на связи' : 'Дневник речи: watcher не отвечает', {
						body: 'Проверь телефон и компьютер'
					});
				} catch {
					/* notifications are best-effort */
				}
			}
		}
		prevLive = healthy;
	});

	async function enableNotifications() {
		if (typeof Notification === 'undefined') return;
		try {
			notifyPerm = await Notification.requestPermission();
		} catch {
			/* ignore */
		}
	}
</script>

<Popover bind:open align="right" panelClass="sm:w-[340px]">
	{#snippet trigger({ toggle })}
		<button
			onclick={toggle}
			aria-expanded={open}
			aria-label="Состояние записи: {label}"
			class="flex h-9 shrink-0 items-center gap-2 rounded-xl px-2.5 text-[13px] text-paper-2 transition-colors hover:bg-raised hover:text-paper max-sm:h-11 max-sm:w-10 max-sm:justify-center max-sm:px-0 sm:border sm:border-line"
		>
			<span class="relative flex size-2.5 items-center justify-center">
				{#if live && !err}<span class="absolute inline-flex size-full animate-ping rounded-full bg-ember opacity-50 motion-reduce:hidden"></span>{/if}
				<span class="relative size-2 rounded-full {err ? 'bg-[#5b5446] ring-2 ring-ember/70' : live ? 'bg-ember' : warn ? 'bg-amber' : 'bg-[#6b6558]'}"></span>
			</span>
			<span class="hidden sm:inline">{label}</span>
		</button>
	{/snippet}
	{#snippet children()}
		<div class="flex items-center justify-between gap-3">
			<span class="text-[14px] font-medium text-paper">{label}
				{#if live && ageNow != null}
					{@const len = st?.phone.chunkLen || 60}
					<span class="font-normal tabular-nums text-muted">· {ageNow < len + 2 ? `${clock(ageNow)} / ${clock(len)}` : 'новый кусок'}</span>
				{:else if !live}
					<span class="font-normal tabular-nums text-muted">· {ago(beat ?? st?.phone.lastAge ?? null)}</span>
				{/if}
			</span>
			<button onclick={onrefresh} aria-label="Обновить" title="Обновить" class="icon-btn icon-btn-sm"><RefreshCw size={15} aria-hidden="true" /></button>
		</div>
		{#if err}<p class="mt-1.5 text-[13px] leading-snug text-rose">{err}</p>{/if}
		<dl class="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 border-t border-line-soft pt-3 text-[13px]">
			<dt class="text-muted">синхронизация</dt>
			<dd class="text-right text-paper">{st?.phone.synced ? 'есть' : 'нет'}</dd>
			<dt class="text-muted">очередь</dt>
			<dd class="text-right tabular-nums text-paper">{st?.pipeline.pending ?? 0}</dd>
			<dt class="text-muted">кусков в архиве</dt>
			<dd class="text-right tabular-nums text-paper">{st?.phone.chunks ?? 0}</dd>
			{#if st?.diskFreeGB != null}
				<dt class="text-muted">свободно на диске</dt>
				<dd class="text-right tabular-nums text-paper">{st.diskFreeGB} ГБ</dd>
			{/if}
			<dt class="text-muted">голос</dt>
			<dd class="text-right {st?.profile ? 'text-sage' : 'text-paper'}">
				{#if st?.rating?.running}считаю {st.rating.done}/{st.rating.total}{:else if st?.profile}профиль есть{:else}профиль не задан{/if}
			</dd>
			<dt class="text-muted">watcher</dt>
			<dd class="text-right {watcherOk ? 'text-paper' : 'text-rose'}">
				{#if watcherAge != null}{watcherOk ? 'ок' : 'молчит'} · {ago(watcherAge)}{:else}—{/if}
			</dd>
		</dl>
		{#if notifyPerm === 'default'}
			<button type="button" onclick={enableNotifications} class="btn btn-sm btn-outline mt-3 w-full whitespace-normal">
				Включить уведомления о потере связи
			</button>
		{:else if notifyPerm === 'granted'}
			<p class="mt-3 text-[12px] text-sage">уведомления о потере связи включены</p>
		{/if}
		<div class="mt-3 border-t border-line-soft pt-3 text-[12px] font-medium text-muted">журнал обработки</div>
		<pre class="mt-1.5 max-h-40 overflow-auto whitespace-pre-wrap rounded-lg bg-night px-2.5 py-2 font-mono text-[11px] leading-relaxed text-muted">{(st?.pipeline.tail ?? []).join('\n') || 'пусто'}</pre>
		<p class="mt-3 text-[12px] text-faint">звук и текст остаются на твоих устройствах</p>
	{/snippet}
</Popover>
