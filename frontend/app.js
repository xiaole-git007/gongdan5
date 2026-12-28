const $ = (s) => document.getElementById(s),
  all = (s) => [...document.querySelectorAll(s)],
  esc = (v) =>
    String(v ?? "—")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;"),
  pct = (x) => (x == null ? "待核" : (x * 100).toFixed(1) + "%"),
  when = (x) => new Date(x).toLocaleString("zh-CN", { hour12: false }),
  tag = (x) =>
    '<b class="tag ' +
    (x === "NG" || x === "失败" || x === "异常"
      ? "bad"
      : x === "正常" || x === "已完成" || x === "已复核" || x === "OK"
        ? "good"
        : "") +
    '">' +
    esc(x) +
    "</b>";
let rows = [],
  products = [],
  active,
  filter = 0,
  current,
  refresh,
  request = 0;
function warn(e) {
  let host = document.querySelector("dialog[open]") || document.body;
  let b = document.createElement("div");
  b.className = "msg";
  b.setAttribute("role", "status");
  b.textContent = e.message || e;
  host.append(b);
  setTimeout(() => b.remove(), 4500);
}
window.onunhandledrejection = (e) => warn(e.reason);
async function api(path, body, signal) {
  let opt = body ? { method: "POST", body } : {};
  if (body && !(body instanceof FormData)) {
    opt.body = JSON.stringify(body);
    opt.headers = { "content-type": "application/json" };
  }
  let r = await fetch("/api/" + path, { ...opt, signal });
  if (r.status === 401 && !$("login").open) {
    location.reload();
    throw Error("登录已失效");
  }
  if (!r.ok) {
    let x = await r.json().catch(() => ({}));
    throw Error(
      typeof x.detail === "string"
        ? x.detail
        : `请求失败（HTTP ${r.status}），请检查输入或服务状态`,
    );
  }
  return r.json();
}
function bind(id, fn) {
  $(id).onsubmit = async (e) => {
    e.preventDefault();
    let b = $(id).querySelector(".primary");
    b.disabled = true;
    try {
      await fn(new FormData($(id)));
      $(id).closest("dialog").close();
    } finally {
      b.disabled = false;
    }
  };
}
const screens = new Map();
function registerScreen(id, title, onOpen) {
  const button = document.createElement("button");
  button.dataset.screen = id;
  button.textContent = title;
  document.querySelector('[data-screen="desk"]').before(button);
  const section = document.createElement("section");
  section.hidden = true;
  section.id = id;
  document.querySelector("main").appendChild(section);
  screens.set(id, onOpen);
  return section;
}
function tab(name, target) {
  all("nav [data-screen]").forEach((b) => {
    const selected = b.dataset.screen === name;
    b.classList.toggle("active", selected);
    if (selected) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
    $(b.dataset.screen).hidden = !selected;
  });
  all("main section[hidden] audio").forEach((audio) => audio.pause());
  window.scrollTo(0, 0);
  return screens.get(name)?.(target);
}
document.querySelector("nav").onclick = (event) => {
  const b = event.target.closest("[data-screen]");
  if (b && !b.classList.contains("active")) return tab(b.dataset.screen);
};
function gridTable(headings, entries, emptyMessage) {
  if (!entries.length) return '<p class="empty">' + esc(emptyMessage) + "</p>";
  const head = headings
    .map((x) => '<th scope="col">' + esc(x) + "</th>")
    .join("");
  const body = entries
    .map(
      (cells) =>
        "<tr>" +
        cells.map((cell) => "<td>" + cell + "</td>").join("") +
        "</tr>",
    )
    .join("");
  return (
    "<table><thead><tr>" +
    head +
    "</tr></thead><tbody>" +
    body +
    "</tbody></table>"
  );
}
function showImage(image) {
  $("zoom").src = image.src;
  $("large").showModal();
}
function openTask(id) {
  $("search").value = "";
  $("filters").firstElementChild.click();
  return tab("desk", id);
}
screens.set("desk", (uid) => load(uid || active));
screens.set("products", () => catalog());
all(".close").forEach((b) => (b.onclick = () => b.closest("dialog").close()));
all(".add").forEach((b) => (b.onclick = () => $("product").showModal()));
function job(code) {
  if (!products.length) return $("product").showModal();
  $("submit").reset();
  if (code) $("choice").value = code;
  $("job").showModal();
}
all(".new, #monitorNew").forEach((b) => (b.onclick = () => job()));
async function catalog() {
  products = await api("products");
  $("catalog").innerHTML =
    products
      .map(
        (p) =>
          `<div class="card"><small>${esc(p.code)}</small><h2>${esc(p.name)}</h2><p>${esc(p.batch)} · ${p.kind === "cast" ? "铸件" : "PCB"}</p><button class="soft" data-code="${esc(p.code)}">新建检测 →</button></div>`,
      )
      .join("") || "请先建立产品档案";
  $("choice").innerHTML = products
    .map(
      (p) =>
        `<option value="${esc(p.code)}">${esc(p.name)} · ${esc(p.batch)} · ${esc(p.code)}</option>`,
    )
    .join("");
  all("[data-code]").forEach((b) => (b.onclick = () => job(b.dataset.code)));
}
bind("create", async (f) => {
  let p = await api("products", Object.fromEntries(f));
  await catalog();
  $("create").reset();
  job(p.code);
});
async function sample(field, name) {
  const result = await fetch("/api/sample/" + name);
  if (!result.ok) throw Error("教学样本读取失败");
  let dt = new DataTransfer();
  dt.items.add(new File([await result.blob()], name));
  $("submit").elements[field].files = dt.files;
}
$("demo").onclick = async () => {
  let f = $("submit").elements;
  await sample(
    "image",
    products.find((p) => p.code === f.product.value).kind + ".jpg",
  );
  await sample("audio", "pump.wav");
  f.value.value = 20;
  f.lo.value = 19.9;
  f.hi.value = 20.1;
};
$("calib").onclick = () => {
  for (let k of ["value", "lo", "hi"])
    $("submit").elements[k].value = { value: 85.6, lo: 85.5, hi: 85.7 }[k];
  return sample("gauge", "gauge.jpg");
};
bind("submit", async (f) => {
  if (!f.get("gauge").size) f.delete("gauge");
  let t = await api("tasks", f);
  await openTask(t.inspection_id);
});
bind("save", async (f) => {
  await api("tasks/" + current.id + "/review", {
    ...Object.fromEntries(f),
    revision: current.reviews.length,
  });
  await load(current.id);
});
function list() {
  const q = $("search").value.toLowerCase();
  let shown = rows.filter(
    (t) =>
      [t.id, t.product, t.name, t.batch].join(" ").toLowerCase().includes(q) &&
      (!filter ||
        (filter === 1
          ? t.state === "已完成" && !t.revisions
          : t.state === "失败")),
  );
  $("total").textContent = shown.length + " 项";
  $("queue").innerHTML =
    shown
      .map(
        (t) =>
          `<button data-id="${esc(t.id)}" class="item ${active === t.id ? "picked" : ""}"><div class="row"><b>${esc(t.name)}</b>${tag(t.state === "已完成" ? t.level : t.state)}</div><small>${esc(t.id)}</small><small>${when(t.created).slice(5)} · ${t.revisions ? "已回填" : t.state === "已完成" ? "待复核" : t.state}</small></button>`,
      )
      .join("") || "<p>暂无匹配任务</p>";
  const bench = Array.from($("queue").children).filter(
    (e, i) => shown[i]?.batch === "PERF-10",
  );
  if (bench.length) {
    let group = document.createElement("details");
    group.innerHTML = "<summary>并发测试 · " + bench.length + " 条</summary>";
    group.open = !!q || bench.some((el) => el.classList.contains("picked"));
    group.append(...bench);
    $("queue").append(group);
  }
  all("[data-id]").forEach((b) => (b.onclick = () => load(b.dataset.id)));
}
$("search").oninput = list;
all("#filters button").forEach(
  (b, i) =>
    (b.onclick = () => {
      filter = i;
      all("#filters button").forEach((x) =>
        x.classList.toggle("chosen", x === b),
      );
      list();
    }),
);
async function load(uid) {
  clearTimeout(refresh);
  let id = ++request,
    latest = await api("tasks");
  if (id !== request) return;
  rows = latest.sort(
    (a, b) => Number(a.batch === "PERF-10") - Number(b.batch === "PERF-10"),
  );
  active = uid || rows.find((x) => x.batch !== "PERF-10")?.id || rows[0]?.id;
  list();
  if (!active) {
    $("rail").replaceChildren();
    $("detail").innerHTML = '<div class="card">请先建档并新建检测任务。</div>';
    return;
  }
  if (active !== current?.id) {
    $("rail").replaceChildren();
    $("detail").innerHTML = '<div class="card empty">正在读取检测任务…</div>';
  }
  let t = await api("tasks/" + encodeURIComponent(active));
  if (id !== request) return;
  current = t;
  let v = t.visual,
    a = t.audio,
    d = t.agent,
    f = t.fusion,
    m = t.measure,
    base = "/api/tasks/" + encodeURIComponent(t.id) + "/files/",
    ok = t.state === "已完成";
  $("detail").innerHTML =
    `<div class="card hero"><div class="row"><h2>${esc(t.name)}　${tag(f?.status || t.state)}</h2>${ok ? '<a href="' + base + 'report">下载报告 ↓</a>' : ""}</div><p>${esc(t.id)}　/　${esc(t.batch)}　/　${when(t.created)}</p><div class="row"><b>${esc(f?.rule || t.state)}</b><span>${t.elapsed ?? 0} s</span></div>${f?.reasons.length ? '<div class="alert">' + esc(f.reasons.join(" · ")) + "　｜　需人工核验</div>" : ""}${t.error ? "<p>" + esc(t.error) + '</p><button id="retry">重试任务</button>' : ""}</div>
 <div class="card"><div class="row"><h3>视觉检测　${tag(v?.status || (t.error ? "未完成" : "处理中"))}</h3><small>${esc(v?.version)}　${pct(v?.confidence)}</small></div><div class="pair images"><figure><img src="${base}image"><figcaption>原始图像</figcaption></figure>${v ? '<figure><img src="' + base + 'heat"><figcaption>' + (t.kind === "pcb" ? "缺陷定位" : "分类响应热图") + "</figcaption></figure>" : ""}</div>
 ${v ? "<p>" + v.size.join(" × ") + " px　·　分值 " + v.score.toFixed(4) + "　·　阈值 " + v.threshold.toFixed(4) + "　·　" + v.ms + " ms</p>" : ""}
 ${v?.boxes.length ? "<details><summary>查看 " + v.boxes.length + " 个缺陷框及坐标</summary>" + v.boxes.map((z) => "<p>" + esc(z.label) + "　" + pct(z.confidence) + "　[" + z.bbox.join(", ") + "]</p>").join("") + "</details>" : !v ? "" : t.kind === "pcb" ? "<small>未检出达到阈值的缺陷框。</small>" : "<small>热图仅用于解释分类响应，不能据此定位裂纹。</small>"}</div>
 <div class="pair"><div class="card"><h3>尺寸测量　${tag(t.gauge && !v ? "计算中" : m.value >= m.lo && m.value <= m.hi ? "OK" : "NG")}</h3><h2 class="number">${t.gauge && !v ? "—" : m.value.toFixed(3)} <small>mm</small></h2><p>公差区间　${m.lo} – ${m.hi} mm</p><small>${esc(m.source)}</small>${Number.isFinite(m.calibration_proxy_mm) ? `<p>标定误差参考 ${m.calibration_proxy_mm.toFixed(4)} mm · ${m.manual_review ? "需复测" : "仅供参考"}</p>` : ""}${t.gauge && v ? '<img src="' + base + 'view">' : ""}</div>
 <div class="card"><h3>水泵音频　${tag(a?.reasons?.length ? "需复听" : a?.status || (t.error ? "未完成" : "处理中"))}</h3>
 ${a ? audioDetail(a) : ""}<audio controls preload="metadata" src="${base}audio"></audio></div></div>
 <div class="card"><div class="row"><h3>执行记录</h3><a target="_blank" href="/api/tasks/${encodeURIComponent(t.id)}">查看 JSON ↗</a></div>${trace(t)}</div>`;
  $("rail").innerHTML =
    `<div class="card"><div class="row"><h3>智能诊断</h3><small>VLM + RAG</small></div>${d ? '<div class="obs"><b>视觉观察</b>　' + esc(d.observation) + "<br><small>" + esc(d.version) + " · " + d.vlm_ms + " ms</small></div><b>处置建议</b><p>" + esc(d.advice) + "</p>" : "<p>" + esc(t.error || "等待模型结果与引用…") + "</p>"}
 ${ok ? '<button class="primary full" id="fill">填写人工复核</button>' : ""}${t.reviews.map((r) => "<p>" + esc(r.reviewer) + " · " + esc(r.action) + "<br>" + esc(r.opinion) + "<br><small>" + when(r.stamp) + "</small></p>").join("")}</div>
 <div class="card"><div class="row"><h3>知识依据</h3><small>${d?.sources.length || 0} 条引用</small></div><p>教学资料 · 未经生产签发</p>${d ? d.sources.map((s) => "<details><summary>" + esc(s.id) + "　" + esc(s.section) + "</summary><small>" + esc(s.title + " " + s.location) + "</small><p>" + esc(s.text) + "</p></details>").join("") : ""}</div>`;
  if (ok)
    $("fill").onclick = () => {
      $("save").reset();
      $("rid").textContent = t.id;
      $("review").showModal();
    };
  if ($("retry"))
    $("retry").onclick = async () => {
      await api("tasks/" + t.id + "/retry", {});
      load(t.id);
    };
  all("#detail img").forEach((im) => (im.onclick = () => showImage(im)));
  if (ok)
    document.dispatchEvent(
      new CustomEvent("inspection:complete", { detail: t }),
    );
  if (!ok && !t.error && !$("desk").hidden)
    refresh = setTimeout(() => load(t.id), 1600);
}
function audioDetail(a) {
  const score = (n) => (Number.isFinite(n) ? n.toFixed(4) : "—");
  const changed =
    Number.isFinite(a.base_score) && Math.abs(a.score - a.base_score) > 1e-7;
  return `<p>模型判定 ${esc(a.status)}　·　阈值 ${score(a.threshold)}<br>
    ${changed ? "原始分 " + score(a.base_score) + " → 校准后 " + score(a.score) : "异常分 " + score(a.score)}</p>
    <small>${esc(a.version)} · ${esc(a.review_policy)}<br>
    置信度 ${pct(a.confidence)} · ${esc(a.rate)} Hz · ${esc(a.ms)} ms</small>
    ${a.reasons?.length ? '<p class="notice">拒识原因　·　' + esc(a.reasons.join("、")) + "</p>" : ""}`;
}
function trace(t) {
  return (
    '<div class="steps">' +
    ["视觉推理", "音频推理", "规则融合", "智能诊断"]
      .map(
        (n, i) =>
          "<div><b>" +
          (t.trace[i] ? "✓ " : "○ ") +
          n +
          "</b><br><small>" +
          (t.trace[i] ? t.trace[i].ms + " ms" : "等待") +
          "</small></div>",
      )
      .join("") +
    "</div>"
  );
}
$("exit").onclick = async () => {
  await api("logout", {});
  location.reload();
};
async function start() {
  const me = await api("me");
  const role = {demo:"教学演示", inspector:"质检员", reviewer:"审核员", admin:"管理员"}[me.role];
  document.body.dataset.role = me.role;
  $("who").hidden = false;
  $("who").textContent = role;
  $("who").disabled = me.role !== "admin";
  if (me.role === "admin") $("who").onclick = async () => {
    const s = await api("admin/summary");
    alert("产品 " + s.products + " 件　检测 " + s.tasks + " 次　质检复核 " + s.reviews + " 次");
  };
  document.querySelector("header").hidden = false;
  document.querySelector("main").hidden = false;
  catalog().catch(warn);
  tab("monitor");
}
bind("auth", async (f) => {
  await api("login", f);
  await start();
});
$("login").oncancel = (e) => e.preventDefault();
window.addEventListener("DOMContentLoaded", async () => {
  let m;
  try {
    m = await api("mode");
  } catch (error) {
    $("tip").textContent = "暂时无法读取后端状态，请检查服务后刷新页面。";
    $("auth").querySelector("button").textContent = "重新连接";
    $("auth").onsubmit = (event) => {
      event.preventDefault();
      location.reload();
    };
    $("login").showModal();
    return;
  }
  $("secret").hidden = m.local;
  $("auth").elements.account.disabled = false;
  for (const opt of $("auth").elements.account.options) opt.hidden = m.local && opt.value !== "inspector";
  $("tip").textContent = m.local
    ? "本机演示账号，仅限回环地址。"
    : "请使用内网质检账号登录。";
  if (m.authenticated) start();
  else $("login").showModal();
});
