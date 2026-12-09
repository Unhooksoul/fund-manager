/* 资金管理：表格排序、筛选、移动端菜单 —— 无外部依赖 */
(function () {
  'use strict';

  // 通用表格排序：点击表头，按 data-val（无则文本）排序
  document.querySelectorAll('table.sortable').forEach(function (table) {
    var headers = table.querySelectorAll('thead th:not(.nosort)');
    headers.forEach(function (th, colIndex) {
      th.addEventListener('click', function () {
        var tbody = table.querySelector('tbody');
        var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'))
          .filter(function (r) { return !r.classList.contains('empty-row'); });
        var asc = !th.classList.contains('sorted-asc');
        headers.forEach(function (h) { h.classList.remove('sorted-asc', 'sorted-desc'); });
        th.classList.add(asc ? 'sorted-asc' : 'sorted-desc');
        rows.sort(function (a, b) {
          var ca = a.children[colIndex], cb = b.children[colIndex];
          if (!ca || !cb) return 0;
          var va = ca.getAttribute('data-val');
          var vb = cb.getAttribute('data-val');
          if (va === null) va = ca.textContent.trim();
          if (vb === null) vb = cb.textContent.trim();
          var na = parseFloat(String(va).replace(/[,¥%]/g, ''));
          var nb = parseFloat(String(vb).replace(/[,¥%]/g, ''));
          var result;
          if (!isNaN(na) && !isNaN(nb)) result = na - nb;
          else result = String(va).localeCompare(String(vb), 'zh-CN');
          return asc ? result : -result;
        });
        rows.forEach(function (r) { tbody.appendChild(r); });
      });
    });
  });

  // 移动端表格转卡片：给有 data-label 的表格加类
  function applyCardLayout() {
    if (window.innerWidth <= 760) {
      document.querySelectorAll('table').forEach(function (t) {
        var firstRow = t.querySelector('tbody tr');
        if (firstRow && firstRow.querySelector('td[data-label]')) {
          t.classList.add('responsive-card');
        }
      });
    } else {
      document.querySelectorAll('table.responsive-card').forEach(function (t) {
        t.classList.remove('responsive-card');
      });
    }
  }
  applyCardLayout();
  window.addEventListener('resize', applyCardLayout);

  // 移动端侧边栏
  var menuBtn = document.getElementById('menuBtn');
  var sidebar = document.getElementById('sidebar');
  var overlay = document.getElementById('overlay');
  function closeMenu() {
    if (sidebar) sidebar.classList.remove('open');
    if (overlay) overlay.classList.remove('show');
  }
  if (menuBtn) menuBtn.addEventListener('click', function () {
    if (sidebar) sidebar.classList.toggle('open');
    if (overlay) overlay.classList.toggle('show');
  });
  if (overlay) overlay.addEventListener('click', closeMenu);

  // 存款页筛选（全局函数，供 onchange 调用）
  window.filterTable = function () {
    var table = document.getElementById('depositTable');
    if (!table) return;
    var accountSel = document.getElementById('accountFilter');
    var search = document.getElementById('tableSearch');
    var acc = accountSel ? accountSel.value : '';
    var q = search ? search.value.trim().toLowerCase() : '';
    table.querySelectorAll('tbody tr').forEach(function (tr) {
      var dataAcc = tr.getAttribute('data-account') || '';
      var text = tr.textContent.toLowerCase();
      var show = (!acc || dataAcc === acc) && (!q || text.indexOf(q) >= 0);
      tr.style.display = show ? '' : 'none';
    });
  };

  // 结清页：到账金额与利息互斥提示
  var totalInput = document.getElementById('actualTotal');
  var interestInput = document.getElementById('actualInterest');
  if (totalInput && interestInput) {
    totalInput.addEventListener('input', function () {
      interestInput.disabled = !!this.value;
    });
    interestInput.addEventListener('input', function () {
      totalInput.disabled = !!this.value;
    });
  }
})();
