"use strict";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const node = (tag, text, className) => {
  const result = document.createElement(tag);
  if (text != null) result.textContent = text;
  if (className) result.className = className;
  return result;
};
const modes = (run) => run.fault_requested ? "故障注入演示" : "标准直接证明";
const state = {
  runs: new Map(), theorems: new Map(), defaultTheorem: null, selected: null, latest: null, tab: "lean", ready: false,
  pending: false, checking: false, stopped: false, checkResult: null, disclosures: new Map()
};
const activeRun = () => [...state.runs.values()].find((run) => run.status === "running");
const currentRun = () => state.runs.get(state.selected);
const theoremFor = (run) => state.theorems.get(run ? run.record?.theorem_id || run.theorem_id : $("#theorem").value)
  || state.theorems.get(state.defaultTheorem);
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23"
});
const displayTime = (value) => value ? dateFormat.format(new Date(value)) : "";
const tactic = (value) => node("code", value);
const prettyVersion = (value) => value?.match(/\d+\.\d+\.\d+(?:-[\w.]+)?/)?.[0] || value || "待检测";

let toastTimer;
function toast(message) {
  const target = $("#toast");
  target.textContent = message;
  target.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { target.hidden = true; }, 3800);
}

async function request(path, data) {
  const response = await fetch(path, data === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}

function setTheme(theme) {
  const dark = theme === "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("#theme").setAttribute("aria-pressed", String(dark));
  $("#theme").replaceChildren(node("span", dark ? "☀" : "☾"), dark ? "浅色模式" : "深色模式");
  $("#theme").firstChild.setAttribute("aria-hidden", "true");
  try { localStorage.setItem("matrix-proof-theme", dark ? "dark" : "light"); } catch (_) { /* optional storage */ }
}
try { setTheme(localStorage.getItem("matrix-proof-theme")); } catch (_) { setTheme("light"); }
$("#theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

function drawer(open) {
  $("#sidebar").classList.toggle("open", open);
  $("#scrim").hidden = !open;
  $("#open-menu").setAttribute("aria-expanded", String(open));
  if (open) $("#close-menu").focus();
  else if (matchMedia("(max-width: 700px)").matches) $("#open-menu").focus();
}
$("#open-menu").onclick = () => drawer(true);
$("#close-menu").onclick = $("#scrim").onclick = () => drawer(false);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && $("#sidebar").classList.contains("open")) drawer(false);
});

let stream;
function connection(online, label) {
  $("#connection-dot").className = `status-dot ${online ? "passed" : "warning"}`;
  $("#connection-text").textContent = label;
}

async function init() {
  try {
    const data = await request("/api/state");
    $("#model").value = data.model_default;
    $("#lean-version").textContent = prettyVersion(data.lean_version);
    $("#lean-version").title = data.lean_version || "";
    $("#ollama-version").textContent = prettyVersion(data.ollama_version);
    $("#mathlib-version").textContent = data.mathlib_commit?.slice(0, 8) || "待检测";
    $("#mathlib-version").title = data.mathlib_commit || "";
    state.defaultTheorem = data.default_theorem_id;
    state.theorems = new Map(data.theorems.map((spec) => [spec.id, spec]));
    $("#theorem").replaceChildren(...data.theorems.map((spec) => new Option(spec.name, spec.id)));
    $("#theorem").value = state.defaultTheorem;
    state.latest = data.latest_export_id;
    for (const run of [...data.history].reverse()) state.runs.set(run.run_id, run);
    state.selected = data.active_run_id || state.latest || data.history[0]?.run_id;
    state.ready = true;
    render();
    stream = new EventSource(`/api/events?after=${data.event_id}`);
    stream.onopen = () => connection(true, "已连接");
    stream.onerror = () => connection(false, "正在重连");
    for (const kind of ["run_started", "stage", "log", "run_completed", "run_failed"]) {
      stream.addEventListener(kind, ({data: raw}) => receive(JSON.parse(raw)));
    }
  } catch (error) {
    connection(false, "连接失败");
    const message = `读取工作台失败。${error.message}`;
    $("#timeline").replaceChildren(node("p", message, "empty"));
    $("#artifact-content").replaceChildren(node("p", message, "empty"));
    $("#runs").replaceChildren(node("p", "任务记录暂不可用", "sidebar-empty muted"));
  }
}

