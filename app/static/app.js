/* 资金管理 v3 · 交互脚本（无外部依赖）
   包含：表格排序、实时模糊搜索+高亮、分页、分段控件、折叠、移动端卡片化、上传文件名显示 */
(function () {
  'use strict';

  /* ---------- 通用表格排序 ---------- */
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
        if (window.__applyPaging) window.__applyPaging();
      });
    });
  });

  /* ---------- 移动端表格转卡片 ---------- */
  function applyCardLayout() {
    if (window.innerWidth <= 760) {
      document.querySelectorAll('table').forEach(function (t) {
        var firstRow = t.querySelector('tbody tr');
        if (firstRow && firstRow.querySelector('td[data-label]')) t.classList.add('responsive-card');
      });
    } else {
      document.querySelectorAll('table.responsive-card').forEach(function (t) {
        t.classList.remove('responsive-card');
      });
    }
  }
  applyCardLayout();
  window.addEventListener('resize', applyCardLayout);

  /* ---------- 移动端侧边栏 ---------- */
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

  /* ---------- 分段控件（Segmented Control / Tabs） ---------- */
  document.querySelectorAll('.segmented, .tabs').forEach(function (seg) {
    var buttons = seg.querySelectorAll('button[data-target]');
    var group = seg.getAttribute('data-group');
    buttons.forEach(function (btn) {
      btn.addEventListener('click', function () {
        buttons.forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        document.querySelectorAll('[data-pane-group="' + group + '"]').forEach(function (pane) {
          pane.classList.toggle('active', pane.id === btn.getAttribute('data-target'));
        });
      });
    });
  });

  /* ============================================================
     实时模糊搜索 + 高亮 + 分页（存款理财页）
     ============================================================ */
  var searchInput = document.getElementById('fuzzySearch');
  var table = document.getElementById('depositTable');

  if (table) {
    var tbody = table.querySelector('tbody');
    var allRows = Array.prototype.slice.call(tbody.querySelectorAll('tr'))
      .filter(function (r) { return !r.classList.contains('empty-row'); });
    // 每页条数：默认 100，用户选择后存本地
    var pageSizeSel = document.getElementById('pageSizeSel');
    var savedSize = null;
    try { savedSize = localStorage.getItem('fund_page_size'); } catch (e) { savedSize = null; }
    if (savedSize && pageSizeSel) {
      var opt = pageSizeSel.querySelector('option[value="' + savedSize + '"]');
      if (opt) pageSizeSel.value = savedSize;
    }
    var pageSize = parseInt((pageSizeSel && pageSizeSel.value) || '100', 10) || 100;
    if (pageSizeSel) pageSizeSel.addEventListener('change', function () {
      pageSize = parseInt(this.value, 10) || 100;
      try { localStorage.setItem('fund_page_size', String(pageSize)); } catch (e) {}
      currentPage = 1;
      updatePaging();
    });
    var currentPage = 1;
    var filtered = allRows.slice();
    var accountSel = document.getElementById('accountFilter');
    var resultCountEl = document.getElementById('resultCount');
    var pageInfo = document.getElementById('pageInfo');
    var pager = document.getElementById('pager');
    var clearBtn = document.getElementById('searchClear');

    allRows.forEach(function (r) {
      var cell = r.querySelector('td:nth-child(2)');
      if (cell) r.dataset.rawHtml = cell.innerHTML;
    });

    function fuzzyScore(text, query) {
      if (!query) return 0;
      var t = text.toLowerCase();
      var q = query.toLowerCase();
      var idx = t.indexOf(q);
      if (idx >= 0) return 1000 - idx;
      var pos = -1, score = 0;
      for (var i = 0; i < q.length; i++) {
        var f = t.indexOf(q[i], pos + 1);
        if (f < 0) return -1;
        score += 1;
        pos = f;
      }
      return score;
    }

    function highlight(row, terms) {
      var cell = row.querySelector('td:nth-child(2)');
      if (!cell || row.dataset.rawHtml === undefined) return;
      cell.innerHTML = row.dataset.rawHtml;
      if (!terms.length) return;
      var link = cell.querySelector('a') || cell;
      var text = link.textContent;
      var lower = text.toLowerCase();
      var best = null;
      for (var i = 0; i < terms.length; i++) {
        var idx = lower.indexOf(terms[i]);
        if (idx >= 0) { best = { start: idx, len: terms[i].length }; break; }
      }
      if (best) {
        link.textContent = '';
        link.appendChild(document.createTextNode(text.slice(0, best.start)));
        var m = document.createElement('mark');
        m.textContent = text.substr(best.start, best.len);
        link.appendChild(m);
        link.appendChild(document.createTextNode(text.slice(best.start + best.len)));
      }
    }

    function applyFilters() {
      var q = (searchInput && searchInput.value || '').trim();
      var terms = q ? q.replace(/[，,]/g, ' ').split(/\s+/).filter(Boolean) : [];
      var acc = accountSel ? accountSel.value : '';

      filtered = allRows.filter(function (row) {
        if (acc && row.getAttribute('data-account') !== acc) return false;
        if (!terms.length) return true;
        var hay = (row.getAttribute('data-hay') || row.textContent).toLowerCase();
        for (var i = 0; i < terms.length; i++) {
          if (fuzzyScore(hay, terms[i]) < 0) return false;
        }
        return true;
      });

      if (terms.length) {
        filtered.sort(function (a, b) {
          var sa = 0, sb = 0;
          var ha = (a.getAttribute('data-hay') || '').toLowerCase();
          var hb = (b.getAttribute('data-hay') || '').toLowerCase();
          terms.forEach(function (t) { sa += Math.max(fuzzyScore(ha, t), 0); sb += Math.max(fuzzyScore(hb, t), 0); });
          return sb - sa;
        });
      }

      allRows.forEach(function (r) { r.style.display = 'none'; });
      filtered.forEach(function (r) { highlight(r, terms); });
      currentPage = 1;
      if (resultCountEl) resultCountEl.textContent = filtered.length;
      if (clearBtn) clearBtn.hidden = !q;
      updatePaging();
    }

    function updatePaging() {
      var total = filtered.length;
      var pages = Math.max(1, Math.ceil(total / pageSize));
      if (currentPage > pages) currentPage = pages;
      var start = (currentPage - 1) * pageSize;
      var end = start + pageSize;
      filtered.forEach(function (r, i) {
        r.style.display = (i >= start && i < end) ? '' : 'none';
      });
      if (pageInfo) pageInfo.textContent = '第 ' + currentPage + ' / ' + pages + ' 页 · 共 ' + total + ' 条';
      if (pager) pager.style.display = pages > 1 ? 'flex' : 'none';
    }

    window.__applyPaging = updatePaging;
    window.applyFilters = applyFilters;

    var prevPage = document.getElementById('prevPage');
    var nextPage = document.getElementById('nextPage');
    if (prevPage) prevPage.addEventListener('click', function () {
      if (currentPage > 1) { currentPage--; updatePaging(); }
    });
    if (nextPage) nextPage.addEventListener('click', function () {
      var pages = Math.max(1, Math.ceil(filtered.length / pageSize));
      if (currentPage < pages) { currentPage++; updatePaging(); }
    });

    var t = null;
    if (searchInput) searchInput.addEventListener('input', function () {
      clearTimeout(t);
      t = setTimeout(applyFilters, 120);
    });
    if (clearBtn) clearBtn.addEventListener('click', function () {
      searchInput.value = ''; applyFilters(); searchInput.focus();
    });
    if (accountSel) accountSel.addEventListener('change', applyFilters);

    // 支持从总览跳转时带 ?q= 预填搜索（账户/月份/产品下钻）
    try {
      var urlQ = new URLSearchParams(window.location.search).get('q');
      if (urlQ && searchInput) { searchInput.value = urlQ; }
    } catch (e) {}
    applyFilters();
  }

  /* ---------- 本金折现趋势：账户视角切换 ---------- */
  var discountSel = document.getElementById('discountAccount');
  var discountBox = document.getElementById('discountChartBox');
  var discountStat = document.querySelector('#pane-discount .stat-strip');
  var discountHint = document.getElementById('discountHint');
  if (discountSel && discountBox) {
    var views = {};
    var dataEl = document.getElementById('discountData');
    if (dataEl) { try { views = JSON.parse(dataEl.textContent); } catch (e) { views = {}; } }
    var templates = document.querySelectorAll('#discountViews template[data-view]');
    function renderDiscount(key) {
      var tpl = null;
      templates.forEach(function (t) { if (t.getAttribute('data-view') === key) tpl = t; });
      if (tpl) discountBox.innerHTML = tpl.innerHTML;
      var v = views[key] || views['__all__'];
      if (!v || !discountStat) return;
      var cells = discountStat.querySelectorAll('b');
      if (cells.length >= 3) {
        var fmt = function (n) { return Number(n || 0).toLocaleString('zh-CN', {minimumFractionDigits:2, maximumFractionDigits:2}); };
        cells[0].textContent = '¥' + fmt(v.total_nominal);
        cells[1].textContent = '¥' + fmt(v.total_discounted);
        cells[2].textContent = '¥' + fmt(v.loss);
      }
      if (discountHint) {
        discountHint.textContent = key === '__all__'
          ? '折现价值 = 各笔本金 ÷ (1+折现率)^(剩余天数/365)。折损越大，说明资金回笼越靠后；已到期本金按面值计入。'
          : '当前视角：' + key + '。折现价值 = 各笔本金 ÷ (1+折现率)^(剩余天数/365)；已到期本金按面值计入。';
      }
    }
    discountSel.addEventListener('change', function () { renderDiscount(this.value); });
    renderDiscount(discountSel.value || '__all__');
  }

  /* ---------- 图表下钻关联 + 点击放大 ---------- */
  (function () {
    var box = document.getElementById('chartLightbox');
    var titleEl = document.getElementById('lightboxTitle');
    var chartEl = document.getElementById('lightboxChart');
    var lastFocus = null;

    // === 关联明细 ===
    var drillPanel = document.getElementById('drillPanel');
    var drillDataEl = document.getElementById('drillData');
    var allRows = [];
    if (drillDataEl) { try { allRows = JSON.parse(drillDataEl.textContent) || []; } catch (e) { allRows = []; } }
    var fmt = function (n) { return Number(n || 0).toLocaleString('zh-CN', {minimumFractionDigits:2, maximumFractionDigits:2}); };
    var esc = function (s) { var d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML; };
    var DIM = {
      account: {label:'账户', match: function(r,k){ return r.account === k; }},
      product: {label:'产品', match: function(r,k){ var p = r.product || ''; return p === k || p.indexOf(k) === 0 || k.indexOf(p) === 0; }},
      month:   {label:'月份', match: function(r,k){ return r.month === k; }},
      tier:    {label:'档位', match: function(r,k){ return r.tier === k; }},
    };
    function drill(field, key) {
      if (!drillPanel || !DIM[field]) return false;
      var dim = DIM[field];
      var rows = allRows.filter(function (r) { return dim.match(r, key); });
      if (!rows.length) return true; // 命中维度但无数据，仍关掉放大
      var sum = function (f) { return rows.reduce(function (a, r) { return a + Number(r[f] || 0); }, 0); };
      var title = document.getElementById('drillTitle');
      var desc = document.getElementById('drillDesc');
      var stats = document.getElementById('drillStats');
      var tbody = document.getElementById('drillBody');
      var more = document.getElementById('drillMore');
      if (title) title.textContent = dim.label + '：' + key;
      if (desc) desc.textContent = '以下 ' + rows.length + ' 笔存款构成了图表中的这个数据点，可直接查看明细。';
      if (stats) {
        stats.innerHTML = ''
          + '<div><span>笔数</span><b>' + rows.length + '</b></div>'
          + '<div><span>本金合计</span><b>¥' + fmt(sum('principal')) + '</b></div>'
          + '<div><span>利息合计</span><b class="c-amber">¥' + fmt(sum('interest')) + '</b></div>'
          + '<div><span>本息合计</span><b class="c-blue">¥' + fmt(sum('total')) + '</b></div>';
      }
      if (tbody) {
        rows.sort(function (a, b) { return (a.maturity_date || '').localeCompare(b.maturity_date || ''); });
        tbody.innerHTML = rows.map(function (r) {
          var rem = r.remaining;
          var badge = rem == null ? '<span class="badge b-gray">无日期</span>'
            : '<span class="badge ' + (rem < 0 ? 'b-red' : (rem <= 30 ? 'b-amber' : 'b-green')) + '">' + rem + ' 天</span>';
          return '<tr>'
            + '<td data-label="账户">' + esc(r.account) + '</td>'
            + '<td data-label="产品" title="' + esc(r.product) + '">' + esc((r.product || '—').slice(0, 22)) + '</td>'
            + '<td class="num" data-label="本金">' + fmt(r.principal) + '</td>'
            + '<td class="num" data-label="利息">' + fmt(r.interest) + '</td>'
            + '<td class="num" data-label="本息"><strong>' + fmt(r.total) + '</strong></td>'
            + '<td data-label="到期日">' + esc(r.maturity_date) + '</td>'
            + '<td class="num" data-label="剩余">' + badge + '</td>'
            + '</tr>';
        }).join('');
      }
      if (more) {
        var q = encodeURIComponent(key);
        more.href = '/deposits?q=' + q;
      }
      drillPanel.hidden = false;
      drillPanel.scrollIntoView({behavior:'smooth', block:'start'});
      return true;
    }
    var closeBtn = document.getElementById('drillClose');
    if (closeBtn) closeBtn.addEventListener('click', function () { drillPanel.hidden = true; });
    // 表格行也可点
    document.addEventListener('click', function (e) {
      var row = e.target.closest('.drill-row');
      if (row) { drill(row.getAttribute('data-drill'), row.getAttribute('data-key')); return; }
    });

    // === 图表放大（非下钻区域） ===
    if (!box) return;
    function openChart(svg) {
      if (!svg || !titleEl || !chartEl) return;
      lastFocus = document.activeElement;
      var title = '图表详情';
      var host = svg.closest('.panel, .chart-panel, .chart-box');
      if (host) {
        var h = host.querySelector('h2');
        if (!h && host.parentElement) h = host.parentElement.querySelector('h2');
        if (h && h.textContent.trim()) title = h.textContent.trim();
      }
      titleEl.textContent = title;
      chartEl.innerHTML = '';
      var clone = svg.cloneNode(true);
      clone.removeAttribute('width'); clone.removeAttribute('height');
      clone.style.width = '100%'; clone.style.height = 'auto';
      chartEl.appendChild(clone);
      box.hidden = false;
      document.body.style.overflow = 'hidden';
      var btn = box.querySelector('.lightbox-close');
      if (btn) btn.focus();
    }
    function closeChart() {
      if (!box || box.hidden) return;
      box.hidden = true;
      chartEl.innerHTML = '';
      document.body.style.overflow = '';
      if (lastFocus && lastFocus.focus) lastFocus.focus();
    }
    document.addEventListener('click', function (e) {
      if (e.target.closest('#chartLightbox')) return;
      if (e.target.closest('.drill-row')) return;
      var svg = e.target.closest('svg');
      if (!svg || !svg.closest('.panel, .chart-box')) return;
      if (svg.closest('.logo, .brand')) return;
      // 命中可下钻元素：显示关联明细；否则放大整图
      var hit = e.target.closest('[data-drill]');
      if (hit && drill(hit.getAttribute('data-drill'), hit.getAttribute('data-key'))) return;
      openChart(svg);
    });
    box.addEventListener('click', function (e) {
      if (e.target.hasAttribute('data-close')) closeChart();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') closeChart();
    });
  })();

  /* ---------- 上传文件名显示 ---------- */
  var fileInput = document.getElementById('fileInput');
  var pickedName = document.getElementById('pickedName');
  if (fileInput && pickedName) {
    fileInput.addEventListener('change', function () {
      if (!this.files || !this.files.length) { pickedName.textContent = '未选择文件'; return; }
      var names = Array.prototype.map.call(this.files, function (f) { return f.name; });
      pickedName.textContent = names.length > 2 ? names.slice(0, 2).join('、') + ' 等 ' + names.length + ' 个文件' : names.join('、');
    });
  }

  /* ---------- 结清页互斥 ---------- */
  var totalInput = document.getElementById('actualTotal');
  var interestInput = document.getElementById('actualInterest');
  if (totalInput && interestInput) {
    totalInput.addEventListener('input', function () { interestInput.disabled = !!this.value; });
    interestInput.addEventListener('input', function () { totalInput.disabled = !!this.value; });
  }
})();
