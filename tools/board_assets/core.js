/* Ядро страницы доски 2.0 (H-114). Без сети: данные — файл board-data.js
   рядом со страницей, перечитывается вставкой тега <script> (fetch с file://
   браузеры запрещают). Состояние человека — вкладка, строка поиска, фильтры,
   раскрытые карточки, прокрутка — живёт в location.hash и sessionStorage и
   переживает и перечитывание данных, и перезагрузку страницы.

   Контракт фрагмента раздела (tools/board_assets/sections/<имя>.js):
     Board.register('<имя>', { render: function (container, data, ctx) {...} });
   ctx: mode ('read' — file://, 'serve' — локальный сервер H-124), canInput
   (поля ввода рисовать только при true), now (мс), el(tag, roles, text),
   cls(roles), ago(ms), filter(key, default), setFilter(key, value).
   Ввод (только при ctx.canInput, H-124): Board.submit(path, payload) — запрос
   к серверу ввода с токеном страницы, Promise {ok, error?, ...}; payload нет —
   чтение (GET). Board.inputForm(ctx, spec) — поле с кнопкой и строкой ответа
   сервера; черновик, ответ и фокус переживают перерисовку.
   Ответ на запись реестра (H-141) — Board.decisionAnswer(ctx, record, spec):
   запись снимка раздела «Решения» (number, kind, state, default, options,
   actions) -> кнопки вариантов, «Принять умолчание» / «Подтвердить» /
   «Оспорить» и поле своего ответа; без сервера — плашка с командой. Ответ
   сервера закрывает запись сразу: Board.applyDecided(record) накладывает его
   на запись снимка, пока снимок не догонит; ctx.refresh() перерисовывает раздел.
   Тот же компонент отвечает на карточку-предложение харнесса (H-144): запись
   вида 'предложение' (number — H-NNN, actions — accept/reject/own) ->
   «Принять», «Отклонить», «Записать свой ответ», запрос — /api/proposal.
   Поле записи accept_effect — что сделает «Принять» (сданное предложение —
   «готово», идея — «в очереди»): строка над кнопками и подсказка кнопки, в
   обоих режимах.
   Текст из данных — только через textContent/el(): он из файлов и
   произвольный. Элемент с атрибутом data-item участвует в поиске; <details
   data-key> сохраняет раскрытость. */
