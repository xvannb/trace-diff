(function () {
  'use strict';

  var STORAGE_LANG_KEY = 'trace_diff_lang';

  var I18N = {
    zh: {
      modeDiff: '对比',
      modeSingle: '单次',
      loadBtn: '载入会话',
      kpiTokens: 'Tokens',
      kpiCache: '缓存',
      kpiAnomalies: '异常',
      kpiDelta: '差值',
      kpiSteps: '步数',
      trackTitle: '步进消耗与缓存',
      legCache: '缓存命中',
      legUncached: '未命中',
      legWrite: '缓存写入',
      legRef: 'Run A',
      lblTokensTrack: 'Tokens',
      lblCacheTrack: '缓存命中率',
      ledgerAnomalies: '异常锚点',
      ledgerSteps: '步骤清单',
      tabAnomalies: '异常',
      tabSteps: '全部步骤',
      colStep: '步骤',
      colSignal: '异常',
      colTool: '工具',
      colMetric: '特征',
      colImpact: '损失',
      colTokens: 'Tokens',
      colCache: '缓存',
      colDelta: '较 A 差值',
      colTime: '耗时',
      emptyAnomalies: '未检测到异常',
      stepPrefix: 'Step ',
      nominal: '正常',
      degraded: '降级',
      inspTool: '工具调用',
      inspSplit: 'Token 拆解',
      inspTrace: '归因信号',
      inspStepDiff: '步骤详情',
      mMetric: '指标',
      mRunB: 'Run B',
      mRunA: 'Run A',
      mDelta: '差值',
      mTokens: 'Tokens',
      rCacheRead: '缓存命中',
      rUncached: '未命中输入',
      rCacheWrite: '缓存写入',
      rOutput: '输出',
      rTotal: '总计',
      loadTitle: '载入会话',
      uploadSec: '文件导入',
      demoBtn: '内置示例',
      dropLabel: '拖放 .jsonl / .json 或点击选择（1 个单次 / 2 个对比）',
      parseBtn: '解析',
      localSec: '本机最近会话',
      refreshBtn: '刷新',
      openBtn: '载入',
      compareBtn: '对比',
      emptyLocal: '未发现本机会话文件',
      loading: '载入中…',
      errParse: '解析失败，请确认文件为有效 JSONL / JSON 轨迹',
      kinds: {
        cache_bust: '缓存击穿',
        thrashing: '工具空转',
        context_spike: '上下文暴涨'
      }
    },
    en: {
      modeDiff: 'Diff',
      modeSingle: 'Single',
      loadBtn: 'Load',
      kpiTokens: 'Tokens',
      kpiCache: 'Cache',
      kpiAnomalies: 'Anomalies',
      kpiDelta: 'Delta',
      kpiSteps: 'Steps',
      trackTitle: 'Step telemetry',
      legCache: 'Cache read',
      legUncached: 'Uncached',
      legWrite: 'Cache write',
      legRef: 'Run A',
      lblTokensTrack: 'Tokens',
      lblCacheTrack: 'Cache hit',
      ledgerAnomalies: 'Anomalies',
      ledgerSteps: 'All steps',
      tabAnomalies: 'Anomalies',
      tabSteps: 'All steps',
      colStep: 'Step',
      colSignal: 'Signal',
      colTool: 'Tool',
      colMetric: 'Metric',
      colImpact: 'Impact',
      colTokens: 'Tokens',
      colCache: 'Cache',
      colDelta: 'Delta vs A',
      colTime: 'Time',
      emptyAnomalies: 'No anomalies detected',
      stepPrefix: 'Step ',
      nominal: 'Nominal',
      degraded: 'Degraded',
      inspTool: 'Tool call',
      inspSplit: 'Token split',
      inspTrace: 'Attribution',
      inspStepDiff: 'Step trace',
      mMetric: 'Metric',
      mRunB: 'Run B',
      mRunA: 'Run A',
      mDelta: 'Delta',
      mTokens: 'Tokens',
      rCacheRead: 'Cache read',
      rUncached: 'Uncached in',
      rCacheWrite: 'Cache write',
      rOutput: 'Output',
      rTotal: 'Total',
      loadTitle: 'Load session',
      uploadSec: 'Import files',
      demoBtn: 'Built-in demo',
      dropLabel: 'Drop .jsonl / .json or click (1 file single / 2 files diff)',
      parseBtn: 'Analyze',
      localSec: 'Local sessions',
      refreshBtn: 'Refresh',
      openBtn: 'Load',
      compareBtn: 'Compare',
      emptyLocal: 'No local session logs found',
      loading: 'Loading…',
      errParse: 'Failed to parse trace file. Check JSONL / JSON format.',
      kinds: {
        cache_bust: 'Cache Bust',
        thrashing: 'Thrashing',
        context_spike: 'Context Spike'
      }
    }
  };

  function loadInitialLang() {
    try {
      var saved = window.localStorage.getItem(STORAGE_LANG_KEY);
      if (saved === 'zh' || saved === 'en') return saved;
    } catch (_) {
      // Ignore storage failures
    }
    return 'zh';
  }

  var state = {
    lang: loadInitialLang(),
    data: null,          // DiffReport or SessionReport from API
    viewMode: 'diff',    // 'diff' | 'single'
    tab: 'anomalies',    // 'anomalies' | 'steps'
    selectedStep: null,  // 1-indexed step number
    drawerOpen: false,
    loadOpen: false,
    pendingFiles: [],
    localSessions: [],
    pickedA: null,
    pickedB: null,
    lastFocus: null
  };

  // DOM refs
  var elRunTag = document.getElementById('run-tag');
  var btnModeDiff = document.getElementById('btn-mode-diff');
  var btnModeSingle = document.getElementById('btn-mode-single');
  var btnOpenLoad = document.getElementById('btn-open-load');
  var btnLang = document.getElementById('btn-lang');
  var elKpiStrip = document.getElementById('kpi-strip');
  var elTrackTitle = document.getElementById('track-title');
  var elLegCache = document.getElementById('leg-cache');
  var elLegUncached = document.getElementById('leg-uncached');
  var elLegWrite = document.getElementById('leg-write');
  var elLegRef = document.getElementById('leg-ref');
  var elLegendRef = document.getElementById('legend-ref');
  var elLblTokensTrack = document.getElementById('lbl-tokens-track');
  var elLblCacheTrack = document.getElementById('lbl-cache-track');
  var elTokenScale = document.getElementById('token-scale');
  var elTokenBars = document.getElementById('token-bars');
  var elCacheBars = document.getElementById('cache-bars');
  var elAxisRow = document.getElementById('axis-row');
  var elLedgerTitle = document.getElementById('ledger-title');
  var btnTabAnom = document.getElementById('tab-anomalies');
  var btnTabSteps = document.getElementById('tab-steps');
  var elTableHead = document.getElementById('table-head');
  var elTableBody = document.getElementById('table-body');

  var elDrawerScrim = document.getElementById('drawer-scrim');
  var elDrawer = document.getElementById('inspector-drawer');
  var elInspStep = document.getElementById('insp-step');
  var elInspBadge = document.getElementById('insp-badge');
  var elInspBody = document.getElementById('insp-body');
  var btnPrev = document.getElementById('btn-prev');
  var btnNext = document.getElementById('btn-next');
  var btnCloseDrawer = document.getElementById('btn-close-drawer');

  var elLoadScrim = document.getElementById('load-scrim');
  var elLoadDialog = document.getElementById('load-dialog');
  var elLoadTitle = document.getElementById('load-dialog-title');
  var btnCloseLoad = document.getElementById('btn-close-load');
  var elLblUploadSec = document.getElementById('lbl-upload-sec');
  var btnLoadDemo = document.getElementById('btn-load-demo');
  var elDropZone = document.getElementById('drop-zone');
  var elFileInput = document.getElementById('file-input');
  var elDropLabel = document.getElementById('drop-label');
  var elFileSlots = document.getElementById('file-slots');
  var elSlotAName = document.getElementById('slot-a-name');
  var elSlotBWrap = document.getElementById('slot-b-wrap');
  var elSlotBName = document.getElementById('slot-b-name');
  var btnParseFiles = document.getElementById('btn-parse-files');
  var elLoadError = document.getElementById('load-error');
  var elLblLocalSec = document.getElementById('lbl-local-sec');
  var btnRefreshSessions = document.getElementById('btn-refresh-sessions');
  var elLocalDiffBar = document.getElementById('local-diff-bar');
  var elLocalAName = document.getElementById('local-a-name');
  var elLocalBName = document.getElementById('local-b-name');
  var btnCompareLocal = document.getElementById('btn-compare-local');
  var elSessionList = document.getElementById('session-list');

  function t(key) {
    return I18N[state.lang][key];
  }

  function kindLabel(kind) {
    return (I18N[state.lang].kinds && I18N[state.lang].kinds[kind]) || kind;
  }

  function sourceLabel(src) {
    if (src === 'antigravity') return 'Antigravity';
    if (src === 'codex') return 'Codex';
    if (src === 'claude_code') return 'Claude';
    return src || 'Trace';
  }

  function displayTitle(summary) {
    if (!summary) return '';
    return summary.title || summary.file_name || '';
  }

  function formatMetricSummary(metric) {
    var text = String(metric == null ? '' : metric);
    if (state.lang !== 'zh') return text;
    var loopMatch = text.match(/^(\d+)x loop \/ (\d+) steps$/i);
    if (loopMatch) {
      return loopMatch[1] + ' 次循环 / ' + loopMatch[2] + ' 步';
    }
    var errMatch = text.match(/^(\d+) consecutive errors$/i);
    if (errMatch) {
      return '连续 ' + errMatch[1] + ' 次失败';
    }
    return text;
  }

  function localizeError(rawMsg) {
    if (!rawMsg) return t('errParse');
    if (state.lang !== 'zh') return rawMsg;
    var low = String(rawMsg).toLowerCase();
    if (low.indexOf('access denied') !== -1 || low.indexOf('forbidden') !== -1) return '无权访问该路径';
    if (low.indexOf('not found') !== -1) return '会话文件不存在';
    if (low.indexOf('exceeds') !== -1 || low.indexOf('25 mb') !== -1) return '文件超过 25 MB 限制';
    if (low.indexOf('no valid') !== -1) return '未解析到有效轨迹步骤';
    if (low.indexOf('not permitted') !== -1) return '请求参数不合法';
    return t('errParse');
  }

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtTokens(n) {
    var abs = Math.abs(n);
    var sign = n < 0 ? '-' : '';
    if (abs >= 1000000) return sign + (abs / 1000000).toFixed(2) + 'M';
    if (abs >= 1000) return sign + (abs / 1000).toFixed(1) + 'k';
    return String(n);
  }

  function fmtSignedTokens(n) {
    return (n > 0 ? '+' : '') + fmtTokens(n);
  }

  function fmtSignedPct(n) {
    var rounded = Math.round(n * 10) / 10;
    return (rounded > 0 ? '+' : '') + rounded.toFixed(1) + '%';
  }

  function hasPair() {
    return state.data && state.data.mode === 'diff';
  }

  function isDiffActive() {
    return hasPair() && state.viewMode === 'diff';
  }

  function primaryReport() {
    if (!state.data) return null;
    return state.data.mode === 'diff' ? state.data.run_b : state.data;
  }

  function refReport() {
    if (!isDiffActive()) return null;
    return state.data.run_a;
  }

  function findAnomalyForStep(report, stepNum) {
    if (!report || !report.anomalies) return null;
    for (var i = 0; i < report.anomalies.length; i++) {
      var a = report.anomalies[i];
      if (stepNum >= a.step_start && stepNum <= a.step_end) return a;
    }
    return null;
  }

  function applyStaticCopy() {
    document.documentElement.lang = state.lang === 'en' ? 'en' : 'zh-CN';
    btnModeDiff.textContent = t('modeDiff');
    btnModeSingle.textContent = t('modeSingle');
    btnOpenLoad.textContent = t('loadBtn');
    btnLang.textContent = state.lang === 'zh' ? '中 / EN' : 'EN / 中';

    elTrackTitle.textContent = t('trackTitle');
    elLegCache.textContent = t('legCache');
    elLegUncached.textContent = t('legUncached');
    elLegWrite.textContent = t('legWrite');
    elLegRef.textContent = t('legRef');
    elLblTokensTrack.textContent = t('lblTokensTrack');
    elLblCacheTrack.textContent = t('lblCacheTrack');

    elLoadTitle.textContent = t('loadTitle');
    elLblUploadSec.textContent = t('uploadSec');
    btnLoadDemo.textContent = t('demoBtn');
    elDropLabel.textContent = t('dropLabel');
    btnParseFiles.textContent = t('parseBtn');
    elLblLocalSec.textContent = t('localSec');
    btnRefreshSessions.textContent = t('refreshBtn');
    btnCompareLocal.textContent = t('compareBtn');
  }

  function renderModeControls() {
    var pair = hasPair();
    btnModeDiff.disabled = !pair;
    if (!pair && state.viewMode === 'diff') {
      state.viewMode = 'single';
    }
    btnModeDiff.setAttribute('aria-selected', isDiffActive() ? 'true' : 'false');
    btnModeSingle.setAttribute('aria-selected', !isDiffActive() ? 'true' : 'false');
  }

  function renderKpis() {
    var primary = primaryReport();
    if (!primary) return;
    var s = primary.summary;
    var diffOn = isDiffActive();

    if (diffOn) {
      var ref = refReport();
      var d = state.data.delta;
      var tag = displayTitle(ref.summary) + ' / ' + displayTitle(s);
      elRunTag.textContent = tag;
      elRunTag.title = tag;
      elLegendRef.style.display = 'inline-flex';

      var tokDeltaCls = d.total_tokens > 0 ? 'is-fault' : (d.total_tokens < 0 ? 'is-ok' : 'is-muted');
      var cacheDeltaCls = d.cache_pct < 0 ? 'is-fault' : (d.cache_pct > 0 ? 'is-ok' : 'is-muted');
      var costSign = d.estimated_cost_usd >= 0 ? '+' : '-';
      var costDeltaStr = costSign + '$' + Math.abs(d.estimated_cost_usd).toFixed(2);

      elKpiStrip.innerHTML =
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiTokens')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num">' + esc(fmtTokens(s.total_tokens)) + '</span>' +
          '<span class="kpi-delta is-muted">vs ' + esc(fmtTokens(ref.summary.total_tokens)) + '</span></span></div>' +
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiCache')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num">' + s.cache_pct.toFixed(0) + '%</span>' +
          '<span class="kpi-delta ' + cacheDeltaCls + '">' + esc(fmtSignedPct(d.cache_pct)) + '</span></span></div>' +
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiAnomalies')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num' + (s.anomaly_count > 0 ? ' is-fault' : '') + '">' + s.anomaly_count + '</span>' +
          '<span class="kpi-delta is-muted">vs ' + ref.summary.anomaly_count + '</span></span></div>' +
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiDelta')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num ' + tokDeltaCls + '">' + esc(fmtSignedTokens(d.total_tokens)) + '</span>' +
          '<span class="kpi-delta is-muted">' + esc(costDeltaStr) + '</span></span></div>';
    } else {
      var singleTag = displayTitle(s);
      elRunTag.textContent = singleTag;
      elRunTag.title = singleTag;
      elLegendRef.style.display = 'none';

      elKpiStrip.innerHTML =
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiTokens')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num">' + esc(fmtTokens(s.total_tokens)) + '</span></span></div>' +
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiCache')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num">' + s.cache_pct.toFixed(0) + '%</span></span></div>' +
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiAnomalies')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num' + (s.anomaly_count > 0 ? ' is-fault' : '') + '">' + s.anomaly_count + '</span></span></div>' +
        '<div class="kpi-cell"><span class="kpi-label">' + esc(t('kpiSteps')) + '</span>' +
          '<span class="kpi-values"><span class="kpi-num">' + s.steps + '</span>' +
          '<span class="kpi-delta is-muted">$' + s.estimated_cost_usd.toFixed(2) + '</span></span></div>';
    }
  }

  function renderTracks() {
    var primary = primaryReport();
    if (!primary) return;
    var steps = primary.steps || [];
    var ref = refReport();
    var refSteps = ref ? ref.steps : [];

    var maxTok = 1;
    steps.forEach(function (s) { if (s.total > maxTok) maxTok = s.total; });
    refSteps.forEach(function (s) { if (s.total > maxTok) maxTok = s.total; });
    maxTok = Math.ceil(maxTok * 1.05);
    elTokenScale.textContent = '0 - ' + fmtTokens(maxTok);

    var count = Math.max(1, steps.length);
    elTokenBars.style.setProperty('--step-count', count);
    elCacheBars.style.setProperty('--step-count', count);
    elAxisRow.style.setProperty('--step-count', count);

    var tHtml = '';
    var cHtml = '';
    var aHtml = '';
    var stride = count > 40 ? 10 : (count > 18 ? 5 : 2);

    var faultStartSteps = [];
    steps.forEach(function (s, idx) {
      if (Boolean(s.anomaly) && (idx === 0 || !steps[idx - 1].anomaly)) {
        faultStartSteps.push(s.step);
      }
    });

    function isNearFaultStart(stepNum) {
      for (var i = 0; i < faultStartSteps.length; i++) {
        var dist = Math.abs(stepNum - faultStartSteps[i]);
        if (dist > 0 && dist <= 2) return true;
      }
      return false;
    }

    steps.forEach(function (s, idx) {
      var isFault = Boolean(s.anomaly);
      var isSel = state.drawerOpen && s.step === state.selectedStep;
      var totalPct = Math.max(2, Math.min(100, (s.total / maxTok) * 100));
      var tot = Math.max(1, s.total);
      var cPct = (s.cache_read / tot) * 100;
      var wPct = (s.cache_write / tot) * 100;
      var uPct = (s.input_new / tot) * 100;
      var oPct = (s.output / tot) * 100;

      var refHtml = '';
      if (ref && idx < refSteps.length) {
        var refBottom = Math.min(98, (refSteps[idx].total / maxTok) * 100);
        refHtml = '<span class="ref-mark" style="bottom:' + refBottom.toFixed(1) + '%"></span>';
      }

      var colClass = 'step-col' + (isFault ? ' is-fault-band' : '') + (isSel ? ' is-selected' : '');
      tHtml +=
        '<button type="button" class="' + colClass + '" data-step="' + s.step + '" aria-label="Step ' + s.step + ' ' + esc(fmtTokens(s.total)) + '" aria-pressed="' + (isSel ? 'true' : 'false') + '">' +
        (isFault ? '<span class="fault-tick" aria-hidden="true"></span>' : '') +
        refHtml +
        '<span class="bar-stack" style="height:' + totalPct.toFixed(1) + '%">' +
        '<span class="seg-cache" style="height:' + cPct.toFixed(1) + '%"></span>' +
        '<span class="seg-write" style="height:' + wPct.toFixed(1) + '%"></span>' +
        '<span class="seg-uncached" style="height:' + uPct.toFixed(1) + '%"></span>' +
        '<span class="seg-output" style="height:' + oPct.toFixed(1) + '%"></span>' +
        '</span></button>';

      var lowClass = s.cache_pct < 50 ? ' is-low' : '';
      cHtml +=
        '<button type="button" class="' + colClass + '" data-step="' + s.step + '" aria-label="Step ' + s.step + ' cache ' + s.cache_pct + '%" aria-pressed="' + (isSel ? 'true' : 'false') + '">' +
        '<span class="cache-bar' + lowClass + '" style="height:' + Math.max(2, s.cache_pct).toFixed(1) + '%"></span>' +
        '</button>';

      var isFaultStart = isFault && (idx === 0 || !steps[idx - 1].anomaly);
      var isEdge = (s.step === 1 || s.step === count);
      var isStride = (s.step % stride === 0) && !isNearFaultStart(s.step);
      var showTick = isFaultStart || (isEdge && !isNearFaultStart(s.step)) || isStride;
      aHtml += '<span class="axis-tick' + (isFaultStart ? ' is-fault' : '') + '">' + (showTick ? s.step : '') + '</span>';
    });

    elTokenBars.innerHTML = tHtml;
    elCacheBars.innerHTML = cHtml;
    elAxisRow.innerHTML = aHtml;
  }

  function renderTable() {
    var primary = primaryReport();
    if (!primary) return;
    var steps = primary.steps || [];
    var anomalies = primary.anomalies || [];
    var ref = refReport();

    btnTabAnom.textContent = t('tabAnomalies') + ' (' + anomalies.length + ')';
    btnTabSteps.textContent = t('tabSteps') + ' (' + steps.length + ')';
    btnTabAnom.setAttribute('aria-selected', state.tab === 'anomalies' ? 'true' : 'false');
    btnTabSteps.setAttribute('aria-selected', state.tab === 'steps' ? 'true' : 'false');
    elLedgerTitle.textContent = state.tab === 'anomalies' ? t('ledgerAnomalies') : t('ledgerSteps');

    if (state.tab === 'anomalies') {
      elTableHead.innerHTML =
        '<tr><th>' + esc(t('colStep')) + '</th>' +
        '<th>' + esc(t('colSignal')) + '</th>' +
        '<th class="col-hide-sm">' + esc(t('colTool')) + '</th>' +
        '<th class="num col-hide-sm">' + esc(t('colMetric')) + '</th>' +
        '<th class="num">' + esc(t('colImpact')) + '</th></tr>';

      if (!anomalies.length) {
        elTableBody.innerHTML = '<tr><td colspan="5" class="empty-cell">' + esc(t('emptyAnomalies')) + '</td></tr>';
        return;
      }

      elTableBody.innerHTML = anomalies.map(function (a) {
        var isSel = state.drawerOpen && state.selectedStep >= a.step_start && state.selectedStep <= a.step_end;
        return '<tr class="row-interactive' + (isSel ? ' is-selected' : '') + '" tabindex="0" data-step="' + a.step_start + '">' +
          '<td class="step-id">' + esc(a.step_label) + '</td>' +
          '<td><span class="signal-tag">' + esc(kindLabel(a.kind)) + '</span></td>' +
          '<td class="tool-mono col-hide-sm">' + esc(a.tool) + '</td>' +
          '<td class="num col-hide-sm">' + esc(formatMetricSummary(a.metric_summary)) + '</td>' +
          '<td class="num delta-fault">+' + esc(fmtTokens(a.wasted_tokens)) + '</td>' +
          '</tr>';
      }).join('');
    } else {
      elTableHead.innerHTML =
        '<tr><th>' + esc(t('colStep')) + '</th>' +
        '<th>' + esc(t('colTool')) + '</th>' +
        '<th class="num">' + esc(t('colTokens')) + '</th>' +
        '<th class="num">' + esc(t('colCache')) + '</th>' +
        '<th class="num col-hide-sm">' + esc(ref ? t('colDelta') : t('colTime')) + '</th></tr>';

      elTableBody.innerHTML = steps.map(function (s, idx) {
        var isSel = state.drawerOpen && s.step === state.selectedStep;
        var anom = findAnomalyForStep(primary, s.step);
        var col5 = '';
        if (ref) {
          var refStep = ref.steps[idx];
          var diffVal = refStep ? (s.total - refStep.total) : s.total;
          col5 = '<span class="' + (diffVal > 20000 ? 'delta-fault' : '') + '">' + esc(fmtSignedTokens(diffVal)) + '</span>';
        } else {
          col5 = (s.duration_ms / 1000).toFixed(1) + 's';
        }
        return '<tr class="row-interactive' + (isSel ? ' is-selected' : '') + '" tabindex="0" data-step="' + s.step + '">' +
          '<td class="step-id">#' + s.step + '</td>' +
          '<td class="tool-mono">' + esc(s.tool) + (anom ? ' <span class="signal-tag">' + esc(kindLabel(anom.kind)) + '</span>' : '') + '</td>' +
          '<td class="num">' + esc(fmtTokens(s.total)) + '</td>' +
          '<td class="num' + (s.cache_pct < 50 ? ' delta-fault' : '') + '">' + s.cache_pct.toFixed(0) + '%</td>' +
          '<td class="num col-hide-sm">' + col5 + '</td>' +
          '</tr>';
      }).join('');
    }
  }

  function renderDrawer() {
    var primary = primaryReport();
    if (!primary || !state.drawerOpen || !state.selectedStep) return;
    var steps = primary.steps || [];
    if (!steps.length) return;

    if (state.selectedStep < 1) state.selectedStep = 1;
    if (state.selectedStep > steps.length) state.selectedStep = steps.length;

    var s = steps[state.selectedStep - 1];
    var ref = refReport();
    var refStep = ref && ref.steps[s.step - 1] ? ref.steps[s.step - 1] : null;
    var anom = findAnomalyForStep(primary, s.step);

    elInspStep.textContent = t('stepPrefix') + s.step;
    if (anom) {
      elInspBadge.textContent = kindLabel(anom.kind);
      elInspBadge.className = 'signal-tag';
    } else {
      elInspBadge.textContent = s.cache_pct >= 80 ? t('nominal') : t('degraded');
      elInspBadge.className = 'signal-tag' + (s.cache_pct >= 80 ? ' is-ok' : '');
    }

    btnPrev.disabled = state.selectedStep <= 1;
    btnNext.disabled = state.selectedStep >= steps.length;

    var tot = Math.max(1, s.total);
    var cW = ((s.cache_read / tot) * 100).toFixed(1);
    var wW = ((s.cache_write / tot) * 100).toFixed(1);
    var uW = ((s.input_new / tot) * 100).toFixed(1);
    var oW = ((s.output / tot) * 100).toFixed(1);

    function metricRow(label, val, rVal, isCacheRead) {
      var refCols = '';
      if (ref) {
        var d = rVal !== null ? (val - rVal) : val;
        var fault = isCacheRead ? (d < -15000) : (d > 15000);
        refCols = '<td class="num">' + (rVal !== null ? esc(fmtTokens(rVal)) : '0') + '</td>' +
          '<td class="num' + (fault ? ' delta-fault' : '') + '">' + esc(fmtSignedTokens(d)) + '</td>';
      }
      return '<tr><td>' + esc(label) + '</td><td class="num">' + esc(fmtTokens(val)) + '</td>' + refCols + '</tr>';
    }

    var headCols = ref
      ? '<tr><th>' + esc(t('mMetric')) + '</th><th class="num">' + esc(t('mRunB')) + '</th><th class="num">' + esc(t('mRunA')) + '</th><th class="num">' + esc(t('mDelta')) + '</th></tr>'
      : '<tr><th>' + esc(t('mMetric')) + '</th><th class="num">' + esc(t('mTokens')) + '</th></tr>';

    var traceHtml = '';
    var causeHtml = '';
    if (anom) {
      var causeText = state.lang === 'en' ? anom.cause_en : anom.cause_zh;
      causeHtml = '<p class="cause-line">' + esc(causeText) + '</p>';
      traceHtml = (anom.evidence || []).map(function (line) {
        return '<span class="diff-line is-' + esc(line.kind) + '">' + esc(line.text) + '</span>';
      }).join('');
    } else {
      traceHtml = '<span class="diff-line is-ctx">' + esc(s.summary || s.tool) + '</span>' +
        (refStep ? '<span class="diff-line is-meta">Run A: ' + esc(refStep.tool + (refStep.target ? '(' + refStep.target + ')' : '')) + '</span>' : '');
    }

    var toolCallStr = s.target ? (s.tool + '(' + s.target + ')') : s.tool;
    elInspBody.innerHTML =
      '<div class="insp-block">' +
        '<h3 class="insp-block-title">' + esc(t('inspTool')) + '</h3>' +
        '<div class="tool-box">' + esc(toolCallStr) + '</div>' +
      '</div>' +
      '<div class="insp-block">' +
        '<h3 class="insp-block-title">' + esc(t('inspSplit')) + '</h3>' +
        '<div class="prop-bar" aria-hidden="true">' +
          '<span class="seg-cache" style="width:' + cW + '%"></span>' +
          '<span class="seg-write" style="width:' + wW + '%"></span>' +
          '<span class="seg-uncached" style="width:' + uW + '%"></span>' +
          '<span class="seg-output" style="width:' + oW + '%"></span>' +
        '</div>' +
        '<table class="kv-table"><thead>' + headCols + '</thead><tbody>' +
          metricRow(t('rCacheRead'), s.cache_read, refStep ? refStep.cache_read : null, true) +
          metricRow(t('rUncached'), s.input_new, refStep ? refStep.input_new : null, false) +
          metricRow(t('rCacheWrite'), s.cache_write, refStep ? refStep.cache_write : null, false) +
          metricRow(t('rOutput'), s.output, refStep ? refStep.output : null, false) +
          metricRow(t('rTotal'), s.total, refStep ? refStep.total : null, false) +
        '</tbody></table>' +
      '</div>' +
      '<div class="insp-block">' +
        '<h3 class="insp-block-title">' + esc(anom ? t('inspTrace') : t('inspStepDiff')) + '</h3>' +
        causeHtml +
        '<pre class="diff-code">' + traceHtml + '</pre>' +
      '</div>';
  }

  function renderAll() {
    applyStaticCopy();
    renderModeControls();
    renderKpis();
    renderTracks();
    renderTable();
    if (state.drawerOpen) {
      renderDrawer();
    }
    if (state.loadOpen) {
      renderSessionList();
    }
  }

  function openDrawer(stepNum) {
    state.selectedStep = stepNum;
    if (!state.drawerOpen) {
      state.lastFocus = document.activeElement;
      state.drawerOpen = true;
      elDrawerScrim.hidden = false;
      elDrawer.hidden = false;
      window.requestAnimationFrame(function () {
        elDrawerScrim.classList.add('is-open');
        elDrawer.classList.add('is-open');
      });
    }
    renderTracks();
    renderTable();
    renderDrawer();
    btnCloseDrawer.focus();
  }

  function closeDrawer() {
    if (!state.drawerOpen) return;
    state.drawerOpen = false;
    elDrawerScrim.classList.remove('is-open');
    elDrawer.classList.remove('is-open');
    window.setTimeout(function () {
      if (!state.drawerOpen) {
        elDrawerScrim.hidden = true;
        elDrawer.hidden = true;
      }
    }, 200);
    renderTracks();
    renderTable();
    if (state.lastFocus && typeof state.lastFocus.focus === 'function') {
      state.lastFocus.focus();
    }
  }

  function openLoadDialog() {
    closeDrawer();
    state.lastFocus = document.activeElement;
    state.loadOpen = true;
    elLoadError.hidden = true;
    elLoadScrim.hidden = false;
    elLoadDialog.hidden = false;
    window.requestAnimationFrame(function () {
      elLoadScrim.classList.add('is-open');
      elLoadDialog.classList.add('is-open');
    });
    fetchLocalSessions();
    btnCloseLoad.focus();
  }

  function closeLoadDialog() {
    if (!state.loadOpen) return;
    state.loadOpen = false;
    elLoadScrim.classList.remove('is-open');
    elLoadDialog.classList.remove('is-open');
    window.setTimeout(function () {
      if (!state.loadOpen) {
        elLoadScrim.hidden = true;
        elLoadDialog.hidden = true;
      }
    }, 200);
    if (state.lastFocus && typeof state.lastFocus.focus === 'function') {
      state.lastFocus.focus();
    }
  }

  function showLoadError(msg) {
    elLoadError.textContent = msg;
    elLoadError.hidden = false;
  }

  function applyLoadedData(payload) {
    state.data = payload;
    state.viewMode = payload.mode === 'diff' ? 'diff' : 'single';
    var primary = primaryReport();
    state.tab = (primary && primary.anomalies && primary.anomalies.length > 0) ? 'anomalies' : 'steps';
    state.selectedStep = null;
    closeDrawer();
    closeLoadDialog();
    renderAll();
  }

  function loadDemo() {
    return window.fetch('/api/demo')
      .then(function (r) { return r.json(); })
      .then(function (data) { applyLoadedData(data); })
      .catch(function () { showLoadError(t('errParse')); });
  }

  function renderLocalDiffBar() {
    var diffMode = state.viewMode === 'diff';
    if (!diffMode || (!state.pickedA && !state.pickedB)) {
      elLocalDiffBar.hidden = true;
      return;
    }
    elLocalDiffBar.hidden = false;
    elLocalAName.textContent = state.pickedA ? state.pickedA.title : '...';
    elLocalBName.textContent = state.pickedB ? state.pickedB.title : '...';
    btnCompareLocal.disabled = !(state.pickedA && state.pickedB);
  }

  function renderSessionList() {
    var list = state.localSessions || [];
    renderLocalDiffBar();
    if (!list.length) {
      elSessionList.innerHTML = '<div class="session-empty">' + esc(t('emptyLocal')) + '</div>';
      return;
    }
    var diffMode = state.viewMode === 'diff';
    elSessionList.innerHTML = list.map(function (item, idx) {
      var titleText = item.title || item.display_name || item.name;
      var hoverPath = item.relative_path || item.name || '';
      var metaParts = '';
      if (item.project) {
        metaParts += '<span class="session-project">' + esc(item.project) + '</span>';
      }
      if (item.time_short) {
        metaParts += '<span class="session-time">' + esc(item.time_short) + '</span>';
      }

      var actionsHtml = '';
      if (diffMode) {
        var isA = state.pickedA && state.pickedA.path === item.path;
        var isB = state.pickedB && state.pickedB.path === item.path;
        actionsHtml =
          '<button type="button" class="pick-btn' + (isA ? ' is-picked' : '') + '" data-pick="A" data-session-idx="' + idx + '" aria-pressed="' + (isA ? 'true' : 'false') + '">A</button>' +
          '<button type="button" class="pick-btn' + (isB ? ' is-picked' : '') + '" data-pick="B" data-session-idx="' + idx + '" aria-pressed="' + (isB ? 'true' : 'false') + '">B</button>';
      } else {
        actionsHtml =
          '<button type="button" class="session-open-btn" data-open="single" data-session-idx="' + idx + '">' + esc(t('openBtn')) + '</button>';
      }

      return '<div class="session-item">' +
        '<div class="session-info" title="' + esc(hoverPath) + '">' +
          '<div class="session-head-row">' +
            '<span class="source-badge">' + esc(sourceLabel(item.source)) + '</span>' +
            '<span class="session-title">' + esc(titleText) + '</span>' +
          '</div>' +
          (metaParts ? '<div class="session-meta-row">' + metaParts + '</div>' : '') +
        '</div>' +
        '<div class="session-actions">' + actionsHtml + '</div>' +
      '</div>';
    }).join('');
  }

  function fetchLocalSessions() {
    if (state.localSessions.length) {
      renderSessionList();
    } else {
      elSessionList.innerHTML = '<div class="session-empty">' + esc(t('loading')) + '</div>';
    }
    window.fetch('/api/sessions?limit=24')
      .then(function (r) { return r.json(); })
      .then(function (res) {
        state.localSessions = (res && res.sessions) || [];
        renderSessionList();
      })
      .catch(function () {
        state.localSessions = [];
        renderSessionList();
      });
  }

  function analyzeLocalSession(session) {
    elLoadError.hidden = true;
    window.fetch('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: session.path, title: session.title })
    })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
      .then(function (res) {
        if (!res.ok) {
          showLoadError(localizeError(res.data.error));
          return;
        }
        applyLoadedData(res.data);
      })
      .catch(function () { showLoadError(t('errParse')); });
  }

  function diffLocalSessions() {
    if (!state.pickedA || !state.pickedB) return;
    elLoadError.hidden = true;
    btnCompareLocal.disabled = true;
    window.fetch('/api/diff', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        run_a: { path: state.pickedA.path, title: state.pickedA.title },
        run_b: { path: state.pickedB.path, title: state.pickedB.title }
      })
    })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
      .then(function (res) {
        btnCompareLocal.disabled = false;
        if (!res.ok) {
          showLoadError(localizeError(res.data.error));
          return;
        }
        applyLoadedData(res.data);
      })
      .catch(function () {
        btnCompareLocal.disabled = false;
        showLoadError(t('errParse'));
      });
  }

  function setPendingFiles(fileList) {
    var files = Array.prototype.slice.call(fileList || [], 0, 2);
    state.pendingFiles = files;
    elLoadError.hidden = true;
    if (!files.length) {
      elFileSlots.hidden = true;
      return;
    }
    elFileSlots.hidden = false;
    elSlotAName.textContent = files[0].name;
    if (files.length >= 2) {
      elSlotBWrap.hidden = false;
      elSlotBName.textContent = files[1].name;
    } else {
      elSlotBWrap.hidden = true;
    }
  }

  function readFileText(file) {
    return new Promise(function (resolve, reject) {
      var reader = new window.FileReader();
      reader.onload = function () { resolve({ name: file.name, content: String(reader.result || '') }); };
      reader.onerror = function () { reject(new Error('read_error')); };
      reader.readAsText(file);
    });
  }

  function parsePendingFiles() {
    if (!state.pendingFiles.length) return;
    elLoadError.hidden = true;
    btnParseFiles.disabled = true;

    Promise.all(state.pendingFiles.map(readFileText))
      .then(function (items) {
        var payload = items.length >= 2
          ? { run_a: items[0], run_b: items[1] }
          : { name: items[0].name, content: items[0].content };
        return window.fetch('/api/upload', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
      })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
      .then(function (res) {
        btnParseFiles.disabled = false;
        if (!res.ok) {
          showLoadError(localizeError(res.data.error));
          return;
        }
        state.pendingFiles = [];
        elFileInput.value = '';
        elFileSlots.hidden = true;
        applyLoadedData(res.data);
      })
      .catch(function () {
        btnParseFiles.disabled = false;
        showLoadError(t('errParse'));
      });
  }

  // Event bindings
  btnModeDiff.addEventListener('click', function () {
    if (!hasPair()) return;
    state.viewMode = 'diff';
    renderAll();
  });

  btnModeSingle.addEventListener('click', function () {
    state.viewMode = 'single';
    renderAll();
  });

  btnLang.addEventListener('click', function () {
    state.lang = state.lang === 'zh' ? 'en' : 'zh';
    try {
      window.localStorage.setItem(STORAGE_LANG_KEY, state.lang);
    } catch (_) {
      // Ignore storage errors
    }
    renderAll();
  });

  btnOpenLoad.addEventListener('click', openLoadDialog);
  btnCloseLoad.addEventListener('click', closeLoadDialog);
  elLoadScrim.addEventListener('click', closeLoadDialog);
  btnLoadDemo.addEventListener('click', loadDemo);
  btnRefreshSessions.addEventListener('click', fetchLocalSessions);

  elDropZone.addEventListener('click', function () { elFileInput.click(); });
  elDropZone.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      elFileInput.click();
    }
  });
  elFileInput.addEventListener('change', function () { setPendingFiles(elFileInput.files); });
  elDropZone.addEventListener('dragover', function (e) {
    e.preventDefault();
    elDropZone.classList.add('is-dragover');
  });
  elDropZone.addEventListener('dragleave', function () {
    elDropZone.classList.remove('is-dragover');
  });
  elDropZone.addEventListener('drop', function (e) {
    e.preventDefault();
    elDropZone.classList.remove('is-dragover');
    if (e.dataTransfer && e.dataTransfer.files) {
      setPendingFiles(e.dataTransfer.files);
    }
  });
  btnParseFiles.addEventListener('click', parsePendingFiles);

  btnCompareLocal.addEventListener('click', diffLocalSessions);

  elSessionList.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-session-idx]');
    if (!btn) return;
    var idx = parseInt(btn.getAttribute('data-session-idx'), 10);
    var session = state.localSessions[idx];
    if (!session) return;

    var pick = btn.getAttribute('data-pick');
    if (pick === 'A') {
      state.pickedA = (state.pickedA && state.pickedA.path === session.path) ? null : session;
      renderSessionList();
      return;
    }
    if (pick === 'B') {
      state.pickedB = (state.pickedB && state.pickedB.path === session.path) ? null : session;
      renderSessionList();
      return;
    }
    analyzeLocalSession(session);
  });

  [btnTabAnom, btnTabSteps].forEach(function (tab) {
    tab.addEventListener('click', function () {
      state.tab = tab.getAttribute('data-tab');
      renderTable();
    });
  });

  function onStepActivate(e) {
    var el = e.target.closest('[data-step]');
    if (!el) return;
    var stepNum = parseInt(el.getAttribute('data-step'), 10);
    if (!isNaN(stepNum)) openDrawer(stepNum);
  }

  elTokenBars.addEventListener('click', onStepActivate);
  elCacheBars.addEventListener('click', onStepActivate);
  elTableBody.addEventListener('click', onStepActivate);
  elTableBody.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' || e.key === ' ') {
      var tr = e.target.closest('[data-step]');
      if (tr) {
        e.preventDefault();
        openDrawer(parseInt(tr.getAttribute('data-step'), 10));
      }
    }
  });

  btnPrev.addEventListener('click', function () {
    if (state.selectedStep > 1) {
      state.selectedStep -= 1;
      renderTracks();
      renderTable();
      renderDrawer();
    }
  });

  btnNext.addEventListener('click', function () {
    var primary = primaryReport();
    var max = primary && primary.steps ? primary.steps.length : 1;
    if (state.selectedStep < max) {
      state.selectedStep += 1;
      renderTracks();
      renderTable();
      renderDrawer();
    }
  });

  btnCloseDrawer.addEventListener('click', closeDrawer);
  elDrawerScrim.addEventListener('click', closeDrawer);

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      if (state.loadOpen) {
        closeLoadDialog();
      } else if (state.drawerOpen) {
        closeDrawer();
      }
    }
  });

  // Desktop app lifecycle heartbeat & graceful shutdown beacon
  window.setInterval(function () {
    window.fetch('/api/heartbeat', { method: 'POST' }).catch(function () {});
  }, 3000);

  window.addEventListener('pagehide', function () {
    if (navigator.sendBeacon) {
      navigator.sendBeacon('/api/shutdown');
    }
  });

  // Initial boot
  applyStaticCopy();
  loadDemo();
})();
