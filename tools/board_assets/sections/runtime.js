/* Раздел «Harness runtime» (H-172): блок на PRD с живой сессией диспетчера
   или с тем, что ждёт владельца. Блок — номер, название, статус, ссылка на
   prd.md в новом окне; агенты (роль, модель, контекст, длительность,
   последнее сообщение); действия владельца — вопрос PRD: варианты кнопками и
   своё слово полем (механика H-141), блокер тимлида с пометкой «блокер»,
   действие диспетчера. Ответ — /api/prd-answer сервера ввода; без сервера —
   плашка с командой. Ниже — действия диспетчера и журнал доски.
   Всё из данных — через ctx.el (textContent). Отнесение и порядок решает
   runtime.py; страница только верстает. */
Board.register('runtime', {
  answered: {},
  drafts: {},
  render: function (root, data, ctx) {
    var el = ctx.el;
    var self = this;
    var LEVEL_TONE = {ok: 'chip-ok', warn: 'chip-warn', block: 'chip-error', unknown: 'chip'};
    var WHY = {
      lease: ['живая сессия', 'chip-progress'],
      questions: ['вопросы владельцу', 'chip-accent'],
      blocker: ['блокер', 'chip-error'],
      dispatcher: ['диспетчер ждёт владельца', 'chip-warn']
    };

    function duration(ms) {
      // Округление как у ctx.ago: иначе рядом «работает 46 мин · … 47 мин назад».
      if (ms < 60000) return 'меньше минуты';
      var minutes = Math.round(ms / 60000);
      if (minutes < 60) return minutes + ' мин';
      var hours = Math.floor(minutes / 60);
      if (hours < 48) return hours + ' ч ' + (minutes % 60) + ' мин';
      return Math.floor(hours / 24) + ' дн ' + (hours % 24) + ' ч';
    }

    // Время записи диспетчера — ISO без пояса: «2026-12-05 11:40».
    function moment(iso) {
      return String(iso || '').replace('T', ' ').slice(0, 16);
    }

    // Путь журнала без пробелов: <wbr> после «\» и «/» — перенос по разделителю,
    // а не посреди слова (критик H-172); скопированный текст не меняется.
    function softPaths(node, text) {
      String(text).split(/(?<=[\\/])/).forEach(function (part, index) {
        if (index) node.appendChild(document.createElement('wbr'));
        node.appendChild(document.createTextNode(part));
      });
      return node;
    }

    function chip(tone, text) {
      return el('span', 'chip ' + tone + ' runtime-chip', text);
    }

    function agentRow(agent) {
      var row = el('li', 'runtime-agent');
      row.setAttribute('data-item', '');
      row.setAttribute('data-agent', agent.key);
      var head = el('div', 'runtime-agent-head');
      head.appendChild(el('span', 'runtime-role', agent.role + (agent.kind ? ' · ' + agent.kind : '')));
      if (agent.id) head.appendChild(el('code', 'runtime-sid', agent.id));
      if (agent.pid) head.appendChild(el('span', 'runtime-pid muted', 'процесс ' + agent.pid));
      if (agent.started) {
        var when = el('span', 'runtime-ago', 'работает ' + duration(ctx.now - agent.started));
        // Без подписи «47 мин · 47 мин назад» читалось как повтор (критик H-172).
        if (agent.last_activity) when.textContent += ' · последнее сообщение ' + ctx.ago(agent.last_activity);
        head.appendChild(when);
      }
      row.appendChild(head);
      if (agent.task) row.appendChild(el('p', 'runtime-task', agent.task));
      var facts = el('dl', 'runtime-facts');
      facts.appendChild(el('dt', 'runtime-fact-key', 'Модель'));
      facts.appendChild(el('dd', 'runtime-fact' + (agent.model.known ? '' : ' runtime-missing'), agent.model.text));
      facts.appendChild(el('dt', 'runtime-fact-key', 'Контекст'));
      var context = el('dd', 'runtime-fact');
      context.appendChild(chip(LEVEL_TONE[agent.context.level] || 'chip', agent.context.percent !== null ? agent.context.percent + ' %' : '?'));
      context.appendChild(el('span', 'runtime-context-text', agent.context.text));
      facts.appendChild(context);
      row.appendChild(facts);
      if (agent.say) {
        var say = el('details', 'runtime-say');
        say.setAttribute('data-key', 'say:' + agent.key);
        say.appendChild(el('summary', 'runtime-say-text', agent.say));
        row.appendChild(say);
      } else {
        row.appendChild(el('p', 'runtime-say-missing muted', 'последнее сообщение: ' + (agent.say_missing || 'нет')));
      }
      return row;
    }

    function offline(command) {
      var box = el('div', 'decide decide-offline');
      box.appendChild(el('p', 'decide-offline-title', 'Ответ с доски — только через сервер ввода: python tools/board_server.py'));
      if (command) {
        var line = el('p', 'decide-command');
        line.appendChild(el('code', 'code', command));
        box.appendChild(line);
      }
      return box;
    }

    // Ответ: kind question — варианты кнопками и своё слово; blocker — своё слово.
    function answerBox(block, kind, text, variants) {
      var key = block.number + '|' + kind + '|' + text;
      var done = self.answered[key];
      if (done) {
        var ok = el('p', 'runtime-answered input-ok', 'Ответ записан: ' + done.answer + (done.lines && done.lines.length ? ' · ' + done.lines.join('; ') : ''));
        return ok;
      }
      if (!ctx.canInput) return offline(kind === 'question' ? 'ответ — строкой «Ответ» и «Дата» в prd.md ' + block.number + ' (продакт)' : null);
      var draft = self.drafts[key] || (self.drafts[key] = {text: '', status: null, busy: false});
      var box = el('div', 'decide runtime-answer');
      box.setAttribute('data-answer', key);
      var area = el('textarea', 'input-text decide-text');
      area.rows = 2;
      area.placeholder = kind === 'blocker'
        ? 'Ответ на блокер — уйдёт продакту в ящик'
        : (variants.length ? 'Своё слово — или уточнение к варианту: допишется к нему' : 'Свой ответ дословно');
      area.setAttribute('aria-label', 'Ответ ' + block.number);
      area.value = draft.text;
      area.addEventListener('input', function () { draft.text = area.value; });
      var status = el('p', 'input-status decide-status');
      status.setAttribute('role', 'status');
      var buttons = [];
      function show() {
        status.textContent = draft.status ? draft.status.text : '';
        status.className = ctx.cls('input-status decide-status' + (draft.status ? ' input-' + draft.status.tone : ' muted'));
        buttons.forEach(function (b) { b.disabled = draft.busy; });
      }
      function send(option) {
        if (draft.busy) return;
        if (!option && !area.value.trim()) { draft.status = {tone: 'error', text: 'Пусто — выберите вариант или напишите ответ.'}; show(); return; }
        draft.busy = true;
        draft.status = {tone: 'progress', text: 'Отправляю…'};
        show();
        Board.submit('/api/prd-answer', {prd: block.number, kind: kind, question: text, option: option || '', words: area.value}).then(function (result) {
          draft.busy = false;
          if (result.ok) {
            draft.text = '';
            draft.status = null;
            self.answered[key] = result;
            ctx.refresh();
            return;
          }
          draft.status = {tone: 'error', text: 'Не записано: ' + result.error};
          show();
        });
      }
      function button(roles, label, onClick) {
        var b = el('button', roles, label);
        b.type = 'button';
        b.addEventListener('click', onClick);
        buttons.push(b);
        return b;
      }
      if (variants.length) {
        var list = el('div', 'decide-options');
        list.setAttribute('role', 'group');
        list.setAttribute('aria-label', 'Варианты ответа');
        variants.forEach(function (variant) {
          var b = button('decide-option', null, function () { send(variant); });
          b.setAttribute('data-option', variant);
          b.appendChild(el('span', 'decide-option-text', variant));
          list.appendChild(b);
        });
        box.appendChild(list);
      }
      box.appendChild(area);
      var row = el('div', 'input-row decide-row');
      row.appendChild(button('input-send decide-own', kind === 'blocker' ? 'Ответить продакту' : 'Записать свой ответ', function () { send(null); }));
      row.appendChild(status);
      box.appendChild(row);
      show();
      return box;
    }

    function actions(block) {
      var items = [];
      block.questions.forEach(function (question) {
        var item = el('li', 'runtime-action runtime-question');
        item.setAttribute('data-item', '');
        item.appendChild(chip('chip-accent', 'вопрос'));
        // Показ — question.shown (хвост «варианты:» снят сервером), ключ ответа — полный question.text.
        item.appendChild(el('p', 'runtime-action-text', question.shown));
        item.appendChild(answerBox(block, 'question', question.text, question.variants));
        items.push(item);
      });
      block.blockers.forEach(function (blocker) {
        var item = el('li', 'runtime-action runtime-blocker');
        item.setAttribute('data-item', '');
        item.appendChild(chip('chip-error', 'блокер'));
        item.appendChild(el('span', 'runtime-action-meta muted', blocker.role + ' · ' + blocker.date));
        item.appendChild(el('p', 'runtime-action-text', blocker.text));
        item.appendChild(answerBox(block, 'blocker', blocker.text, []));
        items.push(item);
      });
      block.dispatcher.forEach(function (action) {
        var item = el('li', 'runtime-action runtime-dispatcher');
        item.setAttribute('data-item', '');
        item.appendChild(chip('chip-warn', 'диспетчер'));
        item.appendChild(el('span', 'runtime-action-meta muted', action.role + ' · ' + moment(action.at)));
        item.appendChild(softPaths(el('p', 'runtime-action-text'), action.text));
        var hint = el('p', 'decide-command');
        // Снять остановку — командой, не удалением файла аренды (H-195).
        hint.appendChild(document.createTextNode('Снять остановку: '));
        hint.appendChild(el('code', 'code', action.restart || 'python tools/harness_dispatcher.py status'));
        item.appendChild(hint);
        items.push(item);
      });
      if (!items.length) return null;
      var box = el('div', 'runtime-actions');
      box.appendChild(el('h4', 'runtime-subtitle overline', 'Действия владельца'));
      var list = el('ul', 'runtime-action-list');
      items.forEach(function (item) { list.appendChild(item); });
      box.appendChild(list);
      return box;
    }

    function blockNode(block) {
      var node = el('article', 'panel runtime-block');
      node.setAttribute('data-item', '');
      node.setAttribute('data-prd', block.number);
      var head = el('div', 'runtime-block-head');
      var number = block.link ? el('a', 'runtime-number', block.number) : el('span', 'runtime-number', block.number);
      if (block.link) {
        number.href = block.link;
        number.target = '_blank';
        number.rel = 'noopener noreferrer';
        number.title = 'prd.md в новом окне';
      }
      head.appendChild(number);
      head.appendChild(chip('chip-progress runtime-status', block.status));
      block.why.forEach(function (why) {
        if (why === 'lease') return;
        var pair = WHY[why] || [why, 'chip'];
        head.appendChild(chip(pair[1], pair[0]));
      });
      node.appendChild(head);
      node.appendChild(el('h3', 'runtime-title', block.title || 'название не прочитано'));
      if (block.agents.length) {
        var agents = el('ul', 'runtime-agents');
        agents.setAttribute('aria-label', 'Агенты ' + block.number);
        block.agents.forEach(function (agent) { agents.appendChild(agentRow(agent)); });
        node.appendChild(agents);
      } else {
        node.appendChild(el('p', 'empty', 'живой сессии нет — блок держит то, что ждёт владельца'));
      }
      var acts = actions(block);
      if (acts) node.appendChild(acts);
      return node;
    }

    var head = el('div', 'runtime-head');
    head.appendChild(el('h2', 'panel-title', 'PRD в работе'));
    var info = data.dispatcher;
    // Возраст метки — на момент снимка (H-187, F-271): от «сейчас» застывший
    // снимок показывал «метка 15 мин назад» при живом диспетчере. Снимок старше
    // периода — отдельно, своим возрастом.
    var beatText = 'диспетчер: метки живости нет';
    if (info.heartbeat_age != null) {
      beatText = 'диспетчер: метка ' + ctx.ago(ctx.now - info.heartbeat_age * 1000) + ' на момент снимка' + (info.alive ? '' : ' — молчит');
    }
    var beat = el('span', 'runtime-beat muted', beatText);
    if (info.snapshot_at && info.refresh_seconds && ctx.now - info.snapshot_at > info.refresh_seconds * 1000) {
      beat.textContent += ' · снимок ' + ctx.ago(info.snapshot_at);
    }
    head.appendChild(beat);
    if (info.paused) head.appendChild(chip('chip-warn', 'пауза: новых сессий нет'));
    if (data.pending) head.appendChild(chip('chip-error', 'ждёт владельца: ' + data.pending));
    root.appendChild(head);

    var grid = el('div', 'runtime-grid');
    var blocks = el('div', 'runtime-blocks');
    if (!data.blocks.length) {
      blocks.appendChild(el('p', 'panel empty runtime-empty', 'Живых сессий диспетчера нет, владельца ничто не ждёт.'));
    }
    data.blocks.forEach(function (block) { blocks.appendChild(blockNode(block)); });
    grid.appendChild(blocks);

    var side = el('div', 'runtime-side');
    var history = el('div', 'panel runtime-history');
    history.appendChild(el('h2', 'panel-title', 'Действия диспетчера'));
    if (!info.actions.length) {
      history.appendChild(el('p', 'empty', 'действий владельцу диспетчер не писал'));
    } else {
      var rows = el('ul', 'runtime-journal-list');
      info.actions.forEach(function (action) {
        var row = el('li', 'runtime-journal-entry');
        row.setAttribute('data-item', '');
        row.appendChild(chip(action.waiting ? 'chip-warn' : 'chip-ok', action.waiting ? 'ждёт' : 'снято'));
        // Текст диспетчера уже начинается с номера PRD — второй раз его не писать.
        var prefix = action.text.indexOf(action.prds[0] + ':') === 0 ? '' : action.prds.join(', ') + ' — ';
        row.appendChild(softPaths(el('span'), prefix + action.text + ' · ' + moment(action.at)));
        rows.appendChild(row);
      });
      history.appendChild(rows);
    }
    side.appendChild(history);

    var journal = el('div', 'panel runtime-journal');
    journal.appendChild(el('h2', 'panel-title', 'Журнал'));
    if (!data.journal.length) {
      journal.appendChild(el('p', 'empty', 'журнал пуст'));
    } else {
      var entries = el('ul', 'runtime-journal-list');
      data.journal.forEach(function (entry) {
        var row = el('li', 'runtime-journal-entry');
        row.setAttribute('data-item', '');
        row.appendChild(el('code', 'runtime-sid', entry.id));
        row.appendChild(el('span', null, entry.text));
        entries.appendChild(row);
      });
      journal.appendChild(entries);
    }
    side.appendChild(journal);
    grid.appendChild(side);
    root.appendChild(grid);
  }
});
