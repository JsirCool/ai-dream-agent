const state = {
  versions: [],
  activeVersionId: null,
  activeConversationId: null,
  route: "/chat",
};

const $ = (id) => document.getElementById(id);

const STATUS_LABELS = {
  active: "展示中",
  archived: "已归档",
  draft: "草稿",
  created: "已创建",
  completed: "已完成",
  failed: "失败",
  success: "成功",
};

const RISK_LABELS = {
  high: "高风险",
  medium: "中风险",
  low: "低风险",
};

const PROFILE_LABELS = {
  basic: "基础人设",
  language_style: "说话风格",
  taboo: "不要说的话",
  scenario_style: "场景语气",
};

const PROMPT_LABELS = {
  system_safety: "安全边界",
  agent_role: "智能体角色",
  persona: "人设设定",
  style: "表达风格",
  output_format: "输出格式",
  acceptance_test: "验收测试",
};

const MEMORY_LABELS = {
  core_persona: "核心人设",
  style: "表达风格",
  imported_corpus: "导入语料",
  hallucination_case: "幻觉案例",
};

const SOURCE_LABELS = {
  user_provided: "创作者确认",
  imported_corpus: "导入语料",
  manually_verified: "人工确认",
  local_stub: "本地演示模型",
  test_console: "演示聊天",
};

const EVENT_LABELS = {
  hallucination: "疑似幻觉",
  risk_case: "风险问题",
  style_issue: "风格不像",
  user_feedback: "观众反馈",
};

const ROUTES = {
  "/chat": {
    title: "对话演示",
    subtitle: "看看基础人设智能体现在会怎样回应观众问题",
  },
  "/versions": {
    title: "版本存档",
    subtitle: "保存人设成长的每一个阶段，方便对比展示",
  },
  "/persona": {
    title: "人设素材",
    subtitle: "录入创作者确认过的设定、口头禅和语料来源",
  },
  "/prompt": {
    title: "提示词",
    subtitle: "维护当前版本的角色、风格和安全边界",
  },
  "/memory": {
    title: "记忆库",
    subtitle: "管理对话时会被命中的可追溯记忆",
  },
  "/trace": {
    title: "过程回放",
    subtitle: "把一次回答拆开看，让观众理解它为什么这样说",
  },
};

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const data = await response.json();
  if (!response.ok) {
    const error = data.error || { message: "请求失败" };
    throw new Error(`${error.code || response.status}: ${error.message}`);
  }
  return data;
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  window.setTimeout(() => el.classList.remove("show"), 2400);
}

function currentVersion() {
  return state.versions.find((item) => item.version_id === state.activeVersionId) || null;
}

async function init() {
  bindNavigation();
  bindForms();
  window.addEventListener("popstate", () => {
    setRoute(normalizeRoute(window.location.pathname), { replace: true });
  });
  setRoute(normalizeRoute(window.location.pathname), { replace: true });
  await checkHealth();
  await loadVersions();
}

function bindNavigation() {
  document.querySelectorAll(".nav-link").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      setRoute(link.dataset.route || "/chat");
    });
  });
}

function normalizeRoute(pathname) {
  if (!pathname || pathname === "/" || pathname === "/index.html") {
    return "/chat";
  }
  if (pathname === "/console") {
    return "/chat";
  }
  return ROUTES[pathname] ? pathname : "/chat";
}

function setRoute(route, options = {}) {
  const nextRoute = normalizeRoute(route);
  state.route = nextRoute;
  if (options.replace) {
    window.history.replaceState({}, "", nextRoute);
  } else if (window.location.pathname !== nextRoute) {
    window.history.pushState({}, "", nextRoute);
  }
  renderRoute();
}

function renderRoute() {
  const config = ROUTES[state.route] || ROUTES["/chat"];
  document.body.dataset.route = state.route.replace("/", "");
  $("routeTitle").textContent = config.title;
  $("routeSubtitle").textContent = config.subtitle;
  document.title = `${config.title} · 做梦智能体 V1.0`;
  document.querySelectorAll(".nav-link").forEach((link) => {
    const active = link.dataset.route === state.route;
    link.classList.toggle("active", active);
    if (active) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });
  document.querySelectorAll(".view").forEach((view) => {
    const active = view.dataset.view === state.route;
    view.classList.toggle("active", active);
    view.hidden = !active;
  });
  window.scrollTo(0, 0);
}