function receive(message) {
  const id = message.run_id;
  if (message.type === "run_started") {
    state.runs.set(id, {...message, source: "session", status: "running", events: []});
    state.selected = id;
    state.checkResult = null;
  } else {
    const run = state.runs.get(id);
    if (!run) return;
    if (message.type === "stage" || message.type === "log") {
      run.events.push(message);
      if (message.stage === "ollama_ready") $("#ollama-version").textContent = prettyVersion(message.version);
    } else if (message.type === "run_completed") {
      Object.assign(run, message, {status: "completed"});
      state.latest = id;
      $("#lean-version").textContent = prettyVersion(run.record.lean_version);
      $("#lean-version").title = run.record.lean_version;
    } else if (message.type === "run_failed") {
      Object.assign(run, message, {status: "failed"});
    }
  }
  if (message.type === "log") {
    if (state.selected === id) renderLog(currentRun());
    return;
  }
  if (message.type === "stage") {
    renderRuns();
    if (state.selected === id) renderTrace(currentRun());
    return;
  }
  render();
}

function renderControls() {
  const running = Boolean(activeRun()) || state.pending;
  const disabled = !state.ready || state.stopped || running || state.checking;
  $("#theorem").disabled = disabled;
  $("#mode").disabled = disabled;
  $("#model").disabled = disabled;
  $("#start").disabled = disabled;
  $("#start").classList.toggle("pulse", running);
  $("#start").textContent = running ? "验证运行中…" : "▷  开始形式化证明";
  $("#check").disabled = disabled || !state.latest;
  $("#check").textContent = state.checking ? "↻  正在复验…" : "↻  复验导出成果";
  $("#shutdown").disabled = disabled;
  writeCheckResult($("#check-result"), state.checkResult, false);
}

function renderRuns() {
  const list = $("#runs");
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  list.replaceChildren();
  for (const run of [...state.runs.values()].reverse()) {
    const item = node("button", null, "run-item");
    item.type = "button";
    item.dataset.id = run.run_id;
    item.setAttribute("aria-current", String(run.run_id === state.selected));
    const body = node("span");
    body.append(node("strong", theoremFor(run)?.name));
    const checks = run.record?.checks?.length ?? run.events.filter((event) => event.stage === "lean_check_result").length;
    body.append(node("small", [run.fault_requested ? "故障演示" : "标准", `${checks}轮校验`, displayTime(run.timestamp)].filter(Boolean).join(" · ")));
    if (run.record?.final_tactic) body.append(node("small", run.record.final_tactic, "run-tactic"));
    const dot = node("span", null, `status-dot ${{completed: "passed", failed: "failed", running: "pending", available: ""}[run.status]}`);
    dot.setAttribute("aria-label", {completed: "通过", failed: "失败", running: "运行中", available: "待复验"}[run.status]);
    item.append(dot, body);
    item.onclick = () => {
      state.selected = run.run_id;
      render();
      if ($("#sidebar").classList.contains("open")) drawer(false);
    };
    list.append(item);
    if (focused === run.run_id) item.focus({preventScroll: true});
  }
  if (!list.children.length) list.append(node("p", "开始证明后，任务记录将显示在这里。", "sidebar-empty muted"));
}

function pill(label, type, withDot = false) {
  const badge = node("span", null, `pill ${type}`);
  if (withDot) badge.append(node("span", null, "status-dot"), " ");
  badge.append(label);
  return badge;
}

