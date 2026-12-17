/* Раздел «Решения и вопросы» (H-118): реестр Q-NNN. Открытые — наверху и с
   цветной кромкой в порядке данных: блокирующие карточку, новые (свежие
   первыми), застоявшиеся (старшие первыми); закрытые приглушены. Фильтр — две
   группы фишек (охват и вид) через ctx.filter: переживает перечитывание.

   Поиск — своя логика поверх строки поиска каркаса: все слова, без учёта
   регистра и «ё/е», совпадение подсвечено. Строки записей поэтому без
   data-item — поиск каркаса ищет подстроку целиком и спрятал бы запись, где
   слова стоят в разных полях. Значение строки каркас хранит сам (hash и
   sessionStorage), раздел читает его при отрисовке и на каждом вводе.

   Поиск и подсветка — из одного источника: текст, по которому ищется
   запись, собирается из узлов, прошедших через mark(), — номер, вид, статус и
   его причина, «блокирует …», первая фраза, ответ или умолчание, реализация
   (номера карточек, их состояние, «не требуется — …») и поля раскрытия. Поле,
   которое ищется, но не подсвечивается, так не возникнет: до F-216 текст
   поиска собирался отдельным перечнем полей и разошёлся с подсветкой.

   Ответ одним действием (H-141) — общий компонент Board.decisionAnswer ядра:
   у открытой записи суть видна целиком без раскрытия, под ней варианты
   кнопками, умолчание / подтвердить / оспорить и поле; без сервера — плашка с
   командой. Ответ сервера закрывает запись сразу (Board.applyDecided): форма
   исчезает, «Открытые» её больше не показывают, итог — строкой над списком. */