(function () {
  'use strict';
  var FROZEN_INTERVALS = 3;
  var body = document.body;
  var TEMPLATE = body.getAttribute('data-template') || '';
  var DATA_FILE = body.getAttribute('data-file') || 'board-data.js';
  // Значение — из настроек ([board] refresh_seconds) через атрибут страницы и
  // поле снимка; запасное — то же, что умолчание настроек (harness_config.py).
  var refreshSeconds = Number(body.getAttribute('data-refresh')) || 10;
  var mode = location.protocol === 'file:' ? 'read' : 'serve';
  var STORE = 'board-state:' + location.pathname;
  var RELOADED = 'board-reloaded:' + location.pathname;
  body.setAttribute('data-mode', mode);

  var renderers = {};
  var snapshot = null;
  var shownKey = null;
  var loadFailures = 0;
  var timer = null;
  var themeCache = {};
  var state = loadState();
  // Переход к узлу (H-140): прокрутить один раз — при переходе и первой
  // отрисовке после перечитывания; плановые перерисовки только подсвечивают.
  var focusPending = !!state.focus;
  // Сервер ввода (H-124) вписывает в отданную страницу токен запуска; без него
  // (file://) ввода нет вовсе. inputDown — последний запрос к серверу не дошёл.
  var tokenMeta = document.querySelector('meta[name="board-token"]');
  var TOKEN = tokenMeta ? tokenMeta.getAttribute('content') || '' : '';
  var MAX_TEXT = tokenMeta ? Number(tokenMeta.getAttribute('data-max-text')) || 0 : 0;
  var inputDown = false;

  function loadState() {
    var saved = {};
    try { saved = JSON.parse(sessionStorage.getItem(STORE) || '{}') || {}; } catch (e) { saved = {}; }
    var hash = new URLSearchParams(location.hash.replace(/^#/, ''));
    return {
      tab: hash.get('tab') || saved.tab || '',
      focus: hash.get('focus') || '',
      q: hash.has('q') ? hash.get('q') : (saved.q || ''),
      filters: saved.filters || {},
      open: saved.open || {},
      scroll: saved.scroll || {}
    };
  }

  function saveState() {
    try { sessionStorage.setItem(STORE, JSON.stringify(state)); } catch (e) { /* хранилище недоступно — остаётся hash */ }
    var params = new URLSearchParams();
    if (state.tab) params.set('tab', state.tab);
    if (state.focus) params.set('focus', state.focus);
    if (state.q) params.set('q', state.q);
    var hash = params.toString();
    if (location.hash.replace(/^#/, '') !== hash) {
      history.replaceState(null, '', hash ? '#' + hash : location.pathname + location.search);
    }
  }

  // Роль элемента -> классы: свой board-<роль> плюс классы, которые тема
  // назначает роли строкой в переменной --board-class-<роль>. Ядро имён
  // дизайн-системы проекта не знает: их приносит только слой темы.
  function themeClasses(role) {
    if (!(role in themeCache)) {
      var raw = getComputedStyle(document.documentElement).getPropertyValue('--board-class-' + role);
      themeCache[role] = raw.trim().replace(/^["']|["']$/g, '');
    }
    return themeCache[role];
  }

  function cls(roles) {
    return String(roles || '').split(/\s+/).filter(Boolean).map(function (role) {
      var extra = themeClasses(role);
      return 'board-' + role + (extra ? ' ' + extra : '');
    }).join(' ');
  }

  function el(tag, roles, text) {
    var node = document.createElement(tag);
    if (roles) node.className = cls(roles);
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function ago(ms) {
    var seconds = Math.max(0, Math.round((Date.now() - ms) / 1000));
    if (seconds < 90) return seconds + ' с назад';
    var minutes = Math.round(seconds / 60);
    if (minutes < 90) return minutes + ' мин назад';
    var hours = Math.round(minutes / 60);
    if (hours < 48) return hours + ' ч назад';
    return Math.round(hours / 24) + ' дн назад';
  }

  function sections() {
    return snapshot && snapshot.sections ? snapshot.sections : [];
  }

  function activeSection() {
    var list = sections();
    for (var i = 0; i < list.length; i++) if (list[i].name === state.tab) return list[i];
    return list[0] || null;
  }

  function context(section) {
    var filters = state.filters[section.name] || (state.filters[section.name] = {});
    return {
      mode: mode,
      canInput: mode === 'serve' && typeof window.Board.submit === 'function',
      now: Date.now(),
      el: el,
      cls: cls,
      ago: ago,
      go: go,
      refresh: function () { renderMain(true); },
      filter: function (key, fallback) { return key in filters ? filters[key] : fallback; },
      setFilter: function (key, value) { filters[key] = value; saveState(); renderMain(true); }
    };
  }

  function renderTabs() {
    var nav = document.getElementById('board-tabs');
    nav.textContent = '';
    nav.className = cls('tabs');
    var active = activeSection();
    sections().forEach(function (section) {
      var tab = el('button', 'tab', section.title);
      tab.type = 'button';
      tab.setAttribute('role', 'tab');
      tab.setAttribute('data-tab', section.name);
      tab.setAttribute('aria-selected', active && active.name === section.name ? 'true' : 'false');
      var count = section.data && typeof section.data.count === 'number' ? section.data.count : null;
      if (section.error) tab.appendChild(el('span', 'tab-count tab-error', '!'));
      else if (count !== null) tab.appendChild(el('span', 'tab-count', count));
      tab.addEventListener('click', function () {
        state.scroll[state.tab] = window.scrollY;
        state.tab = section.name;
        state.focus = '';
        saveState();
        renderTabs();
        renderMain(false);
        window.scrollTo(0, state.scroll[section.name] || 0);
      });
      nav.appendChild(tab);
    });
  }

  // Переход «сессия → агент» (H-140): вкладка `tab`, узел с data-focus=`focus`
  // раскрыт, в поле зрения и подсвечен. Записан в адресе (#tab=…&focus=…):
  // ссылка и перечитывание страницы ведут туда же, в том числе в file://.
  function go(tab, focus) {
    state.scroll[state.tab] = window.scrollY;
    state.tab = tab;
    state.focus = focus || '';
    focusPending = !!state.focus;
    saveState();
    renderTabs();
    renderMain(false);
  }

  function applyFocus(container) {
    if (!state.focus) return false;
    var target = null;
    container.querySelectorAll('[data-focus]').forEach(function (node) {
      if (!target && node.getAttribute('data-focus') === state.focus) target = node;
    });
    if (!target) return false;
    cls('focused').split(' ').forEach(function (name) { if (name) target.classList.add(name); });
    if (!focusPending) return false;
    focusPending = false;
    var parent = target.parentElement;
    while (parent) { if (parent.tagName === 'DETAILS') parent.open = true; parent = parent.parentElement; }
    target.scrollIntoView({block: 'center'});
    return true;
  }

  function notes(container, section) {
    if (section.error) {
      var failed = el('div', 'banner banner-error');
      failed.appendChild(el('span', 'banner-icon'));
      failed.appendChild(el('span', 'banner-body', 'Раздел не собран: ' + section.error));
      container.appendChild(failed);
    }
    if (section.incomplete && section.incomplete.length) {
      var box = el('div', 'incomplete');
      box.appendChild(el('span', 'overline', 'Раздел видит не всё'));
      var list = el('ul', 'incomplete-list');
      section.incomplete.forEach(function (line) { list.appendChild(el('li', null, line)); });
      box.appendChild(list);
      container.appendChild(box);
    }
  }

  function renderMain(keepScroll) {
    var main = document.getElementById('board-main');
    var y = window.scrollY;
    main.textContent = '';
    var section = activeSection();
    if (!section) {
      main.appendChild(el('p', 'empty', snapshot ? 'Разделов нет.' : 'Данных ещё нет.'));
      return;
    }
    state.tab = section.name;
    var container = el('section', 'section');
    container.setAttribute('data-section', section.name);
    container.setAttribute('role', 'tabpanel');
    notes(container, section);
    var renderer = renderers[section.name];
    if (!renderer) {
      if (!section.error) container.appendChild(el('p', 'empty', 'У раздела нет фрагмента отрисовки (board_assets/sections/' + section.name + '.js).'));
    } else if (section.data !== null && section.data !== undefined) {
      try {
        renderer.render(container, section.data, context(section));
      } catch (e) {
        var broken = el('div', 'banner banner-error');
        broken.appendChild(el('span', 'banner-icon'));
        broken.appendChild(el('span', 'banner-body', 'Отрисовка раздела упала: ' + e));
        container.appendChild(broken);
      }
    }
    main.appendChild(container);
    restoreOpen(container, section.name);
    applySearch();
    if (applyFocus(container)) return;
    if (keepScroll) window.scrollTo(0, y);
  }

  function restoreOpen(container, name) {
    container.querySelectorAll('details[data-key]').forEach(function (details) {
      var key = name + ':' + details.getAttribute('data-key');
      if (key in state.open) details.open = state.open[key];
      details.addEventListener('toggle', function () {
        state.open[key] = details.open;
        saveState();
      });
    });
  }

  function applySearch() {
    var query = (state.q || '').trim().toLowerCase();
    var main = document.getElementById('board-main');
    var items = main.querySelectorAll('[data-item]');
    var shown = 0;
    items.forEach(function (item) {
      var hit = !query || item.textContent.toLowerCase().indexOf(query) !== -1;
      item.hidden = !hit;
      if (hit) shown++;
    });
    var old = main.querySelector('.board-no-hits');
    if (old) old.remove();
    if (query && items.length && !shown) {
      main.appendChild(el('p', 'empty no-hits', 'Ничего не найдено по «' + state.q + '».'));
    }
  }

  function banner(kind, title, text) {
    var node = el('div', 'banner banner-' + kind);
    node.appendChild(el('span', 'banner-icon'));
    var text_ = el('span', 'banner-body');
    text_.appendChild(el('strong', 'banner-title', title));
    text_.appendChild(document.createTextNode(' ' + text));
    node.appendChild(text_);
    return node;
  }

  // Честность о свежести (H-004): возраст — от момента сборки снимка, а не от
  // перечитывания файла; три периода без новой сборки — «данные застыли».
  function tick() {
    var fresh = document.getElementById('board-fresh');
    var banners = document.getElementById('board-banners');
    banners.querySelectorAll('.board-banner').forEach(function (node) { node.remove(); });
    var frozen = false;
    if (!snapshot || !snapshot.generated) {
      frozen = true;
      fresh.className = cls('fresh chip-error');
      fresh.textContent = 'данных нет';
      banners.appendChild(banner('error', 'Снимка данных нет.', 'Файл ' + DATA_FILE + ' не прочитан — соберите его: python tools/board_page.py'));
    } else {
      var age = (Date.now() - snapshot.generated) / 1000;
      frozen = age > refreshSeconds * FROZEN_INTERVALS;
      fresh.className = cls(frozen ? 'fresh chip-error' : 'fresh chip-ok');
      fresh.textContent = 'данные ' + ago(snapshot.generated);
      fresh.title = 'снимок собран ' + new Date(snapshot.generated).toLocaleString('ru-RU');
      if (frozen) {
        banners.appendChild(banner('error', 'Данные застыли.', 'Снимок не обновлялся ' + ago(snapshot.generated).replace(' назад', '') + ' — дольше ' + FROZEN_INTERVALS + ' периодов по ' + refreshSeconds + ' с: хуки доски не срабатывают, сборка не идёт или вкладка спала. Собрать вручную: python tools/board_page.py'));
      }
    }
    if (snapshot && snapshot.failure) {
      banners.appendChild(banner('error', 'Сборка снимка упала ' + ago(snapshot.failure.at) + ':', snapshot.failure.text + '. Данные ниже — от предыдущей удачной сборки.'));
    }
    if (mode === 'serve' && inputDown) {
      banners.appendChild(banner('warn', 'Сервер ввода недоступен.', 'Чтение продолжается по последним данным, неотправленный текст полей сохранён. Отправка вернётся, когда сервер ответит: python tools/board_server.py'));
    }
    if (loadFailures > 0) {
      banners.appendChild(banner('warn', 'Файл данных не перечитан.', DATA_FILE + ' не загрузился ' + loadFailures + ' раз подряд — показаны прежние данные.'));
    }
    body.classList.toggle('is-frozen', frozen);
  }

  function accept(data) {
    if (!data || typeof data !== 'object') { loadFailures++; tick(); return; }
    loadFailures = 0;
    if (data.template && TEMPLATE && data.template !== TEMPLATE) {
      // Страница собрана по другому шаблону: перезагрузиться один раз — состояние
      // переживёт перезагрузку (hash, sessionStorage); не помогло — сказать.
      var tried = null;
      try { tried = sessionStorage.getItem(RELOADED); } catch (e) { tried = null; }
      if (tried !== data.template) {
        try { sessionStorage.setItem(RELOADED, data.template); } catch (e) { /* без хранилища — без повтора */ }
        state.scroll[state.tab] = window.scrollY;
        saveState();
        location.reload();
        return;
      }
    }
    snapshot = data;
    if (data.refresh_seconds && data.refresh_seconds !== refreshSeconds) {
      refreshSeconds = data.refresh_seconds;
      schedule();
    }
    var key = JSON.stringify([data.generated, data.failure]);
    if (key !== shownKey) {
      var first = shownKey === null;
      var focusing = focusPending;
      shownKey = key;
      renderTabs();
      renderMain(!first);
      if (first && !focusing) window.scrollTo(0, state.scroll[state.tab] || 0);
      renderFooter();
    }
    tick();
  }

  function renderFooter() {
    var footer = document.getElementById('board-footer');
    footer.textContent = '';
    footer.className = cls('footer muted');
    var line = 'Режим: ' + (mode === 'read' ? 'чтение (файл открыт напрямую, полей ввода нет)' : 'локальный сервер') +
      '. Данные перечитываются каждые ' + refreshSeconds + ' с; собрать вручную — python tools/board_page.py.';
    footer.appendChild(el('p', null, line));
    if (snapshot && snapshot.theme_missing && snapshot.theme_missing.length) {
      footer.appendChild(el('p', null, 'Тема: нет файлов ' + snapshot.theme_missing.join(', ') + ' — доска в нейтральном виде.'));
    }
  }

  // --- ввод через локальный сервер (H-124) ---------------------------------------
  // Ответ сервера — данные: в страницу попадает только через textContent.
  function submit(path, payload) {
    var init = { method: payload === undefined ? 'GET' : 'POST', headers: { 'X-Board-Token': TOKEN }, cache: 'no-store', credentials: 'same-origin' };
    if (payload !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(payload);
    }
    return fetch(path, init).then(function (response) {
      if (inputDown) { inputDown = false; tick(); }
      return response.json().then(function (data) {
        if (!data || typeof data !== 'object') data = { ok: false, error: 'сервер ответил ' + response.status + ' без объекта JSON' };
        if (!response.ok) data.ok = false;
        if (data.ok === false && !data.error) data.error = 'сервер ответил ' + response.status;
        return data;
      }, function () {
        return { ok: false, error: 'сервер ответил ' + response.status + ' не JSON' };
      });
    }, function (error) {
      inputDown = true;
      tick();
      return { ok: false, down: true, error: 'сервер ввода недоступен (' + error + ')' };
    });
  }

  // Поля ввода живут дольше узлов: раздел перерисовывается на каждом снимке.
  // Черновик, ответ сервера и фокус хранятся по ключу поля.
  var drafts = {};
  var focused = null;

  function inputForm(ctx, spec) {
    var key = spec.key;
    var draft = drafts[key] || (drafts[key] = { text: '', status: null, done: false, busy: false });
    var box = el('details', 'input-box');
    box.setAttribute('data-key', 'input:' + key);
    box.appendChild(el('summary', 'input-summary', spec.label));
    var form = el('form', 'input-form');
    form.setAttribute('data-input', key);
    var area = el('textarea', 'input-text');
    area.rows = spec.rows || 3;
    area.placeholder = spec.placeholder || '';
    area.setAttribute('aria-label', spec.label);
    if (MAX_TEXT) area.maxLength = MAX_TEXT;
    area.value = draft.text;
    area.disabled = draft.done;
    var row = el('div', 'input-row');
    var button = el('button', 'input-send', spec.button);
    button.type = 'submit';
    button.disabled = draft.done || draft.busy;
    var status = el('p', 'input-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    function show() {
      status.textContent = draft.status ? draft.status.text : (spec.hint || '');
      status.className = cls('input-status' + (draft.status ? ' input-' + draft.status.tone : ' muted'));
    }
    show();
    function remember() { focused = { key: key, start: area.selectionStart, end: area.selectionEnd }; }
    area.addEventListener('input', function () { draft.text = area.value; remember(); });
    area.addEventListener('focus', remember);
    area.addEventListener('keyup', remember);
    area.addEventListener('mouseup', remember);
    area.addEventListener('blur', function () {
      // Узел убран перерисовкой — фокус вернётся новому полю; ушёл сам — забыть.
      setTimeout(function () { if (document.contains(area) && focused && focused.key === key) focused = null; }, 0);
    });
    if (focused && focused.key === key) {
      var mark = focused;
      box.open = true;
      setTimeout(function () {
        if (!document.contains(area)) return;
        area.focus();
        try { area.setSelectionRange(mark.start, mark.end); } catch (e) { /* поле без выделения */ }
      }, 0);
    }
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      if (draft.busy || draft.done) return;
      var text = area.value;
      if (!text.trim()) { draft.status = { tone: 'error', text: 'Пусто — отправлять нечего.' }; show(); return; }
      draft.busy = true;
      button.disabled = true;
      draft.status = { tone: 'progress', text: 'Отправляю…' };
      show();
      submit(spec.path, spec.payload(text)).then(function (result) {
        draft.busy = false;
        if (result.ok) {
          draft.text = '';
          draft.done = !!spec.once;
          draft.status = { tone: result.warning ? 'warn' : 'ok', text: spec.describe(result) };
        } else {
          draft.status = { tone: 'error', text: 'Не отправлено: ' + result.error };
        }
        if (spec.onDone) spec.onDone(result);
        // Поле могло перерисоваться, пока шёл запрос: обновить живой узел по ключу.
        var live = document.querySelector('form[data-input="' + CSS.escape(key) + '"]');
        (live || form).__refresh();
      });
    });
    form.__refresh = function () {
      area.value = draft.text;
      area.disabled = draft.done;
      button.disabled = draft.done || draft.busy;
      show();
    };
    form.appendChild(area);
    row.appendChild(button);
    row.appendChild(status);
    form.appendChild(row);
    box.appendChild(form);
    return box;
  }

  // --- ответ на запись реестра одним действием (H-141) ---------------------------
  // Общий компонент: раздел «Решения» и карточка ждущего агента (H-142).
  // Ответ сервера хранится по номеру записи: запись закрыта на странице сразу,
  // снимок догонит позже. Тексты — данные, только textContent.
  var decided = {};
  var decidedOrder = [];
  var COMMAND = 'python tools/decisions.py ';

  function decidedState(status) {
    if (String(status).indexOf('отвечен') === 0) return 'answered';
    if (String(status).indexOf('принято умолчание') === 0) return 'defaulted';
    return 'unknown';
  }

  var PROPOSAL = 'предложение';

  function applyDecided(record) {
    var result = decided[record.number];
    if (!result || record.state !== 'open') return record;
    var copy = {};
    Object.keys(record).forEach(function (key) { copy[key] = record[key]; });
    copy.status = result.status;
    copy.record_number = result.number;
    copy.card_status = result.card_status || null;
    copy.state = decidedState(result.status);
    copy.answer = result.answer || null;
    copy.actions = [];
    copy.stale = false;
    copy.fresh = false;
    copy.to_confirm = false;
    copy.decided_here = true;
    return copy;
  }

  function decidedList() {
    return decidedOrder.map(function (number) { return decided[number]; });
  }

  function offlineCommands(record) {
    var lines = [];
    var acts = record.actions || [];
    if (record.kind === PROPOSAL) {
      var base = COMMAND + 'proposal ' + record.number + ' ';
      lines.push(['Принять', base + 'accept']);
      lines.push(['Отклонить', base + 'reject --words "…"']);
      lines.push(['Свой ответ', base + 'own --words "…"']);
      return lines;
    }
    if (record.kind === 'допущение') {
      if (acts.indexOf('confirm') !== -1) lines.push(['Подтвердить', COMMAND + 'default ' + record.number]);
      lines.push(['Оспорить', COMMAND + 'answer ' + record.number + ' --words "Оспорено: …"']);
      return lines;
    }
    lines.push(['Ответить', COMMAND + 'answer ' + record.number + ' --words "…"']);
    if (acts.indexOf('default') !== -1) lines.push(['Принять умолчание', COMMAND + 'default ' + record.number]);
    return lines;
  }

  function decisionAnswer(ctx, record, spec) {
    spec = spec || {};
    var mark = spec.mark || function (node) { return node; };
    var box = el('div', 'decide');
    box.setAttribute('data-decide', record.number);
    var acts = record.actions || [];
    var options = record.options || [];
    // Что сделает «Принять» (H-144, решение владельца 7.12.2026): сданное
    // предложение станет «готово», идея встанет в очередь — видно до нажатия.
    var effect = record.kind === PROPOSAL && record.accept_effect ? record.accept_effect : null;
    function effectLine() {
      var line = el('p', 'decide-effect muted', effect);
      line.setAttribute('data-effect', '');
      return line;
    }
    if (!ctx.canInput) {
      // file:// — писать на диск страница не может: плашка и команда.
      box.className = cls('decide decide-offline');
      box.appendChild(el('p', 'decide-offline-title', 'Ответ с доски — только через сервер ввода: python tools/board_server.py'));
      if (options.length) {
        var plain = el('ul', 'decide-option-list');
        options.forEach(function (option) {
          var item = el('li', 'decide-option-item');
          item.appendChild(mark(el('span', 'decide-option-text', option.key + '. ' + option.text)));
          item.appendChild(mark(el('span', 'decide-cost muted', 'цена: ' + option.cost)));
          plain.appendChild(item);
        });
        box.appendChild(plain);
      }
      if (effect) box.appendChild(effectLine());
      offlineCommands(record).forEach(function (pair) {
        var line = el('p', 'decide-command');
        line.appendChild(document.createTextNode(pair[0] + ': '));
        line.appendChild(el('code', 'code', pair[1]));
        box.appendChild(line);
      });
      return box;
    }
    var key = 'decide:' + record.number;
    var draft = drafts[key] || (drafts[key] = { text: '', status: null, busy: false });
    var assumption = record.kind === 'допущение';
    var proposal = record.kind === PROPOSAL;
    var area = el('textarea', 'input-text decide-text');
    area.rows = 2;
    area.placeholder = proposal
      ? 'Ответ дословно: к «Принять» — уточнение, к «Отклонить» — причина (необязательно); свой ответ — обязательно'
      : assumption
      ? 'Возражение — обязательно, чтобы оспорить: оно запишется ответом и уйдёт исполнителю'
      : (options.length ? 'Свой ответ — или уточнение к варианту: допишется к нему' : 'Свой ответ дословно');
    area.setAttribute('aria-label', (assumption ? 'Возражение к ' : 'Ответ на ') + record.number);
    area.setAttribute('data-input', key);
    if (MAX_TEXT) area.maxLength = MAX_TEXT;
    area.value = draft.text;
    var status = el('p', 'input-status decide-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    var buttons = [];
    function show() {
      status.textContent = draft.status ? draft.status.text : '';
      status.className = cls('input-status decide-status' + (draft.status ? ' input-' + draft.status.tone : ' muted'));
      buttons.forEach(function (b) { b.disabled = draft.busy; });
    }
    function remember() { focused = { key: key, start: area.selectionStart, end: area.selectionEnd }; }
    area.addEventListener('input', function () { draft.text = area.value; remember(); });
    area.addEventListener('focus', remember);
    area.addEventListener('keyup', remember);
    area.addEventListener('blur', function () {
      setTimeout(function () { if (document.contains(area) && focused && focused.key === key) focused = null; }, 0);
    });
    if (focused && focused.key === key) {
      var at = focused;
      setTimeout(function () {
        if (!document.contains(area)) return;
        area.focus();
        try { area.setSelectionRange(at.start, at.end); } catch (e) { /* поле без выделения */ }
      }, 0);
    }
    function send(payload, needsText, emptyText) {
      if (draft.busy) return;
      var text = area.value;
      if (needsText && !text.trim()) { draft.status = { tone: 'error', text: emptyText }; show(); return; }
      // Предложение (H-144) — карточка, а не запись реестра: свой путь сервера.
      if (proposal) payload.card = record.number; else payload.number = record.number;
      payload.words = text;
      draft.busy = true;
      draft.status = { tone: 'progress', text: 'Отправляю…' };
      show();
      submit(proposal ? '/api/proposal' : '/api/decide', payload).then(function (result) {
        draft.busy = false;
        if (result.ok) {
          draft.text = '';
          draft.status = null;
          if (!decided[record.number]) decidedOrder.push(record.number);
          decided[record.number] = result;
          if (spec.onDone) spec.onDone(result);
          ctx.refresh();
          return;
        }
        draft.status = { tone: 'error', text: 'Не записано: ' + result.error };
        var live = document.querySelector('[data-decide="' + CSS.escape(record.number) + '"]');
        if (live && live.__show) live.__show(); else show();
      });
    }
    function button(roles, label, onClick) {
      var b = el('button', roles, label);
      b.type = 'button';
      b.addEventListener('click', onClick);
      buttons.push(b);
      return b;
    }
    if (!assumption && acts.indexOf('option') !== -1 && options.length) {
      var list = el('div', 'decide-options');
      list.setAttribute('role', 'group');
      list.setAttribute('aria-label', 'Варианты ответа на ' + record.number);
      options.forEach(function (option) {
        var b = button('decide-option', null, function () { send({ action: 'option', option: option.key }, false); });
        b.setAttribute('data-option', option.key);
        b.appendChild(mark(el('span', 'decide-option-text', option.key + '. ' + option.text)));
        b.appendChild(mark(el('span', 'decide-cost', 'цена: ' + option.cost)));
        list.appendChild(b);
      });
      box.appendChild(list);
    }
    if (effect) box.appendChild(effectLine());
    box.appendChild(area);
    var row = el('div', 'input-row decide-row');
    if (proposal) {
      if (acts.indexOf('accept') !== -1) {
        var take = button('input-send decide-accept', 'Принять', function () { send({ action: 'accept' }, false); });
        if (effect) take.title = effect;
        row.appendChild(take);
      }
      if (acts.indexOf('reject') !== -1) row.appendChild(button('decide-secondary decide-reject', 'Отклонить', function () { send({ action: 'reject' }, false); }));
      if (acts.indexOf('own') !== -1) row.appendChild(button('decide-secondary decide-own', 'Записать свой ответ', function () { send({ action: 'own' }, true, 'Пусто — свой ответ пишется в поле.'); }));
    } else if (assumption) {
      if (acts.indexOf('confirm') !== -1) row.appendChild(button('input-send decide-confirm', 'Подтвердить', function () { send({ action: 'confirm' }, false); }));
      if (acts.indexOf('dispute') !== -1) row.appendChild(button('decide-secondary decide-dispute', 'Оспорить', function () { send({ action: 'dispute' }, true, 'Оспорить без возражения нельзя — напишите, что не так.'); }));
    } else {
      if (acts.indexOf('own') !== -1) row.appendChild(button('input-send decide-own', 'Записать свой ответ', function () { send({ action: 'own' }, true, 'Пусто — свой ответ пишется в поле.'); }));
      if (acts.indexOf('default') !== -1) {
        var accept = button('decide-secondary decide-default', 'Принять умолчание', function () { send({ action: 'default' }, false); });
        accept.title = 'Умолчание: ' + (record.default || '');
        row.appendChild(accept);
      }
    }
    row.appendChild(status);
    box.appendChild(row);
    box.__show = show;
    show();
    return box;
  }

  function reload() {
    if (mode === 'serve' && TOKEN) submit('/api/ping');
    var script = document.createElement('script');
    script.src = DATA_FILE + '?t=' + Date.now();
    script.onload = function () { script.remove(); accept(window.__BOARD__); };
    script.onerror = function () { script.remove(); loadFailures++; tick(); };
    document.head.appendChild(script);
  }

  function schedule() {
    if (timer) clearInterval(timer);
    timer = setInterval(reload, refreshSeconds * 1000);
  }

  window.Board = {
    mode: mode,
    // Отправка формы на локальный сервер ввода (H-124) — назначается ниже только
    // в режиме сервера; в режиме чтения (file://) её нет, и разделы полей ввода
    // не рисуют (ctx.canInput).
    submit: null,
    inputForm: null,
    // Ответ на запись реестра (H-141) — в обоих режимах: без сервера — плашка.
    decisionAnswer: decisionAnswer,
    applyDecided: applyDecided,
    decidedList: decidedList,
    register: function (name, renderer) { renderers[name] = renderer; },
    reload: reload,
    start: function () {
      var search = document.getElementById('board-search');
      search.className = cls('search');
      document.getElementById('board-bar').className = cls('bar');
      body.className = cls('page');
      search.value = state.q || '';
      search.addEventListener('input', function () {
        state.q = search.value;
        saveState();
        applySearch();
      });
      window.addEventListener('scroll', function () { state.scroll[state.tab] = window.scrollY; });
      window.addEventListener('pagehide', saveState);
      // Ссылка с другим #tab=…&q=… на ту же страницу — без перезагрузки.
      window.addEventListener('hashchange', function () {
        var next = loadState();
        if (next.tab === state.tab && next.q === state.q && next.focus === state.focus) return;
        state.tab = next.tab;
        state.q = next.q;
        state.focus = next.focus;
        focusPending = !!next.focus;
        search.value = state.q || '';
        saveState();
        renderTabs();
        renderMain(false);
      });
      document.addEventListener('visibilitychange', function () { if (!document.hidden) { tick(); reload(); } });
      reload();
      schedule();
      setInterval(tick, 1000);
      tick();
    }
  };
  // Режим сервера с токеном — ввод есть; file:// — Board.submit остаётся null.
  if (mode === 'serve' && TOKEN) {
    window.Board.submit = submit;
    window.Board.inputForm = inputForm;
  }
})();

/* Общий компонент карточки задачи (H-119; им же пользуется раздел «Роадмап
   харнесса» H-120): подсказка полосы Ганта и карточка раздела — одна разметка.
     Board.card(ctx, spec) -> <article class="board-card">
   spec: id, title, tone ('ok'|'progress'|'warn'|'error'|'accent'|''), state
   (подпись статуса), text (описание целиком), meta ([[подпись, значение]],
   пустые значения пропускаются), dod (текст раздела «Критерий приёмки»),
   dodMissing (true — dod есть пояснение «DoD: карточки нет», а не таблица),
   dodCollapsed (true — DoD раскрытием <details data-key="dod:<id>">; пояснение
   dodMissing раскрытием не прячется). Для карточки в сетке раздела (H-120,
   сведено интеграцией волны 4) — необязательные: framed (true — карточка в
   рамке того же вида, что подсказка Ганта), chips ([[тон, подпись]] — пометки
   после статуса), links ([[подпись, адрес]] — ссылки справа в шапке), третий
   элемент пары meta ({roles, title} — роли значения и подсказка), extra (узлы
   раздела между meta и DoD). Без них разметка та же, что у подсказки H-119.
     Board.richText(ctx, text) -> узел: таблицы Markdown (| … |, «\|» — черта
   внутри ячейки) — таблицей, строки «* »/«- » — списком, прочее — абзацами,
   `код` — <code>. Только textContent: текст карточек произвольный. */
(function () {
  'use strict';

  function inline(ctx, node, text) {
    String(text).split(/(`[^`]+`)/).forEach(function (part) {
      if (!part) return;
      if (part.length > 1 && part.charAt(0) === '`' && part.charAt(part.length - 1) === '`') {
        node.appendChild(ctx.el('code', 'card-code', part.slice(1, -1)));
      } else {
        node.appendChild(document.createTextNode(part.replace(/\*\*/g, '')));
      }
    });
    return node;
  }

  // «\|» — черта внутри ячейки (так её пишут в Markdown), а не граница.
  function cells(line) {
    var trimmed = line.trim().replace(/\\\|/g, '\u0000').replace(/^\|/, '').replace(/\|$/, '');
    return trimmed.split('|').map(function (cell) { return cell.trim().replace(/\u0000/g, '|'); });
  }

  function richText(ctx, text) {
    var root = ctx.el('div', 'card-rich');
    var lines = String(text || '').split(/\r?\n/);
    var i = 0;
    while (i < lines.length) {
      var line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (/^\s*\|/.test(line)) {
        var block = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) block.push(lines[i++]);
        var rows = block.filter(function (row) { return !/^\s*\|[\s:|-]+\|?\s*$/.test(row); });
        var wrap = ctx.el('div', 'card-table-wrap');
        var table = ctx.el('table', 'card-table');
        rows.forEach(function (row, index) {
          var tr = ctx.el('tr');
          cells(row).forEach(function (cell) { tr.appendChild(inline(ctx, ctx.el(index === 0 && rows.length > 1 ? 'th' : 'td'), cell)); });
          (index === 0 && rows.length > 1 ? (table.tHead || table.createTHead()) : (table.tBodies[0] || table.createTBody())).appendChild(tr);
        });
        wrap.appendChild(table);
        root.appendChild(wrap);
        continue;
      }
      if (/^\s*[*-]\s+/.test(line)) {
        var list = ctx.el('ul', 'card-list');
        while (i < lines.length && /^\s*[*-]\s+/.test(lines[i])) {
          list.appendChild(inline(ctx, ctx.el('li'), lines[i++].replace(/^\s*[*-]\s+/, '')));
        }
        root.appendChild(list);
        continue;
      }
      var para = [];
      while (i < lines.length && lines[i].trim() && !/^\s*(\||[*-]\s+)/.test(lines[i])) para.push(lines[i++].trim());
      root.appendChild(inline(ctx, ctx.el('p', 'card-para'), para.join(' ')));
    }
    return root;
  }

  function chip(ctx, tone, text) {
    var node = ctx.el('span', (tone ? 'chip chip-' + tone : 'chip') + ' card-chip', text);
    node.title = text;
    return node;
  }

  function card(ctx, spec) {
    var el = ctx.el;
    var node = el('article', spec.framed ? 'card card-framed' : 'card');
    var head = el('header', 'card-head');
    head.appendChild(el('code', 'card-id', spec.id));
    if (spec.state) head.appendChild(chip(ctx, spec.tone, spec.state));
    (spec.chips || []).forEach(function (pair) { if (pair && pair[1]) head.appendChild(chip(ctx, pair[0], pair[1])); });
    if (spec.links && spec.links.length) {
      var links = el('span', 'card-links');
      spec.links.forEach(function (pair) {
        var link = el('a', 'card-link', pair[0]);
        link.href = pair[1];
        links.appendChild(link);
      });
      head.appendChild(links);
    }
    node.appendChild(head);
    if (spec.title) node.appendChild(el('h3', 'card-title', spec.title));
    if (spec.text) node.appendChild(inline(ctx, el('p', 'card-text'), spec.text));
    var meta = (spec.meta || []).filter(function (pair) { return pair && pair[1]; });
    if (meta.length) {
      var dl = el('dl', 'card-meta');
      meta.forEach(function (pair) {
        var options = pair[2] || {};
        dl.appendChild(el('dt', 'card-meta-key', pair[0]));
        var value = inline(ctx, el('dd', 'card-meta-value' + (options.roles ? ' ' + options.roles : '')), pair[1]);
        if (options.title) value.title = options.title;
        dl.appendChild(value);
      });
      node.appendChild(dl);
    }
    (spec.extra || []).forEach(function (extra) { node.appendChild(extra); });
    if (spec.dod !== undefined && spec.dod !== null) {
      var body = spec.dodMissing ? el('p', 'card-dod-missing', spec.dod) : richText(ctx, spec.dod);
      if (spec.dodCollapsed && !spec.dodMissing) {
        var details = el('details', 'card-dod');
        details.setAttribute('data-key', 'dod:' + spec.id);
        details.appendChild(el('summary', 'card-dod-title overline', 'DoD — критерий приёмки'));
        details.appendChild(body);
        node.appendChild(details);
      } else {
        var section = el('div', 'card-dod');
        section.appendChild(el('span', 'card-dod-title overline', 'DoD — критерий приёмки'));
        section.appendChild(body);
        node.appendChild(section);
      }
    }
    return node;
  }

  window.Board.card = card;
  window.Board.richText = richText;
})();

/* Поручение владельца (H-140): начало — две строки, целиком — по раскрытию;
   обрезанное при хранении помечено. Нет поручения — строка причины. Общая для
   разделов «Сессии» и «Агенты». */
Board.orderBlock = function (ctx, order, missing, key) {
  var el = ctx.el;
  if (!order) return el('p', 'order order-missing muted', missing || 'поручения нет: причина не названа');
  var box = el('details', 'order');
  box.setAttribute('data-key', key);
  box.appendChild(el('summary', 'order-text', order.text));
  if (order.chars > order.text.length) {
    box.appendChild(el('p', 'order-clipped muted', 'обрезано при хранении: ' + order.text.length + ' знаков из ' + order.chars));
  }
  return box;
};