function renderVerdict(run) {
  const check = run && state.selected === state.latest ? state.checkResult : null;
  const status = run?.status;
  const type = {running: "warning", completed: "passed", failed: "failed"}[status] || "neutral";
  const label = {running: "运行中", completed: "Lean 4内核已验证", failed: "验证失败"}[status] || "等待验证";
  const result = $("#verdict");
  const badge = check
    ? pill(check.passed ? "Lean 4复验通过" : "复验失败", check.passed ? "passed" : "failed", true)
    : pill(label, type, true);
  result.className = badge.className;
  result.replaceChildren(...badge.childNodes);
  const axioms = $("#axioms");
  const values = check ? (check.passed ? check.axioms : null) : run?.record?.recheck?.axioms;
  axioms.hidden = !values;
  axioms.replaceChildren(node("span", values?.length ? "依赖公理" : "无公理依赖"));
  for (const name of values || []) axioms.append(tactic(name));
}

function recordEvents(record) {
  if (!record) return [];
  const result = [];
  const add = (stage, data) => result.push({type: "stage", stage, ...data});
  if (record.lean_signatures) add("read_signatures", {phase: "passed", signatures: record.lean_signatures});
  if (record.retrieval) add("retrieval", {phase: "passed", ...record.retrieval});
  if (record.generated) add("proof_generated", {phase: "passed", ...record.generated});
  if (record.fault_injected) add("fault_injected", {tactic: record.checks?.[0]?.tactic, explanation: record.fault_explanation});
  const remaining = [...(record.candidate_commands || (record.checks || []).map(({tactic}) => tactic))];
  (record.checks || []).forEach((check, index, checks) => {
    add("lean_check_result", {attempt: index + 1, ...check});
    const used = remaining.indexOf(check.tactic);
    if (used >= 0) remaining.splice(used, 1);
    if (!check.passed && checks[index + 1]) add("repair", {
      attempt: index + 1, phase: "passed", tactic: checks[index + 1].tactic, remaining_commands: [...remaining]
    });
  });
  if (record.recheck) add("recheck", {phase: record.recheck.passed ? "passed" : "failed", ...record.recheck});
  if (record.final_tactic && record.recheck?.passed) add("exported", {});
  return result;
}

function codeBlock(text, diagnostic) {
  const block = node("pre", null, diagnostic ? `diagnostic ${diagnostic}` : "");
  if (diagnostic) block.textContent = text;
  else block.append(highlight(text || "", "lean"));
  return block;
}

function artifactLink(label, tab) {
  const button = node("button", label, "button secondary");
  button.type = "button";
  button.onclick = () => {
    selectTab(tab, true);
    $("#inspector").scrollIntoView({block: "nearest"});
  };
  return button;
}

