(() => {
  const page = registerScreen("badcases", "Badcase 复核", refreshCases);
  let data,
    selected,
    requestId = 0;
  const drafts = new Map();
  page.innerHTML = `
    <div class="row top">
      <div><small class="overline">工单 05　/　问题分析</small>
      <h1>Badcase 复核</h1></div>
      <div class="row controls">
        <small id="bcSummary" aria-live="polite"></small>
        <button id="bcRefresh" class="white">刷新记录</button>
        <button id="bcCreate" class="primary">＋ 收集 Badcase</button>
      </div>
    </div>
    <div id="bcCategories" class="case-stats" role="group" aria-label="按问题类型筛选"></div>
    <div class="case-layout">
      <aside class="card">
        <div class="row"><h3>问题记录</h3><small id="bcTotal"></small></div>
        <input type="search" id="bcSearch" placeholder="搜索编号、问题或样本" aria-label="搜索问题记录">
        <div class="tabs" id="bcStates" role="group" aria-label="按处理状态筛选">
          <button data-status="" class="chosen" aria-pressed="true">全部</button>
          <button data-status="待复核" aria-pressed="false">待复核</button>
          <button data-status="已复核" aria-pressed="false">已复核</button>
        </div>
        <div id="bcList"></div>
      </aside>
      <div id="bcEvidence"></div>
      <div id="bcReview"></div>
    </div>
    <dialog id="bcDialog">
      <form id="bcForm">
        <div class="row"><h2>收集 Badcase</h2><button type="button" class="close">关闭 ×</button></div>
        <p>从已完成的检测任务关联原始样本、预测结果和模型版本。</p>
        <label>来源任务<select name="task_id" required></select></label>
        <label>问题类型<select name="category" required></select></label>
        <label>问题简述<input name="issue" required maxlength="120" placeholder="例如，缺陷漏检"></label>
        <label>问题原因<textarea name="cause" rows="3" required maxlength="600" placeholder="写明可核对的依据，未确定的原因请注明待查"></textarea></label>
        <label>改进建议（选填）<textarea name="suggestion" rows="2" maxlength="600"></textarea></label>
        <button class="primary full">保存 Badcase</button>
      </form>
    </dialog>`;
  const dialog = $("bcDialog");
  // The collection dialog is also available from the inspection screen.
  document.body.append(dialog);
  dialog.querySelector(".close").onclick = () => dialog.close();
  async function collect(id) {
    const [catalog, jobs] = await Promise.all([api("badcases"), api("tasks")]);
    const choices = jobs.filter((j) => j.state === "已完成");
    if (!choices.length) {
      await tab("desk");
      warn("请先完成一次检测，再收集 Badcase。");
      return;
    }
    const form = $("bcForm");
    form.reset();
    form.elements.task_id.innerHTML = choices
      .map(
        (j) =>
          `<option value="${esc(j.id)}">${esc(j.name)} · ${esc(j.id)} · ${esc(j.level)}</option>`,
      )
      .join("");
    if (id) form.elements.task_id.value = id;
    form.elements.category.innerHTML =
      '<option value="">请选择问题类型</option>' +
      catalog.categories.map((k) => `<option>${esc(k)}</option>`).join("");
    dialog.showModal();
  }
  document.addEventListener("inspection:complete", ({ detail: t }) => {
    const button = document.createElement("button");
    button.className = "soft full";
    button.id = "collectBadcase";
    button.textContent = "收集 Badcase";
    button.onclick = () => collect(t.id);
    $("fill").after(button);
  });
  bind("bcForm", async (f) => {
    const item = await api("badcases", Object.fromEntries(f));
    dialog.close();
    warn(`已保存 ${item.id}，请核对原始样本。`);
    await tab("badcases", item.id);
  });
  $("bcCreate").onclick = () => collect();
  $("bcRefresh").onclick = () => refreshCases();
  let category = "",
    status = "";
  function applyChoice(selector, key, value) {
    all(selector).forEach((b) => {
      b.classList.toggle("chosen", b.dataset[key] === value);
      b.setAttribute("aria-pressed", String(b.dataset[key] === value));
    });
  }
  function renderCategories() {
    $("bcSummary").textContent =
      `共 ${data.total} 条 · 待复核 ${data.total - data.reviewed} · 已复核 ${data.reviewed}`;
    $("bcCategories").innerHTML = ["", ...data.categories]
      .map(
        (k) =>
          `<button data-category="${esc(k)}">${esc(k || "全部类型")}<b>${esc(k ? (data.counts[k] ?? 0) : data.total)}</b></button>`,
      )
      .join("");
    applyChoice("#bcCategories button", "category", category);
    applyChoice("#bcStates button", "status", status);
  }
  $("bcCategories").onclick = (event) => {
    const b = event.target.closest("[data-category]");
    if (!b) return;
    category = b.dataset.category;
    applyChoice("#bcCategories button", "category", category);
    renderList();
  };
  $("bcStates").onclick = (event) => {
    const b = event.target.closest("[data-status]");
    if (!b) return;
    status = b.dataset.status;
    applyChoice("#bcStates button", "status", status);
    renderList();
  };
  $("bcSearch").oninput = () => renderList();
  $("bcList").onclick = (event) => {
    const b = event.target.closest("[data-case]");
    if (!b) return;
    renderList(b.dataset.case);
    if (matchMedia("(max-width:720px)").matches)
      $("bcEvidence").scrollIntoView({ block: "start" });
  };
  async function refreshCases(id) {
    const epoch = ++requestId;
    $("bcRefresh").disabled = true;
    try {
      const result = await api("badcases");
      if (epoch !== requestId) return;
      data = result;
      if (id) {
        category = "";
        status = "";
        $("bcSearch").value = "";
      }
      renderCategories();
      renderList(id);
    } catch (error) {
      if (!data)
        $("bcList").innerHTML = '<p class="empty">加载失败，请刷新记录。</p>';
      warn(error);
    } finally {
      if (epoch === requestId) $("bcRefresh").disabled = false;
    }
  }
  function renderList(id = selected?.id) {
    if (!data) return;
    const q = $("bcSearch").value.toLowerCase().trim();
    const list = data.items.filter(
      (c) =>
        (!category || c.category === category) &&
        (!status || c.status === status) &&
        [
          c.id,
          c.task_id,
          c.issue,
          c.category,
          c.source,
          c.version,
          c.prediction,
          c.original,
          c.reference,
          c.review?.reviewer,
        ]
          .join(" ")
          .toLowerCase()
          .includes(q),
    );
    selected = list.find((c) => c.id === id) || list[0];
    $("bcTotal").textContent = list.length + " 条";
    $("bcList").innerHTML =
      list
        .map(
          (
            c,
          ) => `<button class="item ${selected === c ? "picked" : ""}" data-case="${esc(c.id)}" aria-pressed="${selected === c}">
      <span class="row"><b>${esc(c.id)}</b>${tag(c.status)}</span>
      <span class="case-issue">${esc(c.issue)}</span><small>${esc(c.category)} · ${esc(c.prediction)}</small></button>`,
        )
        .join("") || '<p class="empty">没有匹配的问题记录。</p>';
    if (!selected) {
      $("bcEvidence").innerHTML =
        '<div class="card empty">调整筛选条件，或从已完成的检测任务收集问题。</div>';
      $("bcReview").replaceChildren();
      return;
    }
    renderEvidence(selected);
    renderEditor(selected);
  }
  function media(url, type) {
    if (!url) return "";
    let link;
    try {
      link = new URL(url, location.origin);
    } catch {
      return "";
    }
    if (link.origin !== location.origin || !link.pathname.startsWith("/api/"))
      return "";
    const src = esc(link.href);
    if (type === "audio")
      return `<audio controls preload="metadata" src="${src}" aria-label="原始音频"></audio>`;
    return `<button id="bcZoom" aria-label="放大样本图像"><img src="${src}" alt="原始样本"></button>`;
  }
  function renderEvidence(c) {
    const raw = media(c.image, "image") + media(c.audio, "audio");
    const score = (n) => (Number.isFinite(n) ? n.toFixed(4) : "—");
    $("bcEvidence").innerHTML = `<div class="card">
      <div class="row"><h3>${esc(c.id)}　${esc(c.category)}</h3>
        ${c.task_id ? `<button class="link" id="bcTask">${esc(c.task_id)} ↗</button>` : tag(c.status)}</div>
      <h2 class="case-title">${esc(c.issue)}</h2>
      <small>${esc(c.source)} · ${esc(when(c.created))}</small>
      <div class="case-media">${raw || "此记录暂无可预览的原始样本。"}</div>
      <div class="case-values ${c.prediction.length > 22 ? "wide" : ""}">
        <div><small>模型预测</small><b>${esc(c.prediction)}</b></div>
        <div><small>参考标签</small><b>${esc(c.reference || "未提供")}</b></div>
        <div><small>人工确认</small><b>${esc(c.review?.anomaly || "待复核")}</b></div>
      </div>
      <p>${esc(c.version)}</p>
      <small>置信度 ${c.confidence == null ? "未提供" : pct(c.confidence)}　·　分值 ${score(c.score)}　·　阈值 ${score(c.threshold)}</small>
      ${c.reasons?.length ? `<p class="notice">原策略提示复核　·　${esc(c.reasons.join("、"))}</p>` : ""}
      ${c.original ? `<details><summary>样本来源与校验</summary><code>${esc(c.original)}</code><p><small>SHA-256</small><br><code>${esc(c.sha256)}</code></p></details>` : ""}
    </div>
    <div class="card"><h3>问题分析</h3><p>${esc(c.cause)}</p>
      <b>改进建议</b><p>${esc(c.suggestion || "待补充")}</p>
    </div>`;
    if ($("bcTask")) $("bcTask").onclick = () => openTask(c.task_id);
    if ($("bcZoom"))
      $("bcZoom").onclick = () => showImage($("bcZoom").querySelector("img"));
    all(".case-media img, .case-media audio").forEach((element) => {
      element.onerror = () => {
        const message = document.createElement("p");
        message.className = "notice";
        message.textContent = "加载样本失败，请检查媒体文件或刷新记录。";
        element.replaceWith(message);
      };
    });
  }
  function reviewEntry(r) {
    return `<div class="review-history"><small>第 ${esc(r.revision)} 次 · ${esc(when(r.stamp))}</small>
      <p><b>${esc(r.reviewer)}</b>　${esc(r.defect)}　${tag(r.anomaly)}</p><p>${esc(r.conclusion)}</p></div>`;
  }
  function renderEditor(c) {
    const older = c.reviews.slice(1);
    $("bcReview").innerHTML = `<div class="card">
      <div class="row"><h3>人工复核</h3>${tag(c.status)}</div>
      ${c.review ? reviewEntry(c.review) : "<p>请核对原始样本。参考标签仅作对照，复核结果由你填写。</p>"}
      ${older.length ? `<details><summary>查看此前 ${older.length} 次复核</summary>${older.map(reviewEntry).join("")}</details>` : ""}
      <form id="bcReviewForm">
        <label>复核人<input name="reviewer" required maxlength="60" autocomplete="off" placeholder="填写姓名"></label>
        <label>缺陷类别<input name="defect" required maxlength="120" placeholder="填写实际类别，正常请填无缺陷"></label>
        <label>异常状态<select name="anomaly" required>
          <option value="">请选择</option><option>正常</option><option>异常</option><option>待定</option>
        </select></label>
        <label>检测结论<textarea rows="4" name="conclusion" required maxlength="600" placeholder="记录判断依据与处置意见"></textarea></label>
        <button class="primary full">保存复核</button>
        <small>复核记录逐次追加，仅用于分析与教学。</small>
      </form></div>`;
    const form = $("bcReviewForm");
    const key = `${c.id}/${c.revision}`;
    const draft = drafts.get(key);
    const prior = draft || c.review;
    for (const field of ["reviewer", "defect", "anomaly", "conclusion"]) {
      if (field === "reviewer" && !draft) continue;
      form.elements[field].value = prior?.[field] || "";
    }
    form.oninput = () =>
      drafts.set(key, Object.fromEntries(new FormData(form)));
    form.onsubmit = async (event) => {
      event.preventDefault();
      const button = form.querySelector("button");
      button.disabled = true;
      try {
        const result = await api(
          "badcases/" + encodeURIComponent(c.id) + "/review",
          {
            ...Object.fromEntries(new FormData(form)),
            revision: c.revision,
          },
        );
        drafts.delete(key);
        warn(`已保存 ${result.id} 第 ${result.revision} 次复核。`);
        if (selected?.id === c.id) {
          if (status === "待复核") status = "";
          await refreshCases();
        } else await refreshCases();
      } finally {
        button.disabled = false;
      }
    };
  }
})();