(function () {
  'use strict';
  var current = null;

  function norm(text) { return String(text || '').toLowerCase().replace(/ё/g, 'е'); }
  function words(query) { return norm(query).split(/\s+/).filter(Boolean); }

  function searchBox() { return document.getElementById('board-search'); }

  // Слушатель строки поиска — один на страницу: отрисовка повторяется на
  // каждом снимке, а поле поиска живёт всё время.
  function bindSearch() {
    var box = searchBox();
    if (!box || box.__decisionsBound) return;
    box.__decisionsBound = true;
    box.addEventListener('input', function () {
      if (current && document.body.contains(current.root)) current.apply();
    });
  }

  function ranges(text, list) {
    var hay = norm(text);
    var found = [];
    list.forEach(function (word) {
      var at = hay.indexOf(word);
      while (at !== -1) { found.push([at, at + word.length]); at = hay.indexOf(word, at + word.length); }
    });
    found.sort(function (a, b) { return a[0] - b[0]; });
    var merged = [];
    found.forEach(function (r) {
      var last = merged[merged.length - 1];
      if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1]);
      else merged.push([r[0], r[1]]);
    });
    return merged;
  }

  // Подсветка: текст узла хранится при отрисовке, узел пересобирается из
  // текстовых узлов и <mark> — только узлами, текст из файлов разметкой не разбирается.
  function highlight(node, list, el) {
    var text = node.__text;
    var found = list.length ? ranges(text, list) : [];
    if (!found.length) {
      if (node.__marked) { node.textContent = text; node.__marked = false; }
      return false;
    }
    node.textContent = '';
    var at = 0;
    found.forEach(function (r) {
      if (r[0] > at) node.appendChild(document.createTextNode(text.slice(at, r[0])));
      node.appendChild(el('mark', 'dec-mark', text.slice(r[0], r[1])));
      at = r[1];
    });
    if (at < text.length) node.appendChild(document.createTextNode(text.slice(at)));
    node.__marked = true;
    return true;
  }

  var SCOPES = [
    ['open', 'Открытые', function (r) { return r.state === 'open'; }],
    ['all', 'Все', function () { return true; }],
    ['blocking', 'Блокируют', function (r) { return r.state === 'open' && r.blocks.length > 0; }],
    ['fresh', 'Новые', function (r) { return r.fresh; }],
    ['stale', 'Застоялись', function (r) { return r.stale; }],
    ['confirm', 'К подтверждению', function (r) { return r.to_confirm; }],
    ['awaiting', 'Ответ есть — реализации нет', function (r) { return r.awaiting; }]
  ];
  function scopeOf(key) { return SCOPES.filter(function (s) { return s[0] === key; })[0]; }
  var KIND_LABELS = { 'вопрос': 'Вопросы', 'допущение': 'Допущения', 'решение': 'Решения' };
  var STATE_CHIP = { open: 'chip chip-progress', answered: 'chip chip-ok', withdrawn: 'chip', defaulted: 'chip', unknown: 'chip chip-error' };
  var CARD_CHIP = { delivered: 'chip chip-ok', active: 'chip chip-progress', not_started: 'chip', missing: 'chip chip-error' };

  function chipGroup(ctx, key, fallback, options) {
    var group = ctx.el('div', 'filters dec-filters');
    group.setAttribute('role', 'group');
    var value = ctx.filter(key, fallback);
    options.forEach(function (option) {
      var chip = ctx.el('button', 'filter dec-filter');
      chip.type = 'button';
      chip.setAttribute('data-filter', key + ':' + option[0]);
      chip.setAttribute('aria-pressed', value === option[0] ? 'true' : 'false');
      chip.appendChild(document.createTextNode(option[1]));
      if (option[2] !== null && option[2] !== undefined) chip.appendChild(ctx.el('span', 'dec-filter-count', option[2]));
      chip.addEventListener('click', function () { ctx.setFilter(key, option[0]); });
      group.appendChild(chip);
    });
    return group;
  }

  function fact(ctx, list, label, value, roles) {
    var row = ctx.el('div', 'dec-fact');
    row.appendChild(ctx.el('dt', 'dec-fact-label', label));
    var dd = ctx.el('dd', 'dec-fact-value' + (roles ? ' ' + roles : ''));
    if (typeof value === 'string') dd.textContent = value;
    else if (value) dd.appendChild(value);
    row.appendChild(dd);
    list.appendChild(row);
    return dd;
  }

  function implementation(ctx, data, record, mark) {
    var el = ctx.el;
    var box = el('span', 'dec-cards');
    if (record.not_needed !== null) {
      box.appendChild(mark(el('span', 'muted', 'не требуется — ' + record.not_needed)));
      return box;
    }
    if (!record.cards.length) {
      box.appendChild(el('span', 'muted', 'не назначена'));
      return box;
    }
    record.cards.forEach(function (card) {
      var item = el('span', 'dec-card');
      var name = card.link ? el('a', 'dec-card-link', card.id) : el('code', 'dec-card-link', card.id);
      if (card.link) { name.href = card.link; name.target = '_blank'; name.rel = 'noopener'; }
      name.title = card.status || (card.state === 'missing' ? 'карточки нет в каталоге задач' : '');
      item.appendChild(mark(name));
      var chip = mark(el('span', CARD_CHIP[card.state] + ' dec-chip', data.states[card.state] || card.state));
      if (card.commit) chip.title = card.commit;
      item.appendChild(chip);
      if (card.via === 'source') item.appendChild(el('span', 'dec-via muted', 'по «Источнику»'));
      box.appendChild(item);
    });
    return box;
  }

  function row(ctx, data, record, marks) {
    var el = ctx.el;
    var roles = 'dec dec-' + record.state;
    if (record.state === 'open') roles += record.blocks.length ? ' dec-blocking' : (record.stale ? ' dec-stale' : (record.fresh ? ' dec-fresh' : ''));
    var card = el('article', roles);
    card.setAttribute('data-number', record.number);
    function mark(node) { node.__text = node.textContent; marks.push(node); return node; }

    var top = el('div', 'dec-top');
    var number = el('a', 'dec-number', record.number);
    number.href = record.link; number.target = '_blank'; number.rel = 'noopener';
    number.title = 'файл записи';
    top.appendChild(mark(number));
    top.appendChild(mark(el('span', 'chip dec-chip', record.kind || 'вид не указан')));
    // Фишка — слово статуса с датой; пояснение после « — » («снят — ветка
    // слита…») — строкой «Причина»: фишка не переносится, и длинное пояснение
    // выталкивало возраст на следующую строку.
    var status = record.status || 'статус не указан';
    var dash = status.indexOf(' — ');
    top.appendChild(mark(el('span', (STATE_CHIP[record.state] || 'chip') + ' dec-chip', dash > 0 ? status.slice(0, dash) : status)));
    if (record.state === 'open' && record.blocks.length) top.appendChild(mark(el('span', 'chip chip-error dec-chip', 'блокирует ' + record.blocks.join(', '))));
    if (record.fresh) top.appendChild(el('span', 'chip chip-accent dec-chip', 'новое'));
    if (record.stale) top.appendChild(el('span', 'chip chip-warn dec-chip', 'старше ' + data.stale_days + ' дн.'));
    // Три метки внимания — три тона: застой — заливка предупреждения,
    // допущение к подтверждению — контур того же тона, ответ без
    // реализации — тон «в работе» (дело за исполнителем, а не за владельцем).
    if (record.to_confirm) top.appendChild(el('span', 'chip dec-chip dec-chip-confirm', 'к подтверждению'));
    if (record.awaiting) top.appendChild(el('span', 'chip chip-progress dec-chip', 'ждёт реализации'));
    if (record.problems.length) top.appendChild(el('span', 'chip chip-error dec-chip', 'ошибка формата'));
    var age = el('span', 'dec-age', record.age_days === null ? 'возраст неизвестен' : record.age_days + ' дн.');
    age.title = 'задан ' + (record.asked_text || 'неизвестно когда');
    top.appendChild(age);
    card.appendChild(top);

    card.appendChild(mark(el('p', 'dec-phrase', record.phrase)));
    // Открытую запись нужно прочесть, чтобы ответить (H-141): суть — без
    // раскрытия; у закрытых она остаётся в «подробнее».
    var opened = record.state === 'open';
    var essence = mark(el('div', 'dec-essence', record.essence || '— раздела «Суть» нет —'));
    if (opened) card.appendChild(essence);

    var facts = el('dl', 'dec-facts');
    if (dash > 0) mark(fact(ctx, facts, 'Причина', status.slice(dash + 3)));
    if (record.answer) {
      mark(fact(ctx, facts, 'Ответ', record.answer, 'dec-answer'));
    } else if (record.state === 'open') {
      var label = record.kind === 'допущение' ? 'Принято' : 'Без ответа';
      var text = record.kind === 'допущение' ? record.default : 'умолчание: ' + record.default;
      mark(fact(ctx, facts, label, text, 'dec-default'));
    } else {
      fact(ctx, facts, 'Ответ', 'нет', 'muted');
    }
    fact(ctx, facts, 'Реализация', implementation(ctx, data, record, mark));
    card.appendChild(facts);
    // Ответ одним действием (H-141): вопрос, допущение — те же функции реестра,
    // что decisions.py answer/default; спросившему — в ящик (H-123).
    if (opened && (record.actions || []).length) {
      card.appendChild(Board.decisionAnswer(ctx, record, { mark: mark }));
    }

    var more = el('details', 'dec-more');
    more.setAttribute('data-key', record.number);
    var summary = el('summary', 'dec-more-summary', opened ? 'Подробности' : 'Суть целиком и подробности');
    var inside = el('span', 'dec-inside', ' · совпадение внутри');
    inside.hidden = true;
    summary.appendChild(inside);
    more.appendChild(summary);
    var hidden = [];
    if (!opened) { more.appendChild(essence); hidden.push(essence); }
    var extra = el('dl', 'dec-facts dec-facts-extra');
    hidden.push(mark(fact(ctx, extra, 'Задан', record.asked_text || '—')));
    hidden.push(mark(fact(ctx, extra, 'Умолчание', record.default || '—')));
    hidden.push(mark(fact(ctx, extra, 'Источник', record.source || '—')));
    hidden.push(mark(fact(ctx, extra, 'Реализация', record.implementation || '—')));
    more.appendChild(extra);
    if (record.problems.length) {
      var problems = el('ul', 'dec-problems');
      record.problems.forEach(function (p) { problems.appendChild(el('li', null, p)); });
      more.appendChild(problems);
    }
    card.appendChild(more);
    return { node: card, inside: inside, hidden: hidden, details: more };
  }

  Board.register('decisions', {
    render: function (root, data, ctx) {
      var el = ctx.el;
      bindSearch();
      // Ответ, данный на этой странице, закрывает запись до нового снимка (H-141).
      var records = (data.records || []).map(Board.applyDecided);
      var scope = ctx.filter('scope', 'open');
      var kind = ctx.filter('kind', 'any');
      var scopeTest = scopeOf(scope) || SCOPES[0];
      var ofKind = records.filter(function (r) { return kind === 'any' || r.kind === kind; });

      var head = el('div', 'panel dec-head');
      var titleRow = el('div', 'dec-head-row');
      titleRow.appendChild(el('h2', 'panel-title', 'Решения и вопросы владельцу'));
      var openCount = records.filter(scopeOf('open')[2]).length;
      var staleCount = records.filter(scopeOf('stale')[2]).length;
      var freshCount = records.filter(scopeOf('fresh')[2]).length;
      var parts = [];
      if (freshCount) parts.push(freshCount + ' новых');
      if (staleCount) parts.push(staleCount + ' старше ' + data.stale_days + ' дн.');
      var stats = el('p', 'dec-stats muted');
      stats.textContent = 'Открыто ' + openCount + ' из ' + records.length +
        (parts.length ? ', из них ' + parts.join(', ') : '');
      titleRow.appendChild(stats);
      head.appendChild(titleRow);
      // Охват (открытые / все) и признаки внимания — две строки фишек одного
      // фильтра: одной строкой семь фишек переносились и на 1440, и на 1100 px,
      // и последняя читалась отдельной группой.
      var scopeChips = SCOPES.map(function (s) { return [s[0], s[1], ofKind.filter(s[2]).length]; });
      head.appendChild(chipGroup(ctx, 'scope', 'open', scopeChips.slice(0, 2)));
      head.appendChild(chipGroup(ctx, 'scope', 'open', scopeChips.slice(2)));
      var kinds = [['any', 'Любой вид', null]].concat((data.kinds || []).map(function (k) {
        return [k, KIND_LABELS[k] || k, records.filter(function (r) { return r.kind === k && scopeTest[2](r); }).length];
      }));
      head.appendChild(chipGroup(ctx, 'kind', 'any', kinds));
      var hint = el('p', 'dec-hint muted', 'Поиск — строка вверху страницы: все слова в любом поле и в сути, без учёта регистра и «ё/е». ' +
        'Открытые — наверху: блокирующие карточку, затем новые (до ' + data.stale_days + ' дн., свежие первыми), затем застоявшиеся (старшие первыми). ' +
        'Ответ владельца — ' +
        (ctx.canInput ? 'кнопкой варианта, умолчанием или полем в записи.' : 'командой decisions.py: страница открыта файлом и только читает, кнопки — через python tools/board_server.py.'));
      head.appendChild(hint);
      root.appendChild(head);

      var list = el('div', 'panel dec-list');
      Board.decidedList().forEach(function (result) {
        var done = el('p', 'dec-done ' + (result.warning ? 'input-warn' : 'input-ok'));
        done.setAttribute('data-done', result.number);
        var mail = result.warning ? result.warning
          : ((result.lines || []).length ? 'в ящике спросившего' : 'адреса спросившего нет — в ящик не положено');
        done.textContent = result.number + ': ' + result.status + (result.answer ? ' — ' + result.answer : '') + '; ' + mail + '.';
        list.appendChild(done);
      });
      var counter = el('p', 'dec-counter muted');
      list.appendChild(counter);
      (data.broken || []).forEach(function (bad) {
        var node = el('article', 'dec dec-broken');
        var top = el('div', 'dec-top');
        var name = el('a', 'dec-number', bad.file);
        name.href = bad.link; name.target = '_blank'; name.rel = 'noopener';
        top.appendChild(name);
        top.appendChild(el('span', 'chip chip-error dec-chip', 'не разобран'));
        node.appendChild(top);
        var problems = el('ul', 'dec-problems');
        bad.problems.forEach(function (p) { problems.appendChild(el('li', null, p)); });
        node.appendChild(problems);
        list.appendChild(node);
      });

      var shown = ofKind.filter(scopeTest[2]);
      var rows = shown.map(function (record) {
        var marks = [];
        var built = row(ctx, data, record, marks);
        built.marks = marks;
        // Ищется ровно то, что подсвечивается: текст узлов mark() (F-216).
        built.hay = norm(marks.map(function (node) { return node.__text; }).join('\n'));
        list.appendChild(built.node);
        return built;
      });
      var none = el('p', 'empty dec-none');
      list.appendChild(none);
      root.appendChild(list);

      var scopeName = scopeTest[1] + (kind === 'any' ? '' : ', ' + (KIND_LABELS[kind] || kind).toLowerCase());
      function apply() {
        var box = searchBox();
        var query = box ? box.value : '';
        var list_ = words(query);
        var visible = 0;
        rows.forEach(function (r) {
          var hit = list_.every(function (w) { return r.hay.indexOf(w) !== -1; });
          r.node.hidden = !hit;
          var deep = false;
          r.marks.forEach(function (node) {
            var lit = highlight(node, hit ? list_ : [], el);
            if (lit && r.hidden.indexOf(node) !== -1) deep = true;
          });
          r.inside.hidden = !deep;
          if (hit) visible++;
        });
        counter.textContent = list_.length
          ? 'Найдено ' + visible + ' из ' + rows.length + ' — «' + scopeName + '», поиск «' + query.trim() + '»'
          : 'Показано ' + rows.length + ' — «' + scopeName + '»';
        none.hidden = visible > 0;
        none.textContent = !rows.length
          ? 'В этом фильтре записей нет.'
          : 'Ничего не найдено по «' + query.trim() + '» в фильтре «' + scopeName + '». Фильтр «Все» ищет по всему реестру.';
      }
      current = { root: root, apply: apply };
      apply();
    }
  });
})();