function traceCards(run) {
  const cards = new Map();
  const put = (id, icon, title, summary, status, label, details = [], open = false) => {
    cards.set(id, {id, icon, title, summary, status, label, details, open});
  };
  const env = "环境与引理检索准备";
  const exportTitle = "独立复验与成果导出";
  const events = run.source === "exported" ? recordEvents(run.record) : run.events;
  for (const event of events) {
    if (event.type !== "stage") continue;
    const {stage, phase, attempt, tactic: command} = event;
    const waiting = phase === "started";
    const progress = waiting ? "warning" : "passed";
    switch (stage) {
      case "prepare_lean":
      case "ollama_ready":
      case "read_signatures": {
        let summary = "正在检查Lean和mathlib";
        if (stage === "prepare_lean" && !waiting) summary = "Lean环境就绪，正在连接Ollama";
        if (stage === "ollama_ready") summary = `Ollama ${event.version}就绪，等待读取引理`;
        const signatures = event.signatures;
        const queries = signatures?.match(/^@Matrix\.[\w]+/gm) || [];
        if (stage === "read_signatures") {
          summary = waiting ? "正在执行#check查询" : "已读取mathlib引理签名";
        }
        put("environment", "≡", env, summary, signatures ? "passed" : "warning",
          signatures ? "就绪" : "准备中",
          signatures ? [codeBlock([...queries.map((lemma) => "#check " + lemma), "", signatures].join("\n"))] : []);
        break;
      }
      case "retrieval":
        put("retrieval", "⌕", "检索Agent", waiting ? "正在比对引理签名与证明目标" : tactic(event.lemma),
          progress, waiting ? "检索中" : "已选定");
        break;
      case "proof_generated":
        put("proof", "›_", "证明Agent", waiting ? "正在构造首轮候选命令" : tactic(command),
          progress, waiting ? "生成中" : "已生成", command ? [codeBlock(command)] : []);
        break;
      case "fault_injected":
        put("fault", "!", "故障注入节点", command ? tactic(command) : "已选用预设错误候选",
          "warning", "演示故障", [
            node("p", event.explanation || "Lean会检查预设错误候选，并把真实诊断交给修正Agent。")
          ]);
        break;
      case "lean_check_start":
      case "lean_check_result": {
        const pending = stage === "lean_check_start";
        const type = pending ? "warning" : event.passed ? "passed" : "failed";
        const details = [codeBlock(command)];
        if (event.passed) details.push(node("p", event.axioms?.length ? `依赖公理 ${event.axioms.join(" · ")}` : "无公理依赖"));
        if (event.diagnostic && !event.passed) details.push(codeBlock(event.diagnostic, "failed"));
        put(`lean-${attempt}`, pending ? "…" : event.passed ? "✓" : "×", `Lean 4编译校验 · 第${attempt}轮`, tactic(command), type,
          pending ? "校验中" : `exit code ${event.exit_code}`, details, !pending && !event.passed);
        break;
      }
      case "repair":
        put(`repair-${attempt}`, "↻", "修正Agent", waiting ? "正在根据Lean诊断筛选下一条命令" : tactic(command),
          progress, waiting ? "修正中" : "已修正", [
            node("p", "本轮可选的未尝试命令"),
            codeBlock(event.remaining_commands.join("\n")),
            ...(command ? [node("p", "修正Agent选中的命令"), codeBlock(command)] : [])
          ]);
        break;
      case "recheck":
        put("export", "↗", exportTitle, waiting ? "正在重新编译待导出的Lean文件" : `Lean复验退出码 ${event.exit_code}`,
          phase === "failed" ? "failed" : progress, waiting ? "复验中" : `exit code ${event.exit_code}`,
          event.diagnostic ? [codeBlock(event.diagnostic, phase === "failed" ? "failed" : "passed")] : []);
        break;
      case "exported": {
        const shortcuts = node("div", null, "artifact-tools");
        shortcuts.append(artifactLink("Lean源码", "lean"), artifactLink("证明说明", "md"), artifactLink("运行记录", "json"));
        put("export", "↗", exportTitle, "Lean复验通过，已导出3份成果", "passed", "exit code 0", [shortcuts]);
        break;
      }
    }
  }
  if (run.status === "failed" && run.error) {
    for (const card of cards.values()) {
      if (card.status === "warning" && card.id !== "fault") {
        card.status = "failed";
        card.label = "已中止";
      }
    }
    put("error", "!", "任务失败", run.error.split("\n")[0], "failed", "失败", [codeBlock(run.error, "failed")], true);
  }
  return cards;
}

function renderLog(run) {
  const log = $("#run-log");
  const lines = run?.events.filter((event) => event.type === "log").map((event) => event.message).filter(Boolean) || [];
  log.hidden = !lines.length;
  log.lastElementChild.textContent = lines.join("\n\n");
}

function renderTrace(run) {
  $("#trace-meta").textContent = run ? [modes(run), displayTime(run.timestamp)].filter(Boolean).join(" · ") : "";
  const timeline = $("#timeline");
  timeline.replaceChildren();
  if (!run) timeline.append(node("p", "选择验证模式并开始证明当前定理。", "empty"));
  else {
    const cards = traceCards(run);
    if (!cards.size) timeline.append(node("p", run.status === "running" ? "正在准备证明环境…" : "此任务没有执行轨迹。", "empty"));
    for (const card of cards.values()) {
      const details = node("details", null, `step ${card.status}`);
      const key = `${run.run_id}/${card.id}`;
      details.open = state.disclosures.get(key) ?? card.open;
      const summary = node("summary");
      const icon = node("span", card.icon, "step-icon");
      icon.setAttribute("aria-hidden", "true");
      const title = node("span");
      const description = node("span", null, "step-summary");
      description.append(card.summary);
      title.append(node("span", card.title, "step-title"), description);
      summary.append(icon, title, pill(card.label, card.status));
      summary.addEventListener("click", () => state.disclosures.set(key, !details.open));
      details.append(summary);
      if (card.details.length) {
        const body = node("div", null, "step-body");
        body.append(...card.details);
        details.append(body);
      }
      timeline.append(details);
    }
  }
  renderLog(run);
}

