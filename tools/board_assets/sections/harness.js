/* Раздел «Роадмап харнесса» (H-120): H-карточки тремя разделами — «В очереди»
   (с «в работе» первой и пометкой), «Предложение», «Готово» (свёрнут). Карточка —
   общий компонент Board.card ядра (H-119; сведено интеграцией волны 4): номер,
   пометки статуса, ссылки на отчёт и файл, название, источник, «Зависит от»,
   критерий приёмки раскрытием; у урока — счётчики оценок (свои разделу).
   Всё из данных — через ctx.el (textContent). Поиск — ядра (data-item); раздел
   лишь раскрывает свёрнутое, где нашлось: иначе находка в «Готово» или в
   критерии приёмки оставалась бы невидимой. */
(function () {
  var SECTION = 'harness';
  var GROUP_TONE = {queue: 'chip-warn', proposal: 'chip-accent', done: 'chip-ok'};
  var DERIVED_TONE = {
    'к продвижению': 'ok',
    'к снятию': 'error',
    'на оценке': 'progress',
    'продвинут': 'accent',
    'снят': ''
  };
  var COUNTERS = [
    ['helped', 'помогло'],
    ['harmed', 'навредило'],
    ['no_effect', 'без эффекта'],
    ['unclear', 'не различить']
  ];

  function query() {
    var input = document.getElementById('board-search');
    return input ? input.value.trim().toLowerCase() : '';
  }

  // Раскрыть свёрнутое, где есть видимая находка поиска. Вызывается после
  // фильтрации ядра: на вводе (слушатель документа срабатывает после слушателя
  // поля) и после отрисовки (applySearch ядра идёт следом за render).
  function reveal() {
    var q = query();
    var section = document.querySelector("[data-section='" + SECTION + "']");
    if (!q || !section) return;
    section.querySelectorAll('details[data-reveal]').forEach(function (details) {
      // Свёрнутая группа карточек — по видимой карточке внутри; свёрнутый
      // критерий внутри карточки — по тексту, если сама карточка видна.
      var inner = details.querySelectorAll('[data-item]');
      var owner = details.closest('[data-item]');
      var matched = inner.length
        ? details.querySelectorAll('[data-item]:not([hidden])').length > 0
        : !!owner && !owner.hidden && details.textContent.toLowerCase().indexOf(q) !== -1;
      if (matched && !details.open) details.open = true;
    });
  }

  document.addEventListener('input', function (event) {
    if (event.target && event.target.id === 'board-search') reveal();
  });

  function chip(el, tone, text) {
    return el('span', 'chip ' + tone, text);
  }

  function counters(el, lesson) {
    var list = el('ul', 'harness-counters');
    list.setAttribute('aria-label', 'Оценки урока');
    COUNTERS.forEach(function (pair) {
      var count = el('li', 'harness-counter harness-counter-' + pair[0] + (lesson[pair[0]] ? '' : ' harness-counter-zero'));
      count.appendChild(el('strong', 'harness-counter-num', lesson[pair[0]]));
      count.appendChild(el('span', 'harness-counter-name', pair[1]));
      list.appendChild(count);
    });
    return list;
  }

  function cardSpec(el, item) {
    var chips = [];
    if (item.milestone || item.wave !== null) {
      chips.push(['', [item.milestone, item.wave !== null ? 'волна ' + item.wave : null].filter(Boolean).join(' · ')]);
    }
    if (item.label) chips.push(['warn', item.label]);
    // Очередь (H-144): готовая к исполнению — видна сразу; ждущая — чего ждёт.
    if (item.ready) chips.push(['ok', 'готова к исполнению']);
    if (item.waits && item.waits.length) chips.push(['warn', 'ждёт ' + item.waits.join(', ')]);
    if (item.lesson) {
      chips.push([DERIVED_TONE[item.lesson.derived] || '', item.lesson.status || 'урок: ' + item.lesson.derived]);
    }
    if (item.finished) chips.push(['', 'сдано ' + item.finished]);
    var links = item.report ? [['отчёт', item.report]] : [];
    links.push(['карточка', item.file]);
    var deps = item.depends_on === null ? 'не разобрано' : (item.depends_on.length ? item.depends_on.join(', ') : 'ничего');
    return {
      id: item.id,
      title: item.title,
      framed: true,
      tone: item.active ? 'progress' : '',
      state: item.active ? 'в работе' : '',
      chips: chips,
      links: links,
      // Источник бывает в абзац: на карточке — три строки, целиком — в
      // подсказке и в поиске (textContent обрезанного текста ядро ищет так же).
      meta: [
        ['Источник', item.source || 'не указан', item.source ? {roles: 'harness-source', title: item.source} : {roles: 'muted'}],
        ['Зависит от', deps, item.depends_on && item.depends_on.length ? null : {roles: 'muted'}]
      ],
      extra: item.lesson ? [counters(el, item.lesson)] : [],
      dod: item.dod || 'Критерия приёмки в карточке нет',
      dodMissing: !item.dod,
      dodCollapsed: true
    };
  }

  // Ответ на предложение (H-144) — общий компонент ответа реестра
  // Board.decisionAnswer (H-141): «Принять», «Отклонить», свой ответ; без
  // сервера — плашка с командой. Ответ сервера закрывает предложение сразу
  // (Board.applyDecided), снимок перенесёт карточку в её раздел позже.
  function proposalAnswer(ctx, item) {
    var el = ctx.el;
    var record = {number: item.id, kind: 'предложение', state: 'open', actions: ['accept', 'reject', 'own']};
    // Итог «Принять» считает модель раздела (accept_status) по пометке «сдано» —
    // тем же признаком, по которому решает сервер (решение владельца 7.12.2026).
    record.accept_effect = item.accept_status === 'готово'
      ? 'Принять — карточка станет «готово»: реализация уже в основной ветке' + (item.finished ? ' (сдано ' + item.finished + ')' : '') + ', в очередь не встанет'
      : 'Принять — карточка встанет в очередь исполнителю харнесса';
    var box = el('div', 'harness-answer');
    box.appendChild(el('p', 'harness-answer-title', 'Ответ владельца на предложение'));
    var shown = window.Board.applyDecided(record);
    if (shown.decided_here) {
      var done = el('p', 'harness-answer-done input-ok');
      done.setAttribute('role', 'status');
      done.textContent = 'Записано ' + shown.record_number + ' (' + (shown.answer || shown.status) +
        '). Статус карточки: «' + shown.card_status + '».';
      box.appendChild(done);
      // Свой ответ статус не меняет: предложение ждёт «Принять» или «Отклонить».
      if (String(shown.card_status).indexOf('предложение') !== 0) return box;
    }
    box.appendChild(window.Board.decisionAnswer(ctx, record));
    return box;
  }

  function card(ctx, item) {
    var spec = cardSpec(ctx.el, item);
    if (item.group === 'предложение') spec.extra.push(proposalAnswer(ctx, item));
    var node = window.Board.card(ctx, spec);
    node.setAttribute('data-item', '');
    node.setAttribute('data-id', item.id);
    if (item.active) node.classList.add('board-harness-active');
    var dod = node.querySelector('details.board-card-dod');
    if (dod) dod.setAttribute('data-reveal', '');
    return node;
  }

  Board.register(SECTION, {
    render: function (root, data, ctx) {
      var el = ctx.el;
      var onlyLessons = ctx.filter('lessons', false);

      var bar = el('div', 'harness-bar');
      var filters = el('div', 'filters');
      [['все карточки', false], ['только уроки', true]].forEach(function (pair) {
        var button = el('button', 'filter', pair[0] + (pair[1] ? ' · ' + data.lessons.total : ''));
        button.type = 'button';
        button.setAttribute('data-filter', pair[1] ? 'lessons' : 'all');
        button.setAttribute('aria-pressed', onlyLessons === pair[1] ? 'true' : 'false');
        button.addEventListener('click', function () { ctx.setFilter('lessons', pair[1]); });
        filters.appendChild(button);
      });
      bar.appendChild(filters);
      var summary = el('div', 'harness-summary');
      if (data.lessons.to_promote) summary.appendChild(chip(el, 'chip-ok', 'к продвижению: ' + data.lessons.to_promote));
      if (data.lessons.to_withdraw) summary.appendChild(chip(el, 'chip-error', 'к снятию: ' + data.lessons.to_withdraw));
      bar.appendChild(summary);
      root.appendChild(bar);

      data.groups.forEach(function (group) {
        var cards = onlyLessons ? group.cards.filter(function (c) { return c.lesson; }) : group.cards;
        var panel = el('section', 'panel harness-group harness-group-' + group.key);
        panel.setAttribute('data-group', group.key);
        var head = el('div', 'harness-head');
        head.appendChild(el('h2', 'panel-title', group.title));
        head.appendChild(chip(el, GROUP_TONE[group.key], cards.length));
        panel.appendChild(head);

        var list = el('div', 'harness-cards');
        cards.forEach(function (item) { list.appendChild(card(ctx, item)); });
        if (!cards.length) {
          panel.appendChild(el('p', 'empty', onlyLessons ? 'Уроков нет.' : 'Карточек нет.'));
        } else if (group.key === 'done') {
          // «Готово» свёрнут; в фильтре уроков — раскрыт: уроки «к продвижению»
          // и «к снятию» живут здесь, и фильтр ради них и включают.
          var details = el('details', 'harness-done');
          details.setAttribute('data-key', onlyLessons ? 'done-lessons' : 'done');
          details.setAttribute('data-reveal', '');
          details.open = onlyLessons;
          details.appendChild(el('summary', 'harness-summary-toggle', 'Показать готовые — последние сначала'));
          details.appendChild(list);
          panel.appendChild(details);
        } else {
          panel.appendChild(list);
        }
        root.appendChild(panel);
      });
      setTimeout(reveal, 0);
    }
  });
})();
