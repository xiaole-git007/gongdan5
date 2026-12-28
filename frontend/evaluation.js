(() => {
  const page = registerScreen("evaluation", "模型评测", refresh);
  page.innerHTML = `<div class="row top">
    <div><small class="overline">工单 05　/　优化验证</small><h1>模型评测</h1></div>
    <div class="row controls">
      <button id="evalRefresh" class="white">刷新结果</button>
      <button id="evalRun" class="primary" disabled>运行固定集评测</button>
    </div>
  </div>
  <p id="evalStatus" role="status" hidden></p>
  <div id="evalContent"><div class="card empty">正在加载评测记录…</div></div>`;
  let timer,
    running = false,
    sequence = 0;
  const ratio = (n) => (Number.isFinite(n) ? (n * 100).toFixed(2) + "%" : "—");
  const number = (n) => (Number.isFinite(n) ? n.toLocaleString("zh-CN") : "—");
  const decimal = (n) => (Number.isFinite(n) ? n.toFixed(4) : "—");
  const metrics = [
    ["recall", "召回率", ratio, 1],
    ["precision", "精确率", ratio, 1],
    ["accuracy", "准确率", ratio, 1],
    ["f1", "F1", decimal, 1],
    ["auc", "ROC-AUC", decimal, 1],
    ["fn", "漏报 FN", number, -1],
    ["fp", "误报 FP", number, -1],
    ["tp", "命中 TP", number, 1],
    ["tn", "正常判对 TN", number, 1],
    ["review", "送审数量", number, 0],
    ["unreviewed_fn", "未送审漏报", number, -1],
  ];
  function delta(a, b, fmt, sense) {
    if (!Number.isFinite(a) || !Number.isFinite(b)) return "—";
    const d = b - a;
    if (d === 0) return '<span class="unchanged">持平</span>';
    const label = fmt === ratio ? (d * 100).toFixed(2) + " 个百分点" : fmt(d);
    return `<b class="${!sense ? "" : d * sense > 0 ? "positive" : "negative"}">${d > 0 ? "+" : ""}${label}</b>`;
  }
  function pairedBar(a, b) {
    const width = (n) =>
      Number.isFinite(n) ? Math.max(0, Math.min(100, n * 100)) : 0;
    return `<div class="pair-bars" aria-hidden="true">
      <i><span style="width:${width(a)}%"></span></i><i><span style="width:${width(b)}%"></span></i>
    </div>`;
  }
  function compare(module) {
    const { before: a, after: b } = module;
    if (!a || !b)
      return `<div class="card"><h3>${esc(module.name)}</h3><p>缺少一个版本的评测数据。</p></div>`;
    const same = Number.isInteger(a.n) && a.n === b.n;
    const rows = metrics
      .filter(([key]) => a[key] != null || b[key] != null)
      .map(([key, name, fmt, sense]) => {
        const scale = Math.max(1, a.n, b.n);
        return [
          name,
          fmt(a[key]),
          fmt(b[key]),
          same ? delta(a[key], b[key], fmt, sense) : "—",
          pairedBar(
            a[key] / (fmt === number ? scale : 1),
            b[key] / (fmt === number ? scale : 1),
          ),
        ];
      });
    return `<div class="card eval-module">
      <div class="row"><h3>${esc(module.name)}</h3><small>${same ? number(a.n) + " 条样本" : "请检查样本数"}</small></div>
      <div class="model-versions">
        <div><small>优化前</small>${esc(a.version)}</div>
        <div><small>优化后</small>${esc(b.version)}</div>
      </div>
      ${!same ? '<p class="notice">前后样本数不一致或缺失，暂停对比。</p>' : ""}
      <div class="table-wrap">${gridTable(["指标", "优化前", "优化后", "变化", "对比"], rows, "暂无可用指标。")}</div>
    </div>`;
  }
  function headline(modules) {
    const audio = modules.find((m) => m.key === "audio");
    if (!audio?.before || !audio.after || audio.before.n !== audio.after.n)
      return "";
    const { before: a, after: b } = audio;
    const changes = [
      ["fn", "漏报", number, -1],
      ["fp", "误报", number, -1],
      ["recall", "召回率", ratio, 1],
      ["f1", "F1", decimal, 1],
    ];
    return `<div class="eval-changes">${changes
      .filter(([key]) => Number.isFinite(a[key]) && Number.isFinite(b[key]))
      .map(
        ([key, title, fmt, sense]) =>
          `<div><small>水泵音频 · ${title}</small>
      <div><span>${fmt(a[key])}</span> → <b>${fmt(b[key])}</b></div>
      ${delta(a[key], b[key], fmt, sense)}</div>`,
      )
      .join("")}</div>`;
  }
  function other(results) {
    if (!results?.length) return "";
    return `<div class="card eval-extra">
      <div class="row"><h3>其他模块验证</h3><small>独立测试结果，按各自口径统计</small></div>
      <div class="table-wrap">${gridTable(
        ["模块", "评价指标", "实测值", "样本量", "范围与限制"],
        results.map((x) => [
          `<b>${esc(x.name)}</b>`,
          esc(x.metric),
          esc(x.value),
          esc(x.n),
          esc(x.note),
        ]),
        "暂无结果",
      )}</div>
    </div>`;
  }
  async function showChanged(changed, epoch) {
    const cases = await api("badcases").catch(() => ({ items: [] }));
    if (epoch !== sequence || !$("changedSamples")) return;
    const ids = new Map(
      cases.items.filter((c) => c.sample_id).map((c) => [c.sample_id, c.id]),
    );
    const label = (n) => (n === 1 ? "异常" : n === 0 ? "正常" : esc(n));
    const rows = changed.map((c) => {
      const target = ids.get(c.id);
      return [
        `<code>${esc(c.id)}</code>`,
        label(c.label),
        label(c.before) + "　" + decimal(c.before_score),
        label(c.after) + "　" + decimal(c.after_score),
        decimal(c.threshold),
        c.label === c.after
          ? '<b class="positive">已纠正</b>'
          : '<b class="negative">新增误判</b>',
        target
          ? `<button class="link" data-bcid="${esc(target)}">${esc(target)} ↗</button>`
          : "—",
      ];
    });
    $("changedSamples").innerHTML = gridTable(
      [
        "样本编号",
        "参考标签",
        "优化前 / 分值",
        "优化后 / 分值",
        "阈值",
        "变化",
        "关联复核",
      ],
      rows,
      "没有发生变化的样本。",
    );
  }
  $("evalContent").onclick = (event) => {
    const b = event.target.closest("[data-bcid]");
    if (b) tab("badcases", b.dataset.bcid);
  };
  function versions(report) {
    const rows = [];
    for (const [title, group] of [
      ["模型", report.models],
      ["代码", report.code],
    ]) {
      for (const [key, value] of Object.entries(group || {})) {
        rows.push([
          title,
          `<code>${esc(key)}</code>`,
          `<code>${esc(value)}</code>`,
        ]);
      }
    }
    return rows.length
      ? `<div class="table-wrap">${gridTable(["类型", "文件", "SHA-256"], rows, "暂无版本信息")}</div>`
      : "";
  }
  function render(report, epoch) {
    const modules = report.modules || [];
    const changed = Array.isArray(report.changed) && report.changed.length > 0;
    const banner = modules.length
      ? `
      <div class="card eval-summary">
        <div class="row">
          <h3>${esc(report.dataset)}　·　${number(report.n)} 条固定样本</h3>
          <small>${Number.isFinite(report.seconds) ? "耗时 " + number(report.seconds) + " 秒 · " : ""}结果生成于 ${report.generated ? esc(when(report.generated)) : "—"}</small>
        </div>
        <p>${esc(report.method || "使用同一批固定样本比较优化前后的结果。")}</p>
        ${headline(modules)}
        <details><summary>测试集与版本追溯</summary>
          <p>图像与音频分别评测。参考标签来自公开数据集，不代表现场质检结果。</p>
          <small>测试集 SHA-256</small>　<code>${esc(report.sha256)}</code>
          ${versions(report)}
          <p><a href="/api/evaluation" target="_blank" rel="noopener">查看评测记录 JSON ↗</a></p>
        </details>
      </div>
      <div class="eval-columns">${modules.map(compare).join("")}</div>
      <p class="eval-legend">每组条形按优化前、优化后排列。计数条形按本模块样本总量缩放，率值变化使用百分点。</p>
      ${changed ? '<div class="card"><h3>预测变化样本</h3><div class="table-wrap" id="changedSamples"></div></div>' : ""}`
      : '<div class="card empty">尚无固定集评测结果。请在本机运行评测后刷新。</div>';
    $("evalContent").innerHTML = banner + other(report.supplemental);
    if (changed) showChanged(report.changed, epoch);
  }
  function message(text, state = "idle") {
    const status = $("evalStatus");
    status.textContent = text;
    status.hidden = !text;
    status.className =
      state === "running"
        ? "eval-running"
        : state === "failed"
          ? "notice"
          : "eval-note";
  }
  async function check(start = false, poll = false) {
    const epoch = ++sequence;
    clearTimeout(timer);
    $("evalRefresh").disabled = true;
    $("evalRun").disabled = true;
    let state;
    try {
      try {
        if (start) {
          message("正在提交评测任务…", "running");
          const response = await fetch("/api/evaluation/run", {
            method: "POST",
            signal: AbortSignal.timeout(12000),
          });
          if (response.status === 401) {
            location.reload();
            return;
          }
          if (response.status === 409) state = await api("evaluation/run");
          else {
            const result = await response.json();
            if (!response.ok)
              throw Error(
                typeof result.detail === "string"
                  ? result.detail
                  : "无法启动评测，请稍后重试。",
              );
            state = result;
          }
        } else
          state = await api("evaluation/run", null, AbortSignal.timeout(12000));
      } catch (error) {
        state = {
          state: "unavailable",
          message: "无法获取评测任务状态，请刷新重试。" + error.message,
        };
      }
      if (epoch !== sequence) return;
      running = state.state === "running";
      const explanation = running ? "完成后自动刷新，下方保留上次结果。" : "";
      message(
        [state.message, explanation].filter(Boolean).join("　"),
        state.state,
      );
      $("evalRun").textContent = running ? "评测运行中…" : "运行固定集评测";
      if (!running || (!start && !poll)) {
        const report = await api(
          "evaluation",
          null,
          AbortSignal.timeout(12000),
        );
        if (epoch === sequence) render(report, epoch);
      }
    } catch (error) {
      message("读取结果失败，请刷新重试。" + error.message, "failed");
    } finally {
      if (epoch === sequence) {
        $("evalRun").disabled = running || state?.state === "unavailable";
        $("evalRefresh").disabled = false;
        if (running && !page.hidden)
          timer = setTimeout(() => check(false, true), 4000);
      }
    }
  }
  function refresh() {
    return check();
  }
  $("evalRun").onclick = () => check(true);
  $("evalRefresh").onclick = refresh;
})();