const tokenPatterns = {
  lean: /(--[^\n]*|\/-[\s\S]*?-\/)|("(?:\\.|[^"\\])*")|(#(?:print|check)\b)|\b(import|theorem|by|exact|axioms|set_option|universe|true)\b|\b(Type|Nat|CommSemiring|NonUnitalSemiring|NonUnitalNonAssocSemiring|Add|Matrix(?:\.[\w]+)?|Fin|Fintype|AddCommMonoid|CommMagma|Mul)\b/g,
  json: /("(?:\\.|[^"\\])*")(?=\s*:)|("(?:\\.|[^"\\])*")|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g
};
const tokenClasses = {
  lean: ["comment", "string", "command", "key", "type"],
  json: ["property", "string", "key", "number"]
};
function highlight(text, language) {
  const fragment = document.createDocumentFragment();
  let end = 0;
  for (const match of text.matchAll(tokenPatterns[language])) {
    fragment.append(text.slice(end, match.index));
    const group = match.slice(1).findIndex((part) => part !== undefined);
    fragment.append(node("span", match[0], `t-${tokenClasses[language][group]}`));
    end = match.index + match[0].length;
  }
  fragment.append(text.slice(end));
  return fragment;
}

function numberedCode(text, language) {
  const view = node("pre", null, "code-view");
  view.tabIndex = 0;
  view.setAttribute("aria-label", language === "lean" ? "Lean源码" : "运行记录JSON");
  text.replace(/\n$/, "").split("\n").forEach((line, index) => {
    const row = node("code", null, "code-line");
    const number = node("span", String(index + 1), "line-number");
    number.setAttribute("aria-hidden", "true");
    const code = node("span");
    code.append(highlight(line, language));
    row.append(number, code);
    view.append(row);
  });
  return view;
}

const mathCommands = {times: "×", cdot: "·", sum: "∑", in: "∈", le: "≤", ge: "≥", ell: "ℓ"};
function renderMath(source, inline = false) {
  const tokens = source.match(/\\[a-zA-Z]+|\\.|[{}_^]|\s+|[^\\]/gu) || [];
  let cursor = 0;
  function atom(roman = false) {
    const token = tokens[cursor++];
    if (!token) return "";
    if (token === "{") return sequence("}", roman);
    if (token === "\\mathsf" || token === "\\mathrm") {
      while (/^\s+$/.test(tokens[cursor] || "")) cursor++;
      const content = atom(true);
      if (token === "\\mathsf") return content;
      const upright = node("span", null, "math-rm");
      upright.append(content);
      return upright;
    }
    if (token.startsWith("\\")) return mathCommands[token.slice(1)] || token.slice(1);
    if (!roman && /^[a-zA-Z]$/.test(token)) return node("var", token);
    return token;
  }
  function sequence(stop, roman = false) {
    const fragment = document.createDocumentFragment();
    while (cursor < tokens.length && tokens[cursor] !== stop) {
      const sum = tokens[cursor] === "\\sum";
      const base = atom(roman);
      const scripts = document.createDocumentFragment();
      const limits = {};
      while (tokens[cursor] === "^" || tokens[cursor] === "_") {
        const position = tokens[cursor++] === "^" ? "sup" : "sub";
        const script = atom(roman);
        if (sum) limits[position] = script;
        else {
          const wrapper = node(position);
          wrapper.append(script);
          scripts.append(wrapper);
        }
      }
      if (sum && Object.keys(limits).length) {
        const stack = node("span", null, "math-limits");
        for (const value of [limits.sup, base, limits.sub]) {
          const line = node("span");
          if (value) line.append(value);
          stack.append(line);
        }
        fragment.append(stack);
      } else fragment.append(base, scripts);
    }
    if (tokens[cursor] === stop) cursor++;
    return fragment;
  }
  const math = node("span", null, inline ? "math math-inline" : "math");
  math.append(sequence(null));
  return math;
}

