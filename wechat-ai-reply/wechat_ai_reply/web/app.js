const state = {
  data: null,
  activeView: "overview",
};

const titleMap = {
  overview: "总览面板",
  operations: "操作中心",
  risk: "风控设置",
  knowledge: "知识库与模型",
  service: "后台服务",
  dingding: "钉钉协同",
  data: "数据中心",
  help: "帮助文档",
};

document.addEventListener("DOMContentLoaded", () => {
  bindNavigation();
  bindActions();
  bindForms();
  refresh();
  setInterval(refresh, 5000);
});

function bindNavigation() {
  document.querySelectorAll(".nav-item").forEach((button) => {
    button.addEventListener("click", () => {
      state.activeView = button.dataset.view;
      document.querySelectorAll(".nav-item").forEach((item) => item.classList.toggle("active", item === button));
      document.querySelectorAll(".view").forEach((view) => view.classList.toggle("active", view.id === state.activeView));
      document.querySelector("#view-title").textContent = titleMap[state.activeView] || "控制台";
    });
  });
}

function bindActions() {
  document.body.addEventListener("click", async (event) => {
    const action = event.target?.dataset?.action;
    if (!action) return;
    if (action === "refresh") return refresh();
    if (action === "start") return post("/api/start", {}, "启动请求已发送");
    if (action === "stop") return post("/api/stop", {}, "停止请求已发送");
    if (action === "check") return checkEnvironment();
    if (action === "export") return exportCsv();
    if (action === "backup") return backup();
    if (action === "test-ai") return testAi();
    if (action === "import") return importKnowledge();
  });
}

function bindForms() {
  document.querySelector("#risk-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    await post("/api/config", formPatch(event.target), "风控设置已保存");
  });

  document.querySelector("#service-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    await post("/api/config", formPatch(event.target), "后台服务已保存");
  });

  document.querySelector("#model-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    await post("/api/config", formPatch(event.target), "模型参数已保存");
  });

  document.querySelector("#knowledge-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    await post("/api/knowledge", { text: document.querySelector("#knowledge-text").value }, "知识库已保存");
  });
}

async function refresh() {
  const response = await fetch("/api/status");
  state.data = await response.json();
  render();
}

async function post(url, payload, okText) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!data.ok) {
    toast(data.error || "请求失败");
    return;
  }
  if (data.state) state.data = data.state;
  toast(okText);
  render();
}

async function checkEnvironment() {
  const response = await fetch("/api/check", { method: "POST" });
  const data = await response.json();
  document.querySelector("#check-result").textContent = JSON.stringify(data.checks || data, null, 2);
  toast("环境自检完成");
}

async function exportCsv() {
  const response = await fetch("/api/export", { method: "POST" });
  const data = await response.json();
  toast(data.ok ? `已导出：${data.path}` : data.error);
}

async function backup() {
  const response = await fetch("/api/backup", { method: "POST" });
  const data = await response.json();
  toast(data.ok ? `已备份：${data.path}` : data.error);
}

async function testAi() {
  const text = document.querySelector("#test-text").value.trim();
  const response = await fetch("/api/test-ai", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  const data = await response.json();
  document.querySelector("#test-result").textContent = data.ok ? data.reply : data.error;
  toast(data.ok ? "DeepSeek 测试完成" : "DeepSeek 测试失败");
}

async function importKnowledge() {
  const input = document.querySelector("#knowledge-file");
  if (!input.files.length) {
    toast("请选择资料文件");
    return;
  }
  const form = new FormData();
  form.append("file", input.files[0]);
  const response = await fetch("/api/import", { method: "POST", body: form });
  const data = await response.json();
  if (data.ok) {
    state.data = data.state;
    toast(`已导入 ${data.imported_chars} 字符`);
    render();
  } else {
    toast(data.error || "导入失败");
  }
}

function render() {
  if (!state.data) return;
  const { config, events } = state.data;
  const running = Boolean(state.data.running);
  const dryRun = Boolean(config.bot.dry_run);

  setText("#run-status", running ? "运行中" : "未启动");
  document.querySelector("#run-status").classList.toggle("muted", !running);
  setText("#send-status", dryRun ? "仿真模式" : "真实发送");
  document.querySelector("#send-status").classList.toggle("muted", dryRun);
  setText("#model-status", config.ai.model || "DeepSeek");

  setText("#metric-running", running ? "开启" : "关闭");
  setText("#metric-manual", config.bot.manual_takeover ? "开启" : "关闭");
  setText("#metric-replies", state.data.today_replies);
  setText("#metric-sent", state.data.today_sent);
  setText("#last-error", state.data.last_error || "");

  const latest = events?.length ? events[events.length - 1] : null;
  setText("#recent-signal", latest ? latest.message : "等待事件");
  renderEvents("#event-list", events);
  renderEvents("#data-events", events);

  document.querySelector("#knowledge-text").value = state.data.knowledge || "";
  fillForms(config);
}

function fillForms(config) {
  document.querySelectorAll("form [name]").forEach((field) => {
    const value = getPath(config, field.name);
    if (field.type === "checkbox") {
      field.checked = Boolean(value);
    } else if (Array.isArray(value)) {
      field.value = value.join("\n");
    } else if (value === null || value === undefined) {
      field.value = "";
    } else {
      field.value = value;
    }
  });
}

function renderEvents(selector, events = []) {
  const target = document.querySelector(selector);
  target.innerHTML = "";
  [...events].reverse().slice(0, 80).forEach((event) => {
    const row = document.createElement("div");
    row.className = "event";
    row.innerHTML = `
      <time>${escapeHtml(event.ts || "")}</time>
      <span class="kind">${escapeHtml(event.kind || "")}</span>
      <span>${escapeHtml(event.message || "")}</span>
    `;
    target.appendChild(row);
  });
}

function formPatch(form) {
  const patch = {};
  form.querySelectorAll("[name]").forEach((field) => {
    const path = field.name;
    let value;
    if (field.type === "checkbox") {
      value = field.checked;
    } else if (field.type === "number") {
      value = Number(field.value);
    } else if (field.tagName === "TEXTAREA" && ["bot.allowlist", "bot.blocklist", "bot.risk_keywords"].includes(path)) {
      value = field.value.split(/\r?\n|,/).map((item) => item.trim()).filter(Boolean);
    } else if (path === "wcf.host" && !field.value.trim()) {
      value = null;
    } else {
      value = field.value;
    }
    setPath(patch, path, value);
  });
  return patch;
}

function getPath(obj, path) {
  return path.split(".").reduce((current, key) => current?.[key], obj);
}

function setPath(obj, path, value) {
  const parts = path.split(".");
  let current = obj;
  parts.slice(0, -1).forEach((part) => {
    current[part] = current[part] || {};
    current = current[part];
  });
  current[parts[parts.length - 1]] = value;
}

function setText(selector, text) {
  document.querySelector(selector).textContent = text;
}

function toast(message) {
  const node = document.querySelector("#toast");
  node.textContent = message || "";
  node.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => node.classList.remove("show"), 2600);
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