function bindForms() {
  $("createVersionBtn").addEventListener("click", createV10);
  $("snapshotBtn").addEventListener("click", createSnapshot);
  $("openTraceBtn").addEventListener("click", () => {
    if (!state.activeConversationId) return toast("暂无可查看的过程回放");
    setRoute("/trace");
  });
  $("versionSelect").addEventListener("change", async (event) => {
    state.activeVersionId = event.target.value;
    renderActiveVersion();
    await refreshVersionData();
  });
  $("personaForm").addEventListener("submit", submitPersona);
  $("corpusForm").addEventListener("submit", submitCorpus);
  $("promptForm").addEventListener("submit", submitPrompt);
  $("memoryForm").addEventListener("submit", submitMemory);
  $("chatForm").addEventListener("submit", submitChat);
  $("observationForm").addEventListener("submit", submitObservation);
}

async function checkHealth() {
  try {
    const health = await api("/api/health");
    $("healthDot").className = "status-dot ok";
    $("healthText").textContent = health.use_llm_stub ? "本地演示模型" : "真实模型已连接";
  } catch (error) {
    $("healthDot").className = "status-dot error";
    $("healthText").textContent = "后端不可用";
  }
}

async function loadVersions() {
  const data = await api("/api/versions");
  state.versions = data.versions;
  if (!state.activeVersionId && state.versions.length) {
    const active = state.versions.find((item) => item.status === "active") || state.versions[0];
    state.activeVersionId = active.version_id;
  }
  renderVersions();
  renderActiveVersion();
  await refreshVersionData();
}

function renderVersions() {
  $("versionCount").textContent = `${state.versions.length}`;
  $("versionSelect").innerHTML = state.versions
    .map(
      (item) =>
        `<option value="${escapeHtml(item.version_id)}">${escapeHtml(item.version_no)} · ${escapeHtml(statusLabel(item.status))}</option>`,
    )
    .join("");
  if (state.activeVersionId) {
    $("versionSelect").value = state.activeVersionId;
  }
  $("versionList").innerHTML =
    state.versions
      .map(
        (item) => `
          <div class="row">
            <strong>${escapeHtml(item.version_no)}</strong>
            <span>${escapeHtml(item.version_name)}</span>
            <span>${escapeHtml(statusLabel(item.status))}</span>
            <span>${escapeHtml(localizeText(item.change_summary || ""))}</span>
            <button class="secondary" data-activate="${escapeHtml(item.version_id)}">设为展示版本</button>
          </div>
        `,
      )
      .join("") || `<div class="item"><strong>暂无版本</strong><span>点击创建 V1.0</span></div>`;
  document.querySelectorAll("[data-activate]").forEach((button) => {
    button.addEventListener("click", async () => {
      await api(`/api/versions/${button.dataset.activate}/activate`, { method: "POST", body: "{}" });
      toast("版本已激活");
      await loadVersions();
    });
  });
}

function renderActiveVersion() {
  const version = currentVersion();
  $("activeVersionLabel").textContent = version ? `${version.version_no} · ${statusLabel(version.status)}` : "未选择版本";
  $("activeVersionLabel").title = version ? `${version.version_no} · ${version.version_name} · ${statusLabel(version.status)}` : "未选择版本";
  $("chatVersionLabel").textContent = version ? `${version.version_no} · ${version.version_name}` : "未选择版本";
}

async function refreshVersionData() {
  if (!state.activeVersionId) return;
  await Promise.all([loadPersonas(), loadPrompts(), loadMemory(), loadConversations(), loadSnapshot()]);
}

async function createV10() {
  try {
    const version = await api("/api/versions", {
      method: "POST",
      body: JSON.stringify({
        version_id: "v1_0",
        version_no: "V1.0",
        version_name: "基础人设智能体版",
        change_summary: "V1.0 基础人设、提示词、记忆索引、对话演示和观察日志基线。",
      }),
    });
    await api(`/api/versions/${version.version_id}/activate`, { method: "POST", body: "{}" });
    toast("V1.0 已创建");
    await loadVersions();
  } catch (error) {
    toast(error.message);
  }
}

async function createSnapshot() {
  if (!state.activeVersionId) return toast("请先选择版本");
  try {
    const snapshot = await api(`/api/versions/${state.activeVersionId}/snapshot`, {
      method: "POST",
      body: JSON.stringify({ snapshot_type: "v1_baseline" }),
    });
    $("snapshotView").classList.remove("empty");
    $("snapshotView").innerHTML = renderSnapshot(snapshot);
    toast("版本存档已保存");
    await loadVersions();
  } catch (error) {
    toast(error.message);
    await loadSnapshot();
  }
}