function proseInline(paragraph, text) {
  const syntax = /\\\(([\s\S]*?)\\\)|`([^`]+)`|\[([^\]]+)\]\(运行记录\.json\)/g;
  let end = 0;
  for (const match of text.matchAll(syntax)) {
    paragraph.append(text.slice(end, match.index));
    if (match[1] !== undefined) paragraph.append(renderMath(match[1], true));
    else if (match[2] !== undefined) paragraph.append(tactic(match[2]));
    else {
      const link = node("a", match[3]);
      link.href = "#tab-json";
      link.onclick = (event) => { event.preventDefault(); selectTab("json", true); };
      paragraph.append(link);
    }
    end = match.index + match[0].length;
  }
  paragraph.append(text.slice(end));
}

function explanation(text) {
  const article = node("article", null, "explanation");
  for (const block of text.trim().split(/\n\s*\n/)) {
    if (block.startsWith("\\[") && block.endsWith("\\]")) {
      const display = node("div", null, "math-display");
      for (const source of block.slice(2, -2).trim().split("\n")) {
        const line = node("div", null, "math-line");
        line.append(renderMath(source.trim()));
        display.append(line);
      }
      article.append(display);
    } else if (/^#{1,6} /.test(block)) article.append(node("h3", block.replace(/^#+ /, "")));
    else {
      const paragraph = node("p");
      proseInline(paragraph, block);
      article.append(paragraph);
    }
  }
  return article;
}

function copyAction(label, text) {
  const button = node("button", label, "button");
  button.type = "button";
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(text);
      toast("已复制到剪贴板");
    } catch (_) { toast("无法访问剪贴板。可以选中文本后手动复制。"); }
  };
  return button;
}

function downloadAction(label, filename, text, latest) {
  const link = node("a", label, "button");
  link.href = latest ? `/api/artifact/${encodeURIComponent(filename)}` : "#panel";
  link.download = filename;
  if (!latest) link.onclick = (event) => {
    event.preventDefault();
    const url = URL.createObjectURL(new Blob([text], {type: "text/plain;charset=utf-8"}));
    const temporary = node("a");
    temporary.href = url;
    temporary.download = filename;
    document.body.append(temporary);
    temporary.click();
    temporary.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return link;
}

function writeCheckResult(target, result, detailed) {
  target.hidden = !result;
  target.replaceChildren();
  target.className = `inline-result ${result ? result.passed ? "passed" : "failed" : ""}`;
  if (result) {
    target.append(`${result.passed ? "复验通过" : "复验失败"} · exit code ${result.exit_code}`);
    if (detailed && result.diagnostic) target.append(node("pre", result.diagnostic));
  }
}

function renderInspector(run) {
  const {tab} = state;
  const leanFilename = theoremFor(run)?.output_filename;
  if (leanFilename) {
    $("#tab-lean").textContent = leanFilename;
    $("#tab-lean").title = leanFilename;
  }
  const latest = Boolean(run) && state.latest === run.run_id;
  const tools = $("#artifact-tools");
  const content = $("#artifact-content");
  const json = run?.record ? JSON.stringify(run.record, null, 2) + "\n" : "";
  const file = {
    lean: [run?.lean_code, "复制代码", "下载 .lean", leanFilename],
    md: [run?.explanation_md, null, "下载 .md", "证明说明.md"],
    json: [json, "复制 JSON", "下载 JSON", "运行记录.json"]
  }[tab];
  const [text, copy, download, filename] = file;
  $("#artifact-origin").textContent = latest ? "成果/" : run ? "任务快照" : "成果/";
  $("#panel").setAttribute("aria-labelledby", `tab-${tab}`);
  for (const button of $$(".tabs button")) {
    const selected = button.dataset.tab === tab;
    button.setAttribute("aria-selected", String(selected));
    button.tabIndex = selected ? 0 : -1;
  }
  tools.replaceChildren();
  content.replaceChildren();
  tools.hidden = !text;
  if (text) {
    if (copy) tools.append(copyAction(copy, text));
    tools.append(downloadAction(download, filename, text, latest));
    if (tab === "lean" && latest) {
      const verify = node("button", state.checking ? "正在复验…" : "↻  立即复验", "button");
      verify.type = "button";
      verify.dataset.recheck = "";
      verify.onclick = recheck;
      verify.disabled = $("#check").disabled;
      tools.append(verify);
    }
    content.append(tab === "md" ? explanation(text) : numberedCode(text, tab));
  } else {
    content.append(node("p", run?.status === "running" ? "证明通过后将在此显示成果。" : "此任务没有可查看的文件。", "empty"));
  }
  writeCheckResult($("#inspector-result"), latest ? state.checkResult : null, true);
}

function selectTab(tab, focus = false) {
  state.tab = tab;
  renderInspector(currentRun());
  if (focus) $(`#tab-${tab}`).focus({preventScroll: true});
}

