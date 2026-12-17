/* Раздел «Диспетчер» (H-171): живость диспетчера харнесса 3.0, пауза, аренды.
   Метка старше stale_seconds — красная строка; возраст считается от data.beat
   на каждой отрисовке, а не в снимке. Всё из данных — через ctx.el (textContent). */
Board.register('dispatcher', {
  render: function (root, data, ctx) {
    var el = ctx.el;
    var panel = el('div', 'panel dispatcher');
    panel.appendChild(el('h2', 'panel-title', 'Диспетчер харнесса 3.0'));
    var age = data.beat === null ? null : (ctx.now - data.beat) / 1000;
    var alive = age !== null && age <= data.stale_seconds;
    var line = el('p', alive ? 'dispatcher-state dispatcher-alive' : 'dispatcher-state dispatcher-stale');
    line.setAttribute('data-item', '');
    if (age === null) {
      line.textContent = 'Диспетчер не отвечает: метки живости нет — роли не запускаются.';
    } else if (alive) {
      line.textContent = 'Диспетчер жив, процесс ' + data.pid + ', метка ' + ctx.ago(data.beat) + '.';
    } else {
      line.textContent = 'Диспетчер не отвечает: последняя метка ' + ctx.ago(data.beat) +
        ' (процесс ' + data.pid + ') — роли не запускаются.';
    }
    panel.appendChild(line);
    panel.appendChild(el('p', data.paused ? 'dispatcher-pause dispatcher-paused' : 'dispatcher-pause',
      data.paused ? 'Пауза: новых сессий нет, начатые доходят.' : 'Паузы нет.'));
    if (!data.leases.length) {
      panel.appendChild(el('p', 'empty', 'Аренд нет: ни одна роль не работает.'));
    } else {
      var list = el('ul', 'dispatcher-leases');
      data.leases.forEach(function (lease) {
        var row = el('li', 'dispatcher-lease');
        row.setAttribute('data-item', '');
        row.appendChild(el('code', 'sid', lease.key));
        var state = lease.stopped ? 'остановлена, ждёт владельца' : (lease.pid ? 'процесс ' + lease.pid : 'ждёт перезапуска');
        row.appendChild(el('span', null, lease.role + ' (' + lease.kind + '), ' + lease.prds.join(', ') + ' — ' + state +
          (lease.failures ? ', сбоев ' + lease.failures : '')));
        list.appendChild(row);
      });
      panel.appendChild(list);
    }
    root.appendChild(panel);
  }
});
