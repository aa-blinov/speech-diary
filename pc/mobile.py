"""Phone client at /app: a small vanilla-JS app for old Chrome 83 / WebView.

No framework, no build step: ES2017 syntax and plain fetch calls to the same
JSON API the desktop dashboard uses. Covers the feed (play, voice marks, edit,
hide), day insights with versions and tasks, word search with period filter
and "ask the archive", a 7/30-day review, cross-day tasks and settings.
"""

HTML = r"""<!doctype html>
<html lang="ru"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#070a0e">
<title>Дневник речи</title>
<style>
:root{--bg:#070a0e;--panel:#0b0f13;--line:#26313a;--line2:#1e272f;--paper:#f2ecdd;--text:#e7dfcf;--dim:#a49e8e;--muted:#8a8576;--red:#e2674c;--sage:#a9bb95;--sage2:#dcebc8;--warn:#d9a441}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;padding:0;background:var(--bg);color:var(--paper);font:14px/1.45 -apple-system,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
button,input,textarea,select{font:inherit;color:inherit}
button{background:none;border:0;padding:0;cursor:pointer}
a{color:var(--sage2);text-decoration:none}
header{position:sticky;top:0;z-index:20;background:rgba(7,10,14,.96);border-bottom:1px solid var(--line)}
.hrow{display:flex;align-items:center;height:44px;padding:0 8px}
.hrow h1{font-size:15px;font-weight:500;margin:0 8px 0 4px;white-space:nowrap}
.status{margin-left:auto;display:flex;align-items:center;font-size:12px;color:#bcb6a6;min-height:40px;padding:0 6px}
.dot{width:8px;height:8px;border-radius:50%;background:#5b5446;margin-right:7px;flex:none}
.dot.live{background:var(--red);animation:pulse 1.6s infinite}
.dot.warn{background:var(--warn)}
@keyframes pulse{50%{opacity:.45}}
.datebar{display:flex;align-items:center;height:44px;padding:0 6px;border-top:1px solid var(--line2)}
.datebar .day{font-size:14px;padding:0 6px;min-height:40px;display:flex;align-items:center;white-space:nowrap}
.datebar .nav{display:flex;align-items:center;justify-content:center;width:40px;height:40px;font-size:18px;color:#bcb6a6;border-radius:8px}
.datebar .nav[disabled]{opacity:.3}
.datebar .today{margin-left:auto;color:var(--red);font-size:12px;padding:0 8px;min-height:40px;display:flex;align-items:center}
.tabs{display:flex;border-bottom:1px solid var(--line);background:var(--bg)}
.tabs button{flex:1;min-height:42px;font-size:13px;color:var(--dim);border-bottom:2px solid transparent;margin-bottom:-1px}
.tabs button.on{color:var(--paper);border-bottom-color:var(--red)}
main{padding:8px 10px 90px;max-width:720px;margin:0 auto}
.hidden{display:none!important}
.strip{font-size:12px;color:#bcb6a6;padding:6px 2px 8px}
.filters{display:flex;flex-wrap:wrap;align-items:center;padding:4px 0 8px;border-bottom:1px solid var(--line)}
.filters>*{margin-right:12px;margin-bottom:4px}
.chk{display:inline-flex;align-items:center;min-height:36px;font-size:12px;color:#bcb6a6}
.chk input{width:18px;height:18px;margin-right:6px;accent-color:var(--sage)}
input[type=range]{height:32px;width:96px;accent-color:var(--sage)}
.inp{height:40px;width:100%;border:1px solid var(--line);border-radius:8px;background:var(--panel);padding:0 10px;font-size:14px}
textarea.inp{height:auto;padding:8px 10px;line-height:1.45;resize:vertical}
.btn{display:inline-flex;align-items:center;justify-content:center;min-height:38px;padding:0 12px;border:1px solid var(--line);border-radius:8px;font-size:12px;color:var(--paper);background:var(--panel)}
.btn.primary{background:var(--sage);border-color:var(--sage);color:#0b0f13;font-weight:500}
.btn.ghost{background:transparent;color:#bcb6a6}
.btn.red{color:#e08a78;border-color:rgba(224,138,120,.4)}
.btn.sage{color:var(--sage2);border-color:rgba(169,187,149,.5)}
.btn[disabled]{opacity:.45}
.btn.sm{min-height:32px;padding:0 8px;font-size:11px}
.row{display:flex;align-items:flex-start;padding:8px 0;border-bottom:1px solid var(--line2)}
.row .tm{flex:none;width:84px;text-align:left;color:#bcb6a6;font:10.5px ui-monospace,Consolas,monospace;min-height:32px;display:flex;align-items:center;white-space:nowrap;overflow:hidden}
.row .tm svg{margin-right:3px;flex:none}
.row .tm.playing{color:var(--red)}
.row .tx{flex:1;min-width:0;font-size:14px;line-height:1.4;padding-right:4px;word-wrap:break-word}
.row .tx.hidden-tx{color:var(--muted);text-decoration:line-through}
.row .sim{flex:none;width:30px;text-align:right;font:11px ui-monospace,Consolas,monospace;color:var(--dim);padding-top:2px}
.row .sim.me{color:var(--sage)}
.row .act{flex:none;display:flex;flex-direction:column;align-items:flex-end}
.row .actline{display:flex;align-items:center}
.mark{min-width:38px;min-height:36px;padding:0 4px;border:1px solid transparent;border-radius:6px;font-size:11px;color:#bcb6a6;white-space:nowrap}
.mark.sage.on{color:var(--sage2);border-color:rgba(169,187,149,.7);background:rgba(169,187,149,.2)}
.mark.red.on{color:#e08a78;border-color:rgba(224,138,120,.7);background:rgba(224,138,120,.2)}
.icons{display:flex;justify-content:flex-end;margin-top:2px}
.icons button{width:34px;height:28px;font-size:12px;color:var(--muted);border-radius:6px}
.icons button:active{background:#131a20}
.fab{position:fixed;left:50%;transform:translateX(-50%);bottom:16px;z-index:25;background:var(--bg);border:1px solid rgba(226,103,76,.6);color:var(--red);border-radius:999px;padding:0 16px;min-height:40px;font-size:12px;display:none}
.fab.on{display:flex;align-items:center}
.muted{color:var(--dim);font-size:12px}
.small{color:var(--muted);font-size:11px}
.card{border:1px solid var(--line);border-radius:10px;background:var(--panel);padding:10px 12px;margin:8px 0}
.sec{margin-top:14px;border-top:1px solid var(--line);padding-top:10px}
.sec h3{margin:0 0 4px;font-size:10px;font-weight:400;text-transform:uppercase;letter-spacing:.12em;color:var(--muted)}
.sec ul{list-style:none;margin:0;padding:0}
.sec li{font-size:13px;line-height:1.4;color:var(--text);padding:3px 0;word-wrap:break-word}
.sec.tasks li label{display:flex;align-items:flex-start;min-height:40px;padding:6px 0;font-size:13px}
.sec.tasks input{width:18px;height:18px;margin:1px 10px 0 0;flex:none;accent-color:var(--sage)}
.sec.tasks li.done span{color:var(--muted);text-decoration:line-through}
.mood{font-size:11px;color:var(--dim);margin-top:6px}
.mood b{color:var(--text);font-weight:400}
.q{font-style:italic;border-left:2px solid rgba(226,103,76,.6);padding-left:10px;font-size:13px;margin:8px 0 0}
.versions{display:flex;flex-wrap:wrap;align-items:center;margin:6px -6px 0}
.versions button{min-height:36px;padding:0 7px;font:11px ui-monospace,Consolas,monospace;color:var(--dim)}
.versions button.on{color:var(--red)}
.headrow{display:flex;align-items:center;flex-wrap:wrap;margin-bottom:4px}
.headrow .grow{flex:1}
.headrow .btn{margin-left:6px;margin-bottom:4px}
.chips{display:flex;flex-wrap:wrap;margin:6px 0}
.chip{min-height:34px;padding:0 11px;border:1px solid var(--line);border-radius:999px;font-size:12px;color:var(--dim);margin:0 6px 6px 0}
.chip.on{border-color:rgba(169,187,149,.6);background:rgba(169,187,149,.15);color:var(--sage2)}
.error{color:#e08a78;font-size:12px;margin:6px 0}
.result{padding:8px 0;border-bottom:1px solid var(--line2)}
.result .meta{font:11px ui-monospace,Consolas,monospace;color:var(--muted);margin-right:6px}
.result .go{display:block;color:var(--text);font-size:13px;line-height:1.4;word-wrap:break-word}
mark{background:rgba(226,103,76,.3);color:#f8f2e6;border-radius:2px}
.fld{border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin:6px 0;background:var(--panel)}
.fld label{display:block;font-size:11px;color:var(--dim);margin-top:6px}
.fld input[type=text],.fld input[type=number],.fld select,.fld textarea{margin-top:3px}
.fld .sub{display:flex;flex-wrap:wrap;align-items:center;margin-top:4px}
.fld .sub>*{margin-right:10px;margin-bottom:4px}
.load{text-align:center;color:var(--dim);font-size:12px;padding:18px 0}
.empty{text-align:center;color:#bcb6a6;font-size:13px;padding:24px 0}
.answer{border:1px solid var(--line);border-radius:10px;background:var(--panel);padding:10px 12px;margin:8px 0;font-size:13px;line-height:1.5;white-space:pre-wrap}
.answer .src{white-space:normal;border-top:1px solid var(--line);margin-top:8px;padding-top:6px;font-size:12px}
.answer .src a{display:block;color:#bcb6a6;padding:4px 0}
.toast{position:fixed;left:10px;right:10px;bottom:14px;z-index:40;background:#131a20;border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:12px;color:#e08a78;display:none}
.toast.on{display:block}
</style></head><body>
<header>
  <div class="hrow"><h1>Дневник речи</h1><button class="status" id="status" type="button"><span class="dot" id="statusDot"></span><span id="statusText">…</span></button></div>
  <div class="datebar" id="datebar">
    <button class="nav" id="prevDay" type="button" aria-label="Предыдущий день"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg></button>
    <button class="day" id="dayLabel" type="button">…</button>
    <button class="nav" id="nextDay" type="button" aria-label="Следующий день"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg></button>
    <button class="today" id="todayBtn" type="button">сегодня</button>
  </div>
  <nav class="tabs" id="tabs">
    <button data-tab="feed" class="on" type="button">Фразы</button>
    <button data-tab="insights" type="button">Итоги</button>
    <button data-tab="search" type="button">Поиск</button>
    <button data-tab="more" type="button">Ещё</button>
  </nav>
</header>
<main>
  <section id="tab-feed"><div class="strip" id="strip"></div><div class="filters" id="feedFilters"></div><div id="feed"></div><div id="feedMore"></div></section>
  <section id="tab-insights" class="hidden"></section>
  <section id="tab-search" class="hidden"></section>
  <section id="tab-more" class="hidden"></section>
</main>
<button class="fab" id="newPill" type="button"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="margin-right:5px"><polyline points="18 15 12 9 6 15"/></svg>новые фразы</button>
<div class="toast" id="toast" role="alert"></div>
<script>
(function () {
  'use strict';
  var S = {
    tz: -new Date().getTimezoneOffset(), today: null, date: null, tab: 'feed',
    st: null, feed: [], offset: 0, total: 0, lastSig: '', feedLoading: false,
    onlyMe: localStorage.getItem('m_onlyMe') === '1',
    thr: parseFloat(localStorage.getItem('m_thr') || '0.45'),
    showHidden: false, playing: null, audio: null, busy: {},
    searchQ: '', searchDays: 0, searchHits: [], searchTotal: 0, searchTimer: null,
    askLoading: false, ask: null,
    ins: null, versions: [], tasksDay: {}, fields: [], defaults: null, prompts: null,
    reviewDays: 7, review: null, allTasks: [], settingsOpen: false, settingsBusy: false,
    insTimer: null, editKey: null, editText: '', searchGen: 0
  };
  function $(id) { return document.getElementById(id); }
  var ICON_PLAY = '<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
  var ICON_PAUSE = '<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="5" width="4" height="14"/><rect x="14" y="5" width="4" height="14"/></svg>';
  var ICON_EDIT = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>';
  var ICON_LEFT = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>';
  var ICON_RIGHT = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg>';
  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function api(path, opts) {
    return fetch(path, opts || {}).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok || d.ok === false) throw new Error(d.error || ('HTTP ' + r.status));
        return d;
      });
    });
  }
  function post(path, body) {
    return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  }
  function toast(msg) {
    var el = $('toast'); el.textContent = msg; el.classList.add('on');
    clearTimeout(toast.t); toast.t = setTimeout(function () { el.classList.remove('on'); }, 4000);
  }
  function fmtDay(d) {
    if (!d) return '';
    var parts = d.split('-'); var dt = new Date(Date.UTC(+parts[0], +parts[1] - 1, +parts[2]));
    var wd = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'][dt.getUTCDay()];
    return (+parts[2]) + ' ' + ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'][+parts[1] - 1] + ', ' + wd;
  }
  function addDays(d, n) {
    var p = d.split('-'); var dt = new Date(Date.UTC(+p[0], +p[1] - 1, +p[2] + n));
    function pad(x) { return (x < 10 ? '0' : '') + x; }
    return dt.getUTCFullYear() + '-' + pad(dt.getUTCMonth() + 1) + '-' + pad(dt.getUTCDate());
  }
  function fmtDur(s) { var h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); return h ? h + ' ч ' + m + ' мин' : m + ' мин'; }
  function ago(s) { if (s == null) return '—'; if (s < 60) return Math.round(s) + ' с'; if (s < 3600) return Math.round(s / 60) + ' мин'; return (s / 3600).toFixed(1) + ' ч'; }
  function clock(s) { var m = Math.floor(s / 60), x = Math.floor(s % 60); return m + ':' + (x < 10 ? '0' : '') + x; }
  function hhmmss(ts) { if (!ts) return ''; var d = new Date(ts * 1000); function p(n) { return (n < 10 ? '0' : '') + n; } return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()); }

  // ---------- shared status / date ----------
  function renderStatus() {
    var st = S.st, label = 'нет связи', cls = '';
    if (st) {
      var beat = st.phone ? st.phone.beatAge : null;
      var live = beat != null && beat < (st.phone.beatSrc === 'file' ? 90 : 32);
      if (!live && beat == null && st.phone && st.phone.lastAge != null && st.phone.lastAge < 90) live = true;
      var warn = !live && ((beat != null && beat < 900) || (st.phone && st.phone.lastAge != null && st.phone.lastAge < 1800));
      label = live ? 'пишет' : warn ? 'молчит' : 'не на связи';
      cls = live ? 'live' : warn ? 'warn' : '';
    }
    $('statusDot').className = 'dot ' + cls; $('statusText').textContent = label;
  }
  function renderDate() {
    $('dayLabel').textContent = S.date ? fmtDay(S.date) : '…';
    $('nextDay').disabled = !S.today || !S.date || S.date >= S.today;
    $('todayBtn').classList.toggle('hidden', !S.today || S.date === S.today);
  }
  function setDay(d) {
    if (!d) return;
    stopAudio();
    S.date = d; S.feed = []; S.offset = 0; S.total = 0; S.lastSig = ''; S.editKey = null;
    renderDate();
    if (S.tab === 'feed') loadFeed(true);
    if (S.tab === 'insights') loadInsights();
  }

  // ---------- feed ----------
  function loadFeed(reset, silent) {
    if (!S.date || S.feedLoading) return Promise.resolve();
    if (!reset && S.offset >= S.total) return Promise.resolve();
    S.feedLoading = true;
    var offset = reset ? 0 : S.offset;
    var url = '/api/day?date=' + encodeURIComponent(S.date) + '&tz=' + S.tz + '&offset=' + offset + '&limit=80' + (S.showHidden ? '&hidden=1' : '');
    return api(url).then(function (d) {
      S.total = d.total;
      if (reset) { S.feed = d.feed; S.offset = d.feed.length; }
      else { S.feed = S.feed.concat(d.feed); S.offset += d.feed.length; }
      // count + newest phrase: late-synced older chunks must also trigger a refresh
      if (d.feed.length && d.feed[0].t) S.lastSig = S.total + '|' + d.feed[0].t + '|' + d.feed[0].text;
      renderFeed(); if (silent) hidePill();
    }).catch(function (e) { toast('Лента не загрузилась: ' + e.message); })
      .then(function () { S.feedLoading = false; });
  }
  function renderFeed() {
    var st = S.st;
    if (st && st.date === S.date) {
      $('strip').textContent = 'речи ' + fmtDur(st.totalSec) + ' · ' + st.segments + ' фраз · мат ' + ((st.profanity && st.profanity.total) || 0);
    } else if (st) { $('strip').textContent = ''; }
    $('feedFilters').innerHTML =
      '<label class="chk"><input type="checkbox" id="onlyMe"' + (S.onlyMe ? ' checked' : '') + '>только мой голос</label>' +
      '<input type="range" id="thr" min="0.2" max="0.9" step="0.01" value="' + S.thr + '" aria-label="Порог голоса">' +
      '<span class="small" id="thrVal">' + S.thr.toFixed(2) + '</span>' +
      '<button class="btn sm" id="hideToggle" type="button">' + (S.showHidden ? 'скрыть скрытые' : 'скрытые') + '</button>';
    $('onlyMe').onchange = function () { S.onlyMe = this.checked; localStorage.setItem('m_onlyMe', S.onlyMe ? '1' : '0'); renderFeed(); };
    $('thr').oninput = function () { S.thr = parseFloat(this.value); localStorage.setItem('m_thr', String(S.thr)); $('thrVal').textContent = S.thr.toFixed(2); renderFeedList(); };
    $('hideToggle').onclick = function () { S.showHidden = !S.showHidden; S.feed = []; S.offset = 0; loadFeed(true); };
    renderFeedList();
  }
  function visibleFeed() {
    if (!S.onlyMe) return S.feed;
    return S.feed.filter(function (x) { return x.sim != null && x.sim >= S.thr; });
  }
  function renderFeedList() {
    var items = visibleFeed();
    if (!S.feedLoading && !S.feed.length) { $('feed').innerHTML = '<div class="empty">' + (S.feedLoaded ? 'В этот день речи нет.' : 'Загружаю…') + '</div>'; $('feedMore').innerHTML = ''; return; }
    var html = '';
    for (var i = 0; i < S.feed.length; i++) {
      var x = S.feed[i];
      if (S.onlyMe && !(x.sim != null && x.sim >= S.thr)) continue;
      if (!S.showHidden && x.hidden) continue;
      if (!/[0-9A-Za-zА-Яа-яЁё]/.test(x.text || '')) continue;
      var me = x.sim != null && x.sim >= S.thr;
      var playing = S.playing === i;
      var canPlay = !!(S.today && S.date === S.today);
      var key = x.t0;
      if (S.editKey === key) {
        html += '<div class="row" data-i="' + i + '"><div class="tm">' + esc(x.t) + '</div><div class="tx">' +
          '<textarea class="inp" id="editBox" rows="2" maxlength="2000">' + esc(S.editText) + '</textarea>' +
          '<div style="display:flex;flex-wrap:wrap;margin-top:6px">' +
          '<button class="btn primary sm" data-act="saveEdit" style="margin-right:6px">Сохранить</button>' +
          '<button class="btn ghost sm" data-act="cancelEdit" style="margin-right:6px">Отмена</button>' +
          '<button class="btn red sm" data-act="hide">' + (x.hidden ? 'Вернуть' : 'Скрыть') + '</button></div></div></div>';
      } else {
        var tm = canPlay
          ? '<button class="tm' + (playing ? ' playing' : '') + '" type="button" data-act="play" aria-label="Прослушать">' + (playing ? ICON_PAUSE : ICON_PLAY) + '<span>' + esc(x.t) + '</span></button>'
          : '<div class="tm" title="Звук доступен только за сегодня">' + esc(x.t) + '</div>';
        html += '<div class="row" data-i="' + i + '">' + tm +
          '<div class="tx' + (x.hidden ? ' hidden-tx' : '') + '">' + esc(x.text) + '</div>' +
          '<div class="sim' + (me ? ' me' : '') + '">' + (x.sim != null ? x.sim.toFixed(2) : '—') + '</div>' +
          '<div class="act"><div class="actline">' +
          '<button class="mark sage' + (x.mark === 'me' ? ' on' : '') + '" type="button" data-act="me" aria-pressed="' + (x.mark === 'me') + '">это я</button>' +
          '<button class="mark red' + (x.mark === 'neg' ? ' on' : '') + '" type="button" data-act="neg" aria-pressed="' + (x.mark === 'neg') + '">не я</button>' +
          '</div><div class="icons"><button type="button" data-act="edit" aria-label="Исправить текст">' + ICON_EDIT + '</button></div></div></div>';
      }
    }
    $('feed').innerHTML = html || '<div class="empty">' + (S.onlyMe ? 'Нет фраз с оценкой ≥ ' + S.thr.toFixed(2) : 'В этот день речи нет.') + '</div>';
    $('feedMore').innerHTML = S.offset < S.total ? '<div style="text-align:center;padding:12px 0"><button class="btn" id="moreBtn" type="button">показать ещё (' + S.offset + ' из ' + S.total + ')</button></div>' : (S.feed.length ? '<div class="load">это весь день</div>' : '');
    var mb = $('moreBtn'); if (mb) mb.onclick = function () { loadFeed(false); };
    var box = $('editBox'); if (box) { box.oninput = function () { S.editText = this.value; }; }
    if (!$('feed')._bound) { $('feed')._bound = true; bindFeed(); }
  }
  function bindFeed() {
    $('feed').addEventListener('click', function (ev) {
      var btn = ev.target.closest('[data-act]'); if (!btn) return;
      var row = btn.closest('.row'); if (!row) return;
      var i = parseInt(row.getAttribute('data-i'), 10); var x = S.feed[i]; if (!x) return;
      var act = btn.getAttribute('data-act');
      if (act === 'play') playItem(i);
      else if (act === 'me') markItem(x, false);
      else if (act === 'neg') markItem(x, true);
      else if (act === 'edit') { S.editKey = x.t0; S.editText = x.text; renderFeedList(); setTimeout(function () { var b = $('editBox'); if (b) b.focus(); }, 30); }
      else if (act === 'cancelEdit') { S.editKey = null; renderFeedList(); }
      else if (act === 'saveEdit') saveEdit(x);
      else if (act === 'hide') hideItem(x, !x.hidden);
    });
  }
  function stopAudio() { if (S.audio) { try { S.audio.pause(); } catch (e) {} } S.audio = null; S.playing = null; }
  function playItem(i) {
    if (!S.today || S.date !== S.today) return;
    var x = S.feed[i]; if (!x || x.a == null) return;
    if (S.playing === i) { stopAudio(); renderFeedList(); return; }
    stopAudio(); S.playing = i; renderFeedList();
    var a = new Audio('/audio/' + encodeURIComponent(x.file)); S.audio = a;
    var started = false;
    function begin() { if (started) return; started = true; try { a.currentTime = Math.max(0, x.a || 0); } catch (e) {} a.play().catch(function () { if (S.playing === i) { stopAudio(); renderFeedList(); } }); }
    if (a.readyState >= 1) begin(); else a.addEventListener('loadedmetadata', begin);
    a.addEventListener('timeupdate', function () { if (x.b != null && a.currentTime >= x.b - 0.05) { stopAudio(); renderFeedList(); } });
    a.addEventListener('ended', function () { if (S.playing === i) { stopAudio(); renderFeedList(); } });
  }
  function markItem(x, negative) {
    var key = x.t0; if (S.busy[key]) return;
    var kind = negative ? 'neg' : 'me'; var prev = x.mark || null;
    x.mark = prev === kind ? null : kind; S.busy[key] = true; renderFeedList();
    post('/api/enroll', { file: x.file, start: x.t0, end: x.t1, a: x.a, b: x.b, negative: negative }).then(function (res) {
      x.mark = res.mark || null;
    }).catch(function (e) { x.mark = prev; toast('Не удалось запомнить голос: ' + e.message); })
      .then(function () { S.busy[key] = false; renderFeedList(); poll(); });
  }
  function saveEdit(x) {
    var text = (S.editText || '').trim(); if (!text) return;
    post('/api/segment', { file: x.file, start: x.r0 || x.t0, end: x.r1 || x.t1, text: text }).then(function (res) {
      x.text = res.row.text; S.editKey = null; renderFeedList(); poll();
    }).catch(function (e) { toast('Не сохранилось: ' + e.message); });
  }
  function hideItem(x, hidden) {
    post('/api/segment', { file: x.file, start: x.r0 || x.t0, end: x.r1 || x.t1, hidden: hidden }).then(function () {
      x.hidden = hidden; S.editKey = null; renderFeedList(); poll();
    }).catch(function (e) { toast('Не получилось: ' + e.message); });
  }
  function showPill() { $('newPill').classList.add('on'); }
  function hidePill() { $('newPill').classList.remove('on'); }
  $('newPill').onclick = function () { window.scrollTo(0, 0); loadFeed(true, true); };

  // ---------- insights ----------
  function loadInsights() {
    if (!S.date) return Promise.resolve();
    var d = encodeURIComponent(S.date);
    return Promise.all([
      api('/api/insights?date=' + d), api('/api/versions?date=' + d), api('/api/tasks?date=' + d), api('/api/builds?date=' + d)
    ]).then(function (a) {
      S.ins = a[0]; S.versions = a[1].versions || []; S.tasksDay = a[2].tasks || {}; S.builds = a[3].builds || [];
      if (S.ins.status === 'running') scheduleInsightsPoll();
      renderInsights();
    }).catch(function (e) { $('tab-insights').innerHTML = '<div class="error">Итоги не загрузились: ' + esc(e.message) + '</div>'; });
  }
  function scheduleInsightsPoll() { clearTimeout(S.insTimer); S.insTimer = setTimeout(function () { if (S.tab === 'insights') loadInsights(); }, 5000); }
  function insView(ins) {
    var v = S.viewId; if (v != null) { for (var i = 0; i < S.versions.length; i++) if (S.versions[i].id === v && S.versions[i].data) return S.versions[i].data; }
    return ins && ins.data ? ins.data : null;
  }
  function buildInsights(full) {
    var d = S.date; post('/api/insights', { date: d, force: true, full: !!full }).then(function () {
      S.ins = { status: 'running', date: d, data: S.ins ? S.ins.data : null }; S.viewId = null; renderInsights(); scheduleInsightsPoll();
      setTimeout(function () { if (S.tab === 'insights') loadInsights(); }, 1500);
    }).catch(function (e) { toast('Не удалось запустить сборку: ' + e.message); });
  }
  function renderInsights() {
    var host = $('tab-insights'); var ins = S.ins; var data = insView(ins);
    var flds = (S.fields && S.fields.length ? S.fields : []).filter(function (f) { return f.enabled !== false; });
    var html = '';
    html += '<div class="headrow"><div class="grow"></div>' +
      (data || (ins && ins.status === 'running') ? '<button class="btn sm red" data-a="full">с нуля</button><button class="btn sm" data-a="incr">пересобрать</button>' : '') + '</div>';
    if (S.versions.length) {
      html += '<div class="versions"><span class="small" style="margin-right:6px">версии</span>';
      for (var i = 0; i < S.versions.length; i++) {
        var ver = S.versions[i]; var latest = S.versions[0].id;
        var on = S.viewId == null ? ver.id === latest : ver.id === S.viewId;
        html += '<button type="button" data-ver="' + ver.id + '" class="' + (on ? 'on' : '') + '">' + hhmmss(ver.at) + (ver.kind === 'full' ? '*' : '') + '</button>';
      }
      if (S.viewId != null) html += '<button type="button" class="btn ghost sm" data-ver="0">к последней</button>';
      html += '</div>';
    }
    if (ins && ins.status === 'running') html += '<div class="load">Собираем…</div>';
    else if (ins && ins.status === 'error') html += '<div class="error">Не получилось собрать итоги' + (ins.errors && ins.errors[0] && ins.errors[0].status === 401 ? ': ключ не принят' : '') + '</div>';
    else if (ins && ins.status === 'empty') html += '<div class="empty">За день мало речи для итогов.</div>';
    else if (!ins || ins.status === 'none') html += '<div class="empty">Итогов за этот день ещё нет.<br><button class="btn primary" style="margin-top:10px" data-a="build">Собрать итоги</button></div>';
    if (data) {
      for (var j = 0; j < flds.length; j++) {
        var f = flds[j]; var val = data[f.key]; if (val == null) continue;
        if (f.key === 'summary') { html += '<p style="font-size:14px;line-height:1.5;margin:8px 0">' + esc(val) + '</p>'; }
        else if (f.key === 'mood') {
          if (val.label || val.energy) html += '<div class="mood">' + (val.label ? 'состояние: <b>' + esc(val.label) + '</b>' : '') + (val.energy ? ' · энергия: <b>' + val.energy + '/5</b>' : '') + '</div>';
        }
        else if (f.key === 'quote') { if (val) html += '<div class="q">«' + esc(val) + '»</div>'; }
        else if (f.kind === 'list' && val.length) {
          html += '<div class="sec' + (f.key === 'tasks' ? ' tasks' : '') + '"><h3>' + esc(f.label) + '</h3><ul>';
          for (var k = 0; k < val.length; k++) {
            var it = val[k], done = !!S.tasksDay[it];
            if (f.key === 'tasks') html += '<li class="' + (done ? 'done' : '') + '"><label><input type="checkbox" data-task="' + esc(it) + '"' + (done ? ' checked' : '') + '><span>' + esc(it) + '</span></label></li>';
            else html += '<li>' + esc(it) + '</li>';
          }
          html += '</ul></div>';
        } else if (f.kind === 'text' && val) {
          html += '<div class="sec"><h3>' + esc(f.label) + '</h3><p style="margin:4px 0;font-size:13px;color:var(--text)">' + esc(val) + '</p></div>';
        }
      }
      if (ins && ins.status === 'ok' && data) {
        var m = S.versions.length ? S.versions[0] : null;
        html += '<div class="small" style="margin-top:14px;border-top:1px solid var(--line);padding-top:8px">собрано ' + hhmmss(ins.at) + ' ' + esc(ins.model || '') + '</div>';
      }
    }
    host.innerHTML = html || '<div class="empty">Загружаю…</div>';
    var btns = host.querySelectorAll('[data-a]');
    for (var b = 0; b < btns.length; b++) btns[b].onclick = function () {
      var a = this.getAttribute('data-a');
      if (a === 'build') buildInsights(false); else if (a === 'full') buildInsights(true); else if (a === 'incr') buildInsights(false);
    };
    var vers = host.querySelectorAll('[data-ver]');
    for (var v = 0; v < vers.length; v++) vers[v].onclick = function () { var id = parseInt(this.getAttribute('data-ver'), 10); S.viewId = id === 0 ? null : id; renderInsights(); };
    var cbs = host.querySelectorAll('[data-task]');
    for (var c = 0; c < cbs.length; c++) cbs[c].onchange = function () {
      var t = this.getAttribute('data-task'); var done = this.checked;
      S.tasksDay[t] = done; renderInsights();
      post('/api/tasks', { date: S.date, text: t, done: done }).catch(function (e) { toast('Не сохранилось: ' + e.message); loadInsights(); });
    };
  }

  // ---------- search + ask ----------
  function renderSearch() {
    var host = $('tab-search');
    var html = '<div style="display:flex;margin-bottom:6px"><input class="inp" id="searchBox" type="search" placeholder="поиск по дням" aria-label="Поиск" value="' + esc(S.searchQ) + '"></div>' +
      '<div class="chips">';
    var periods = [[0, 'всё время'], [1, 'сегодня'], [7, '7 дней'], [30, '30 дней']];
    for (var i = 0; i < periods.length; i++) html += '<button type="button" class="chip' + (S.searchDays === periods[i][0] ? ' on' : '') + '" data-days="' + periods[i][0] + '">' + periods[i][1] + '</button>';
    html += '</div><div style="display:flex;margin-bottom:8px"><button class="btn sage" id="askBtn" type="button"' + (S.askLoading || S.searchQ.trim().length < 2 ? ' disabled' : '') + '>' + (S.askLoading ? 'Думаю…' : 'Спросить архив') + '</button></div>';
    if (S.ask) {
      html += '<div class="answer">' + esc(S.ask.answer || S.ask.error || '');
      if (S.ask.sources && S.ask.sources.length) {
        html += '<div class="src">Источники:';
        for (var s = 0; s < S.ask.sources.length; s++) {
          var src = S.ask.sources[s];
          html += '<a href="#" data-jump-date="' + src.date + '" data-jump-t="' + src.t + '">' + src.date + ' ' + src.t + ' — ' + esc(src.text) + '</a>';
        }
        html += '</div>';
      }
      html += '</div>';
    }
    if (S.searchQ.trim().length < 2) html += '<div class="empty">Введите хотя бы два слова или буквы. Поиск понимает русские окончания.</div>';
    else if (!S.searchHits.length) html += '<div class="load">' + (S.searchStatus === 'loading' ? 'ищу…' : 'Ничего не нашлось.') + '</div>';
    else {
      html += '<div class="strip">«' + esc(S.searchQ) + '» · ' + S.searchHits.length + ' из ' + S.searchTotal + '</div>';
      for (var h = 0; h < S.searchHits.length; h++) {
        var hit = S.searchHits[h];
        html += '<div class="result"><a href="#" class="go" data-jump-date="' + hit.date + '" data-jump-t="' + hit.t + '"><span class="meta">' + hit.date.slice(8) + '.' + hit.date.slice(5, 7) + ' ' + hit.t + '</span>' + esc(hit.text) + '</a></div>';
      }
      if (S.searchHits.length < S.searchTotal) html += '<div style="text-align:center;padding:12px 0"><button class="btn" id="moreHits" type="button">показать ещё</button></div>';
    }
    host.innerHTML = html;
    var box = $('searchBox');
    box.oninput = function () { S.searchQ = this.value; clearTimeout(S.searchTimer); S.searchTimer = setTimeout(function () { runSearch(true); }, 450); };
    box.onkeydown = function (e) { if (e.key === 'Enter') { clearTimeout(S.searchTimer); runSearch(true); box.blur(); } };
    var chips = host.querySelectorAll('[data-days]');
    for (var c = 0; c < chips.length; c++) chips[c].onclick = function () { S.searchDays = parseInt(this.getAttribute('data-days'), 10); S.searchHits = []; runSearch(true); };
    $('askBtn').onclick = askArchive;
    var mh = $('moreHits'); if (mh) mh.onclick = function () { runSearch(false); };
    var jumps = host.querySelectorAll('[data-jump-date]');
    for (var j = 0; j < jumps.length; j++) jumps[j].onclick = function (ev) {
      ev.preventDefault(); var d = this.getAttribute('data-jump-date'), t = this.getAttribute('data-jump-t');
      S.jumpT = t; S.date = d; S.feed = []; S.offset = 0; S.total = 0; S.lastSig = ''; S.tab = 'feed';
      renderTabs(); renderDate(); loadFeed(true).then(function () { jumpToTime(t, d); });
    };
  }
  function runSearch(reset) {
    var q = S.searchQ.trim(); if (q.length < 2) { S.searchHits = []; S.searchTotal = 0; renderSearch(); return; }
    var gen = ++S.searchGen; S.searchStatus = 'loading'; if (reset) { S.searchHits = []; S.searchTotal = 0; }
    if (reset) renderSearch();
    var url = '/api/search?q=' + encodeURIComponent(q) + '&offset=' + (reset ? 0 : S.searchHits.length) + '&limit=50&tz=' + S.tz + (S.searchDays ? '&days=' + S.searchDays : '');
    api(url).then(function (d) {
      if (gen !== S.searchGen) return;
      S.searchHits = reset ? d.hits : S.searchHits.concat(d.hits); S.searchTotal = d.total; S.searchStatus = 'ok';
      if (S.tab === 'search') renderSearch();
    }).catch(function (e) { if (gen === S.searchGen) { S.searchStatus = 'error'; toast('Поиск не ответил'); } });
  }
  function askArchive() {
    var q = S.searchQ.trim(); if (q.length < 2 || S.askLoading) return;
    S.askLoading = true; S.ask = null; renderSearch();
    post('/api/ask', { q: q }).then(function (res) { S.ask = res; })
      .catch(function (e) { S.ask = { answer: 'Не удалось спросить: ' + e.message }; })
      .then(function () { S.askLoading = false; if (S.tab === 'search') renderSearch(); });
  }
  function jumpToTime(t, d) {
    if (!t) return;
    var target = S.feed.findIndex(function (x) { return x.t === t; });
    if (target < 0) { toast('Фраза ' + t + ' ещё не загружена — нажми «показать ещё»'); return; }
    setTimeout(function () {
      var row = $('feed').querySelector('.row[data-i="' + target + '"]');
      if (row) { row.scrollIntoView({ block: 'center' }); row.style.background = 'rgba(226,103,76,.12)'; setTimeout(function () { row.style.background = ''; }, 2500); }
    }, 80);
  }

  // ---------- more: review, all tasks, settings ----------
  function renderMore() {
    var host = $('tab-more');
    var html = '';
    html += '<div class="sec" style="border-top:0;padding-top:2px"><h3>Обзор</h3><div class="chips">' +
      '<button type="button" class="chip' + (S.reviewDays === 7 ? ' on' : '') + '" data-rdays="7">7 дней</button>' +
      '<button type="button" class="chip' + (S.reviewDays === 30 ? ' on' : '') + '" data-rdays="30">30 дней</button></div><div id="reviewBox">' +
      (S.review ? renderReview(S.review) : '<div class="load">Нажми «7 дней» или «30 дней»</div>') + '</div></div>';
    html += '<div class="sec"><h3>Все задачи</h3><div id="allTasksBox">';
    if (!S.allTasks.length) html += '<div class="load">Загружаю…</div>';
    else {
      var open = S.allTasks.filter(function (t) { return !t.done; }), done = S.allTasks.filter(function (t) { return t.done; });
      if (!open.length) html += '<div class="small" style="padding:6px 0">Открытых задач нет.</div>';
      for (var i = 0; i < open.length; i++) html += allTaskRow(open[i]);
      if (done.length) html += '<div class="small" style="margin-top:8px">Выполнено: ' + done.length + '</div>';
      for (var j = 0; j < Math.min(done.length, 10); j++) html += allTaskRow(done[j]);
    }
    html += '</div></div>';
    html += '<div class="sec"><h3>Настройки итогов</h3><div id="settingsBox">' + (S.settingsOpen ? renderSettings() : '<button class="btn" id="openSettings" type="button">Структура и промпты</button>') + '</div></div>';
    host.innerHTML = html;
    var rds = host.querySelectorAll('[data-rdays]');
    for (var r = 0; r < rds.length; r++) rds[r].onclick = function () { S.reviewDays = parseInt(this.getAttribute('data-rdays'), 10); loadReview(); };
    var tgs = host.querySelectorAll('[data-gtask]');
    for (var t = 0; t < tgs.length; t++) tgs[t].onclick = function () {
      var idx = parseInt(this.getAttribute('data-gtask'), 10); var task = S.allTasks[idx]; if (!task) return;
      var done = !task.done;
      post('/api/tasks', { text: task.text, done: done, global: true }).then(function () { task.done = done; S.allTasks.sort(function (a, b) { return (a.done ? 1 : 0) - (b.done ? 1 : 0); }); renderMore(); if (S.ins) loadInsights(); })
        .catch(function (e) { toast('Не сохранилось: ' + e.message); });
    };
    var os = $('openSettings'); if (os) os.onclick = openSettings;
    bindSettings(host);
  }
  function allTaskRow(t) {
    var i = S.allTasks.indexOf(t);
    return '<div class="row" style="border-bottom:1px solid var(--line2)"><label class="chk" style="flex:1;align-items:flex-start;min-height:40px;padding:6px 0"><input type="checkbox" data-gtask="' + i + '"' + (t.done ? ' checked' : '') + '><span style="font-size:13px;' + (t.done ? 'color:var(--muted);text-decoration:line-through' : 'color:var(--text)') + '">' + esc(t.text) + '<br><span class="small">' + t.dates.map(function (d) { return d.slice(8) + '.' + d.slice(5, 7); }).join(', ') + '</span></span></label></div>';
  }
  function loadAllTasks() {
    return api('/api/tasks/all').then(function (d) { S.allTasks = d.tasks || []; if (S.tab === 'more') renderMore(); })
      .catch(function () { if (S.tab === 'more') renderMore(); });
  }
  function loadReview() {
    S.review = null; if (S.tab === 'more') renderMore();
    api('/api/review?days=' + S.reviewDays + '&end=' + encodeURIComponent(S.date || '')).then(function (d) { S.review = d; if (S.tab === 'more') renderMore(); })
      .catch(function (e) { S.review = { error: e.message }; if (S.tab === 'more') renderMore(); });
  }
  function renderReview(r) {
    if (!r) return '';
    if (r.error) return '<div class="error">' + esc(r.error) + '</div>';
    if (!r.dates || !r.dates.length) return '<div class="small" style="padding:6px 0">За этот период ещё нет собранных итогов.</div>';
    var html = '<div class="small" style="padding:4px 0">' + r.from.slice(8) + '.' + r.from.slice(5, 7) + ' — ' + r.to.slice(8) + '.' + r.to.slice(5, 7) + ' · дней с итогами: ' + r.dates.length + '</div>';
    if (r.mood && ((r.mood.top && r.mood.top.length) || r.mood.energyAvg != null)) {
      html += '<div class="mood">' + (r.mood.top && r.mood.top.length ? 'настроение: <b>' + esc(r.mood.top[0].text) + '</b>' : '') + (r.mood.energyAvg != null ? ' · энергия: <b>' + r.mood.energyAvg + '/5</b>' : '') + '</div>';
    }
    if (r.tasks && r.tasks.total) html += '<div class="small" style="margin-top:4px">задачи: сделано ' + r.tasks.done + ' из ' + r.tasks.total + '</div>';
    var groups = [['задачи', r.tasks ? r.tasks.open : []], ['темы', r.topics], ['люди', r.people], ['места', r.places], ['деньги', r.money], ['здоровье', r.health], ['обещания', r.promises], ['открытые вопросы', r.open], ['необычное', r.curious]];
    for (var i = 0; i < groups.length; i++) {
      var name = groups[i][0], list = groups[i][1] || [];
      if (!list.length) continue;
      html += '<div class="sec" style="margin-top:8px;padding-top:8px"><h3>' + name + '</h3><ul>';
      for (var j = 0; j < list.length; j++) {
        var it = list[j]; var text = typeof it === 'string' ? it : it.text; var cnt = typeof it === 'object' && it.count > 1 ? ' <span class="small">· ' + it.count + ' дн.</span>' : '';
        html += '<li>' + esc(text) + cnt + '</li>';
      }
      html += '</ul></div>';
    }
    return html;
  }
  function openSettings() {
    api('/api/settings').then(function (d) {
      S.fields = d.config.fields; S.defaults = d.defaults; S.prompts = d.config.prompts; S.settingsOpen = true; renderMore();
    }).catch(function (e) { toast('Настройки не загрузились: ' + e.message); });
  }
  function renderSettings() {
    var html = '';
    for (var i = 0; i < S.fields.length; i++) {
      var f = S.fields[i]; var core = S.defaults.fields.some(function (x) { return x.key === f.key; });
      html += '<div class="fld" data-fi="' + i + '">' +
        '<div class="sub"><label class="chk" style="margin:0"><input type="checkbox" data-f="enabled"' + (f.enabled ? ' checked' : '') + (f.key === 'summary' ? ' disabled' : '') + '>' + (f.key === 'summary' ? 'сводка (обязательна)' : 'включён') + '</label>' +
        '<span class="small">' + esc(f.key) + ' · ' + (f.kind === 'list' ? 'список' : f.kind === 'mood' ? 'настроение' : 'текст') + '</span>' +
        (!core ? '<button type="button" class="btn sm red" data-fdel="' + i + '">удалить</button>' : '') + '</div>' +
        '<label>название<input type="text" class="inp" data-f="label" maxlength="40" value="' + esc(f.label) + '"></label>' +
        '<label>подсказка для модели<textarea class="inp" data-f="hint" rows="2" maxlength="400">' + esc(f.hint) + '</textarea></label>' +
        '<div class="sub">' + (f.kind === 'list' ? '<label style="margin:0">макс. пунктов<input type="number" class="inp" data-f="max" min="1" max="12" style="width:70px" value="' + f.max + '"></label>' : '') +
        '<label style="margin:0">блок<select class="inp" data-f="place" style="width:130px"><option value="main"' + (f.place === 'main' ? ' selected' : '') + '>основной</option><option value="extra"' + (f.place === 'extra' ? ' selected' : '') + '>прочее</option></select></label></div>' +
        '</div>';
    }
    html += '<div class="sub"><button type="button" class="btn sm" id="addField">добавить раздел</button><button type="button" class="btn sm ghost" id="resetFields">стандартная структура</button></div>';
    var pnames = [['system', 'Основной промпт'], ['incremental', 'Дополнение (новые фразы)'], ['merge', 'Сведение частей']];
    for (var p = 0; p < pnames.length; p++) html += '<label class="small" style="display:block;margin-top:10px">' + pnames[p][1] + '<textarea class="inp" data-prompt="' + pnames[p][0] + '" rows="' + (pnames[p][0] === 'system' ? 9 : 6) + '" maxlength="8000" spellcheck="false" style="font:12px/1.45 ui-monospace,Consolas,monospace">' + esc(S.prompts[pnames[p][0]]) + '</textarea></label>';
    html += '<div class="sub" style="margin-top:8px"><button type="button" class="btn primary" id="saveSettings"' + (S.settingsBusy ? ' disabled' : '') + '>' + (S.settingsBusy ? 'Сохраняю…' : 'Сохранить') + '</button><button type="button" class="btn" id="saveRebuild"' + (S.settingsBusy ? ' disabled' : '') + '>Сохранить и пересобрать</button><button type="button" class="btn ghost" id="closeSettings">Закрыть</button></div>' +
      '<div class="small" style="margin-top:6px">В промптах обязательны вставки {fields} или {schema}.</div>';
    return html;
  }
  function bindSettings(host) {
    if (!S.settingsOpen) return;
    var box = $('settingsBox'); if (!box) return;
    var inputs = box.querySelectorAll('[data-f]');
    for (var i = 0; i < inputs.length; i++) inputs[i].oninput = inputs[i].onchange = function () {
      var fldEl = this.closest('.fld'); var f = S.fields[parseInt(fldEl.getAttribute('data-fi'), 10)]; var prop = this.getAttribute('data-f');
      if (prop === 'enabled') f.enabled = this.checked;
      else if (prop === 'max') f.max = parseInt(this.value, 10) || 5;
      else f[prop] = this.value;
    };
    var pinputs = box.querySelectorAll('[data-prompt]');
    for (var p = 0; p < pinputs.length; p++) pinputs[p].oninput = function () { S.prompts[this.getAttribute('data-prompt')] = this.value; };
    var dels = box.querySelectorAll('[data-fdel]');
    for (var d = 0; d < dels.length; d++) dels[d].onclick = function () { S.fields.splice(parseInt(this.getAttribute('data-fdel'), 10), 1); renderMore(); };
    $('addField').onclick = function () {
      var label = prompt('Название нового раздела:', 'Новый раздел'); if (!label) return;
      var key = prompt('Ключ латиницей (например gratitude):', 'section_1'); if (!key) return;
      S.fields.push({ key: key.toLowerCase().replace(/[^a-z0-9_]/g, '_'), label: label, kind: 'list', hint: 'что сюда записывать', max: 5, enabled: true, place: 'extra', checkboxes: false });
      renderMore();
    };
    $('resetFields').onclick = function () { S.fields = JSON.parse(JSON.stringify(S.defaults.fields)); S.prompts = JSON.parse(JSON.stringify(S.defaults.prompts)); renderMore(); };
    $('closeSettings').onclick = function () { S.settingsOpen = false; renderMore(); };
    $('saveSettings').onclick = function () { saveSettings(false); };
    $('saveRebuild').onclick = function () { saveSettings(true); };
  }
  function saveSettings(rebuild) {
    if (S.settingsBusy) return;
    S.settingsBusy = true; renderMore();
    post('/api/settings', { config: { fields: S.fields, prompts: S.prompts } }).then(function (res) {
      S.fields = res.config.fields; S.prompts = res.config.prompts; S.settingsBusy = false; S.settingsOpen = false;
      if (rebuild) buildInsights(true);
      loadInsights(); toast('Настройки сохранены');
      renderMore();
    }).catch(function (e) { S.settingsBusy = false; renderMore(); toast('Не сохранилось: ' + e.message); });
  }

  // ---------- tabs / poll ----------
  function renderTabs() {
    var b = $('tabs').querySelectorAll('button');
    for (var i = 0; i < b.length; i++) b[i].classList.toggle('on', b[i].getAttribute('data-tab') === S.tab);
    var ids = ['feed', 'insights', 'search', 'more'];
    for (var j = 0; j < ids.length; j++) $('tab-' + ids[j]).classList.toggle('hidden', ids[j] !== S.tab);
    $('datebar').classList.toggle('hidden', S.tab === 'more');
  }
  function switchTab(tab) {
    S.tab = tab; renderTabs();
    if (tab === 'feed') { if (!S.feed.length) loadFeed(true); else renderFeed(); }
    else if (tab === 'insights') loadInsights();
    else if (tab === 'search') renderSearch();
    else if (tab === 'more') { renderMore(); loadAllTasks(); }
  }
  function poll() {
    var q = '/api/state?tz=' + S.tz + '&feed=0' + (S.date ? '&date=' + encodeURIComponent(S.date) : '');
    api(q).then(function (st) {
      S.st = st;
      var today = st.today || st.date;
      if (!S.today) S.today = today;
      if (!S.date) { S.date = today; renderDate(); loadFeed(true); }
      else if (today !== S.today) {
        var wasLive = S.date === S.today; S.today = today;
        if (wasLive) setDay(today); else renderDate();
      }
      if (st.date === S.date && S.tab === 'feed') {
        var last = st.segments + '|' + (st.last ? st.last.t + '|' + st.last.text : '');
        if (S.lastSig && last && last !== S.lastSig) {
          if (window.scrollY < 80 && S.offset <= 80) loadFeed(true, true); else showPill();
        }
        $('strip').textContent = 'речи ' + fmtDur(st.totalSec) + ' · ' + st.segments + ' фраз · мат ' + ((st.profanity && st.profanity.total) || 0);
      }
      renderStatus();
    }).catch(function () { S.st = null; renderStatus(); })
      .then(function () { clearTimeout(S.pollTimer); S.pollTimer = setTimeout(poll, document.hidden ? 15000 : 5000); });
  }
  $('tabs').onclick = function (ev) { var b = ev.target.closest('[data-tab]'); if (b) switchTab(b.getAttribute('data-tab')); };
  $('prevDay').onclick = function () { if (S.date) setDay(addDays(S.date, -1)); };
  $('nextDay').onclick = function () { if (S.date && S.date < S.today) setDay(addDays(S.date, 1)); };
  $('dayLabel').onclick = function () { if (S.today) setDay(S.today); };
  $('todayBtn').onclick = function () { if (S.today) setDay(S.today); };
  $('status').onclick = function () { poll(); };
  function wake() { if (!document.hidden) poll(); }
  window.addEventListener('focus', wake);
  window.addEventListener('online', wake);
  window.addEventListener('pageshow', wake);
  document.addEventListener('visibilitychange', wake);
  renderTabs(); renderDate(); poll();
})();
</script></body></html>"""