const tabButtons = $$(".tabs button");
for (const [index, button] of tabButtons.entries()) {
  button.onclick = () => selectTab(button.dataset.tab);
  button.onkeydown = (event) => {
    const next = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: tabButtons.length - 1}[event.key];
    if (next === undefined) return;
    event.preventDefault();
    selectTab(tabButtons[(next + tabButtons.length) % tabButtons.length].dataset.tab, true);
  };
}

function renderTheorem(run) {
  const spec = theoremFor(run);
  if (!spec) return;
  $("#theorem").value = spec.id;
  const header = $(".theorem");
  if (header.dataset.theorem === spec.id) return;
  const changed = Boolean(header.dataset.theorem);
  header.dataset.theorem = spec.id;
  header.querySelector("h1").textContent = spec.name;
  $(".topbar-path span").textContent = spec.short_label;
  const formula = header.querySelector(".statement");
  // These fragments come from the bundled theorem registry.
  formula.innerHTML = spec.formula_html;
  formula.setAttribute("aria-label", spec.formula_aria);
  header.querySelector(".dimensions").innerHTML = spec.dimensions_html.join("");
  if (changed && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    header.animate([{opacity: 0.65}, {opacity: 1}], {duration: 150, easing: "ease-out"});
  }
}

$("#theorem").onchange = () => {
  state.selected = null;
  render();
};

function render() {
  const run = currentRun();
  renderControls();
  renderTheorem(run);
  renderRuns();
  renderVerdict(run);
  renderTrace(run);
  renderInspector(run);
}

$("#start").onclick = async () => {
  const model = $("#model").value.trim();
  if (!model) { toast("请输入本地模型标签"); $("#model").focus(); return; }
  const fault = $("#mode input:checked").value === "fault";
  const theorem_id = $("#theorem").value;
  state.pending = true;
  renderControls();
  renderInspector(currentRun());
  if ($("#sidebar").classList.contains("open")) drawer(false);
  try {
    const result = await request("/api/run", {inject_fault: fault, model, theorem_id});
    if (!state.runs.has(result.run_id)) {
      receive({
        type: "run_started", run_id: result.run_id, model, theorem_id,
        fault_requested: fault, timestamp: new Date().toISOString()
      });
    }
  } catch (error) {
    toast(error.message);
  } finally {
    state.pending = false;
    renderControls();
    renderInspector(currentRun());
  }
};

async function recheck() {
  state.checking = true;
  state.checkResult = null;
  renderControls();
  renderInspector(currentRun());
  try {
    state.checkResult = await request("/api/check-export", {});
    toast(state.checkResult.passed ? "Lean 4复验通过" : "Lean 4复验失败");
  } catch (error) {
    toast(error.message);
  } finally {
    state.checking = false;
    renderControls();
    renderVerdict(currentRun());
    renderInspector(currentRun());
  }
}
$("#check").onclick = recheck;

$("#shutdown").onclick = async () => {
  try {
    await request("/api/shutdown", {});
    stream?.close();
    state.stopped = true;
    connection(false, "服务已退出");
    toast("本地服务已退出");
    renderControls();
    renderInspector(currentRun());
  } catch (error) { toast(error.message); }
};

init();