async function loadSnapshot() {
  if (!state.activeVersionId) return;
  try {
    const snapshot = await api(`/api/versions/${state.activeVersionId}/snapshot`);
    $("snapshotView").classList.remove("empty");
    $("snapshotView").innerHTML = renderSnapshot(snapshot);
  } catch {
    $("snapshotView").classList.add("empty");
    $("snapshotView").textContent = "暂无版本存档";
  }
}

async function submitPersona(event) {
  event.preventDefault();
  if (!state.activeVersionId) return toast("请先选择版本");
  const formEl = event.currentTarget;
  const form = new FormData(formEl);
  await api("/api/personas", {
    method: "POST",
    body: JSON.stringify({
      version_id: state.activeVersionId,
      profile_type: form.get("profile_type"),
      source: form.get("source"),
      content: form.get("content"),
    }),
  });
  formEl.reset();
  toast("人设已保存");
  await loadPersonas();
}

async function submitCorpus(event) {
  event.preventDefault();
  if (!state.activeVersionId) return toast("请先选择版本");
  const formEl = event.currentTarget;
  const form = new FormData(formEl);
  const result = await api("/api/corpus/import", {
    method: "POST",
    body: JSON.stringify({
      version_id: state.activeVersionId,
      source: form.get("source"),
      content: form.get("content"),
    }),
  });
  formEl.reset();
  toast(`导入 ${result.created_memory_items.length} 条记忆`);
  await loadMemory();
}

async function loadPersonas() {
  const data = await api(`/api/personas?version_id=${encodeURIComponent(state.activeVersionId)}`);
  $("personaList").innerHTML = renderItems(
    data.personas,
    (item) => label(PROFILE_LABELS, item.profile_type),
    (item) => `来源：${sourceLabel(item.source)} · 可信度：${item.confidence}`,
    (item) => localizeText(item.content),
  );
}

async function submitPrompt(event) {
  event.preventDefault();
  if (!state.activeVersionId) return toast("请先选择版本");
  const formEl = event.currentTarget;
  const form = new FormData(formEl);
  await api("/api/prompts", {
    method: "POST",
    body: JSON.stringify({
      version_id: state.activeVersionId,
      prompt_type: form.get("prompt_type"),
      content: form.get("content"),
    }),
  });
  formEl.reset();
  toast("提示词已保存");
  await loadPrompts();
}

async function loadPrompts() {
  const data = await api(`/api/prompts?version_id=${encodeURIComponent(state.activeVersionId)}`);
  $("promptList").innerHTML = renderItems(
    data.prompts,
    (item) => label(PROMPT_LABELS, item.prompt_type),
    (item) => `状态：${statusLabel(item.status)} · 校验：${item.checksum.slice(0, 10)}`,
    (item) => localizeText(item.content),
  );
}

async function submitMemory(event) {
  event.preventDefault();
  if (!state.activeVersionId) return toast("请先选择版本");
  const formEl = event.currentTarget;
  const form = new FormData(formEl);
  await api("/api/memory-items", {
    method: "POST",
    body: JSON.stringify({
      version_id: state.activeVersionId,
      category: form.get("category"),
      topic: form.get("topic"),
      content: form.get("content"),
      source_type: "user_provided",
      trust_level: "user_provided",
    }),
  });
  formEl.reset();
  toast("记忆已保存");
  await loadMemory();
}

async function loadMemory() {
  const data = await api(`/api/memory-items?version_id=${encodeURIComponent(state.activeVersionId)}`);
  $("memoryList").innerHTML = renderItems(
    data.memory_items,
    (item) => `${label(MEMORY_LABELS, item.category)} · ${item.topic || "未命名主题"}`,
    (item) => `来源：${label(SOURCE_LABELS, item.source_type)} · 可信度：${label(SOURCE_LABELS, item.trust_level)}`,
    (item) => localizeText(item.content),
  );
}

