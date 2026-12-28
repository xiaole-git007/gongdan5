(() => {
  const serviceNames = {
    frontend: "前端工作台",
    backend: "业务后端",
    "visual-service": "视觉检测",
    "audio-service": "水泵音频",
    "fusion-service": "多模态融合",
    "diagnosis-agent": "智能诊断",
  };
  const names = (key) => esc(serviceNames[key] || key);
  const ms = (n) =>
    Number.isFinite(n)
      ? n.toLocaleString("zh-CN", {
          minimumFractionDigits: 1,
          maximumFractionDigits: 1,
        })
      : "—";
  const count = (n) => (Number.isFinite(n) ? n.toLocaleString("zh-CN") : "—");
  const icons = {
    service: "M3 3h18v7H3zM3 14h18v7H3zM6 6.5h2M6 17.5h2",
    api: "M3 12h5l3-8 4 16 2-8h4",
    task: "M9 5H5v16h14V5h-4M9 3h6v4H9zM8 14l3 3 5-6",
    failure: "M10 4L2 18q-1 2 2 2h16q3 0 2-2L14 4q-2-3-4 0zM12 9v4m0 2v2",
  };
  let snapshot,
    logView = "requests",
    pending = false,
    tick;
  function metric(icon, title, value, emphasis = false) {
    return `<div class="card stat ${emphasis ? "attention" : ""}">
        <span><small>${title}</small><b>${value}</b></span>
        <svg viewBox="0 0 24 24" width="40" height="40" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true"><path d="${icons[icon]}"/></svg>
    </div>`;
  }
  function displayServices(s, report) {
    const g = s.gpu,
      available = s.services.filter((x) => x.ready).length,
      total = s.services.length;
    const issue = !total || available !== total;
    $("live").classList.toggle("offline", issue);
    $("live").textContent = `服务在线　${available} / ${total}`;
    $("kpis").innerHTML = [
      metric(
        "service",
        "核心服务在线",
        `${available} <em>/ ${total}</em>`,
        issue,
      ),
      metric("api", "接口调用 · 24 h", count(report.calls)),
      metric("task", "质检任务 · 24 h", count(report.tasks)),
      metric(
        "failure",
        "异常记录 · 24 h",
        count(report.errors),
        report.errors > 0,
      ),
    ].join("");
    $("systemMode").textContent = s.mode;
    $("serviceList").innerHTML =
      s.services
        .map(
          (x) =>
            `<div class="service-item ${x.ready ? "" : "unavailable"}" title="${esc(x.detail || x.service)}">
        <div class="row"><b>${names(x.service)}</b><span>${x.ready ? "正常" : "异常"}</span></div>
        <small>${esc(x.service)}${x.device ? " · " + esc(x.device) : ""}</small>
        ${!x.ready && x.detail ? "<p>" + esc(x.detail) + "</p>" : ""}
      </div>`,
        )
        .join("") || '<p class="empty">尚未接入核心服务</p>';
    const mem =
      g && g.total > 0
        ? `<progress max="${esc(g.total)}" value="${esc(g.used)}" aria-label="显存使用量"></progress><small>${count(g.used)} / ${count(g.total)} MiB</small>`
        : "";
    $("resource").innerHTML =
      `<small>${esc(s.storage)}</small><small>${g ? esc(g.name) + " · " + count(g.util) + "%" : "GPU 遥测未接入"}</small>${mem}`;
    $("gpu").innerHTML =
      `<small>${esc(s.mode)} · ${esc(s.storage)}</small><p>${g ? esc(g.name) : "GPU 遥测未接入"}</p>${mem}`;
  }
  function displayLatency(models) {
    const max = Math.max(0, ...models.map((x) => x.avg_ms ?? 0));
    $("latency").innerHTML = gridTable(
      ["模型 / 版本", "调用", "平均耗时", "最大耗时", "失败"],
      models.map((x) => {
        const ratio = max > 0 && x.avg_ms > 0 ? (100 * x.avg_ms) / max : 0;
        return [
          `<b>${esc(x.name || serviceNames[x.service] || x.service)}</b><small>${esc(x.version || "版本未知")}</small>`,
          count(x.count),
          `<div class="time-bar"><span style="width:${ratio}%"></span><b>${ms(x.avg_ms)}</b></div>`,
          ms(x.max_ms),
          x.failures ? `<b class="negative">${count(x.failures)}</b>` : "0",
        ];
      }),
      "还没有模型推理记录。提交检测任务后可查看耗时。",
    );
  }
  function logRows() {
    if (!snapshot) return;
    const filter = $("logQuery").value.toLowerCase().trim();
    const items = snapshot[logView] || [];
    const selected = items.filter((r) =>
      [...Object.values(r), serviceNames[r.service]]
        .join(" ")
        .toLowerCase()
        .includes(filter),
    );
    const columns = {
      requests: [
        "本地时间",
        "任务编号",
        "接口",
        "状态码",
        "耗时 / ms",
        "异常信息",
      ],
      inferences: [
        "本地时间",
        "任务编号",
        "模型 / 服务",
        "模型版本",
        "状态码",
        "推理 / ms",
        "输出或异常",
      ],
      exceptions: ["本地时间", "任务编号", "异常来源", "异常信息"],
    };
    const line = (r) => {
      const stamp = `<time>${esc(when(r.stamp).slice(5))}</time>`;
      const task =
        r.task && /^IQ-[A-Z0-9]+$/.test(r.task)
          ? `<button class="link" data-inspection="${esc(r.task)}">${esc(r.task)}</button>`
          : esc(r.task || "—");
      const code = `<b class="tag ${r.code >= 200 && r.code < 400 ? "good" : "bad"}">${esc(r.code)}</b>`;
      if (logView === "requests")
        return [
          stamp,
          task,
          `<code>${esc(r.method)}　${esc(r.path)}</code>`,
          code,
          ms(r.ms),
          esc(r.error || "—"),
        ];
      if (logView === "inferences")
        return [
          stamp,
          task,
          `<b>${esc(r.name)}</b><small>${names(r.service)}</small>`,
          esc(r.version),
          code,
          ms(r.ms),
          esc(r.error || r.output),
        ];
      return [stamp, task, esc(r.source), esc(r.detail)];
    };
    $("logTotal").textContent = filter
      ? `匹配 ${selected.length} / ${items.length} 条`
      : `最近 ${items.length} 条`;
    $("records").innerHTML = gridTable(
      columns[logView],
      selected.map(line),
      filter ? "没有匹配的记录，试试其他关键词。" : "当前时段暂无记录。",
    );
    $("logRange").textContent =
      `近 24 小时，起始时间 ${when(snapshot.since)}，每类最多显示最近 50 条。`;
  }
  $("logQuery").oninput = logRows;
  $("records").onclick = (event) => {
    const b = event.target.closest("[data-inspection]");
    if (b) openTask(b.dataset.inspection);
  };
  all("#logTabs button").forEach(
    (button) =>
      (button.onclick = () => {
        logView = button.dataset.log;
        all("#logTabs button").forEach((b) => {
          b.classList.toggle("chosen", b === button);
          b.setAttribute("aria-pressed", String(b === button));
        });
        $("records").scrollTop = 0;
        logRows();
      }),
  );
  async function update() {
    if (pending) return;
    pending = true;
    $("poll").disabled = true;
    try {
      const cancel = AbortSignal.timeout(14000);
      const [s, report] = await Promise.all([
        api("status", null, cancel),
        api("monitor", null, cancel),
      ]);
      snapshot = report;
      displayServices(s, report);
      displayLatency(report.models);
      logRows();
      $("updated").textContent =
        `${new Date().toLocaleTimeString("zh-CN", { hour12: false })} 更新 · 每 15 秒刷新`;
      $("monitorError").hidden = true;
    } catch (error) {
      $("live").textContent = "监控连接中断";
      $("live").classList.add("offline");
      $("monitorError").hidden = false;
      $("monitorError").textContent =
        `监控更新失败，${snapshot ? "当前显示上次成功的数据" : "请检查后端服务"}。${error.message}`;
      if (!snapshot) $("updated").textContent = "等待重试";
    } finally {
      pending = false;
      $("poll").disabled = false;
    }
  }
  $("poll").onclick = update;
  screens.set("monitor", () => {
    if (!tick)
      tick = setInterval(() => {
        if (!document.hidden) update();
      }, 15000);
    return update();
  });
})();