async function submitChat(event) {
  event.preventDefault();
  if (!state.activeVersionId) return toast("请先选择版本");
  const formEl = event.currentTarget;
  const submitButton = formEl.querySelector("button");
  const form = new FormData(formEl);
  const userInput = String(form.get("user_input") || "").trim();
  if (!userInput) return;
  appendMessage("user", userInput);
  $("chatState").textContent = "生成中";
  submitButton.disabled = true;
  try {
    const result = await api("/api/agent/chat", {
      method: "POST",
      body: JSON.stringify({
        version_id: state.activeVersionId,
        channel: "test_console",
        user_input: userInput,
        context: { source: "dashboard" },
      }),
    });
    appendMessage(
      "assistant",
      `${localizeText(result.response)}\n\n追踪编号：${result.trace_id}\n风险等级：${riskLabel(result.risk_level)}`,
    );
    state.activeConversationId = result.conversation_id;
    $("chatState").textContent = "已回复";
    formEl.reset();
    await loadConversations();
    await loadTrace(result.conversation_id);
    setRoute("/chat");
  } catch (error) {
    appendMessage("assistant", error.message);
    $("chatState").textContent = "出错";
  } finally {
    submitButton.disabled = false;
  }
}

function appendMessage(role, content) {
  const message = document.createElement("div");
  message.className = `message ${role}`;
  message.textContent = content;
  $("chatLog").appendChild(message);
  $("chatLog").scrollTop = $("chatLog").scrollHeight;
}

async function loadConversations() {
  const suffix = state.activeVersionId ? `?version_id=${encodeURIComponent(state.activeVersionId)}` : "";
  const data = await api(`/api/conversations${suffix}`);
  $("traceMeta").textContent = `${data.conversations.length}`;
  $("conversationList").innerHTML =
    data.conversations
      .map(
        (item) => `
          <button class="item conversation-button" data-conversation="${escapeHtml(item.conversation_id)}">
            <strong>${escapeHtml(formatConversationTitle(item))}</strong>
            <span>状态：${escapeHtml(statusLabel(item.status))} · 风险：${escapeHtml(riskLabel(item.risk_level))} · 追踪编号：${escapeHtml(item.trace_id)}</span>
          </button>
        `,
      )
      .join("") || `<div class="item"><strong>暂无对话</strong><span>发送第一条消息后会出现</span></div>`;
  document.querySelectorAll("[data-conversation]").forEach((button) => {
    button.addEventListener("click", () => loadTrace(button.dataset.conversation));
  });
}

async function loadTrace(conversationId) {
  state.activeConversationId = conversationId;
  const trace = await api(`/api/conversations/${conversationId}/trace`);
  $("traceView").classList.remove("empty");
  $("traceView").innerHTML = renderTraceDetail(trace);
  renderChatTracePreview(trace);
}

function renderChatTracePreview(trace) {
  const preview = $("chatTracePreview");
  const modelTrace = trace.model_traces?.[0] || {};
  const retrieval = trace.retrieval_logs?.[0] || {};
  preview.classList.remove("empty");
  preview.innerHTML = `
    <div class="mini-stat"><span>风险等级</span><strong>${escapeHtml(riskLabel(trace.conversation?.risk_level))}</strong></div>
    <div class="mini-stat"><span>命中记忆</span><strong>${escapeHtml(String((retrieval.retrieved_memory_ids || []).length))} 条</strong></div>
    <div class="mini-stat"><span>模型来源</span><strong>${escapeHtml(modelTrace.is_stub ? "本地演示" : "真实模型")}</strong></div>
    <p>追踪编号：${escapeHtml(trace.conversation?.trace_id || "暂无")}</p>
  `;
}

async function submitObservation(event) {
  event.preventDefault();
  if (!state.activeConversationId) return toast("请先选择一条对话");
  const formEl = event.currentTarget;
  const form = new FormData(formEl);
  await api("/api/observations", {
    method: "POST",
    body: JSON.stringify({
      conversation_id: state.activeConversationId,
      event_type: form.get("event_type"),
      notes: form.get("notes"),
    }),
  });
  formEl.reset();
  toast("标注已保存");
  await loadTrace(state.activeConversationId);
}

function renderItems(items, title, meta, body) {
  return (
    items
      .map(
        (item) => `
          <div class="item">
            <strong>${escapeHtml(title(item))}</strong>
            <span>${escapeHtml(meta(item))}</span>
            <p>${escapeHtml(body(item))}</p>
          </div>
        `,
      )
      .join("") || `<div class="item"><strong>暂无记录</strong><span>保存后会出现</span></div>`
  );
}

function renderSnapshot(snapshot) {
  const data = snapshot.snapshot_json || {};
  const personaCount = data.persona_profiles?.length || 0;
  const promptCount = data.prompts?.length || 0;
  const memoryCount = data.memory_items?.length || 0;
  return `
    <div class="snapshot-summary">
      <div>
        <span>存档编号</span>
        <strong>${escapeHtml(snapshot.snapshot_id)}</strong>
      </div>
      <div>
        <span>人设素材</span>
        <strong>${personaCount} 条</strong>
      </div>
      <div>
        <span>提示词</span>
        <strong>${promptCount} 段</strong>
      </div>
      <div>
        <span>记忆</span>
        <strong>${memoryCount} 条</strong>
      </div>
    </div>
    <p class="snapshot-note">这个存档会作为后续版本对比的基线。</p>
  `;
}

function renderTraceDetail(trace) {
  const messages = trace.messages || [];
  const modelTrace = trace.model_traces?.[0] || {};
  const retrieval = trace.retrieval_logs?.[0] || {};
  const observations = trace.observation_logs || [];
  return `
    <div class="trace-section">
      <h4>本次对话</h4>
      <div class="trace-grid">
        <div><span>状态</span><strong>${escapeHtml(statusLabel(trace.conversation?.status))}</strong></div>
        <div><span>风险</span><strong>${escapeHtml(riskLabel(trace.conversation?.risk_level))}</strong></div>
        <div><span>通道</span><strong>${escapeHtml(label(SOURCE_LABELS, trace.conversation?.channel))}</strong></div>
        <div><span>追踪编号</span><strong>${escapeHtml(trace.conversation?.trace_id || "暂无")}</strong></div>
      </div>
    </div>
    <div class="trace-section">
      <h4>问答内容</h4>
      ${messages
        .map(
          (message) => `
            <div class="trace-message ${message.role === "user" ? "question" : "answer"}">
              <span>${message.role === "user" ? "观众提问" : "智能体回复"}</span>
              <p>${escapeHtml(localizeText(message.content))}</p>
            </div>
          `,
        )
        .join("")}
    </div>
    <div class="trace-section">
      <h4>它为什么这样答</h4>
      <div class="trace-grid">
        <div><span>模型来源</span><strong>${escapeHtml(modelTrace.is_stub ? "本地演示模型" : "真实模型")}</strong></div>
        <div><span>生成状态</span><strong>${escapeHtml(statusLabel(modelTrace.status))}</strong></div>
        <div><span>耗时</span><strong>${escapeHtml(String(modelTrace.latency_ms || 0))} 毫秒</strong></div>
        <div><span>命中记忆</span><strong>${escapeHtml(String((retrieval.retrieved_memory_ids || []).length))} 条</strong></div>
      </div>
    </div>
    <div class="trace-section">
      <h4>人工观察</h4>
      ${
        observations.length
          ? observations
              .map(
                (item) => `
                  <div class="observation-item">
                    <strong>${escapeHtml(label(EVENT_LABELS, item.event_type))}</strong>
                    <span>风险：${escapeHtml(riskLabel(item.risk_level))}</span>
                    <p>${escapeHtml(localizeText(item.notes || "暂无备注"))}</p>
                  </div>
                `,
              )
              .join("")
          : `<div class="observation-item"><strong>暂无观察</strong><span>可以在下方补充人工标注</span></div>`
      }
    </div>
  `;
}

function label(map, value) {
  return map[value] || value || "暂无";
}

function statusLabel(value) {
  return label(STATUS_LABELS, value);
}

function riskLabel(value) {
  return label(RISK_LABELS, value);
}

function sourceLabel(value) {
  return localizeText(value)
    .replace("seed:user_provided", "种子素材：创作者确认")
    .replace("manual:user_provided", "手动录入：创作者确认")
    .replace("manual:transcript", "手动录入：视频文案")
    .replace("user_provided", "创作者确认");
}

function localizeText(value) {
  return String(value ?? "")
    .replaceAll("AI Dream Agent", "做梦智能体")
    .replaceAll("Prompt", "提示词")
    .replaceAll("Memory Index", "记忆索引")
    .replaceAll("Observation Log", "观察日志")
    .replaceAll("Trace", "过程回放")
    .replaceAll("Skill", "技能")
    .replaceAll("stub", "演示模型");
}

function formatConversationTitle(item) {
  return item.created_at ? `对话 ${item.created_at.replace("T", " ").slice(5, 16)}` : "一条对话记录";
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

init().catch((error) => toast(error.message));
