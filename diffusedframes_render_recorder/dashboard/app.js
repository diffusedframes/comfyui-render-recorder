"use strict";
const BASE = "/df-render-recorder";
const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = String(text);
  return e;
};
const append = (parent, ...children) => {
  children.filter(Boolean).forEach((c) => parent.append(c));
  return parent;
};
const state = {
  runs: [],
  key: null,
  kind: "all",
  tab: "overview",
  detail: null,
  output: 0,
  request: 0,
  listRequest: 0,
  total: 0,
  recordCount: 0,
  canDelete: false,
};
const imageExt = new Set(["png", "jpg", "jpeg", "webp", "gif", "avif", "bmp"]);
const videoExt = new Set(["mp4", "webm", "mov", "mkv"]);
const audioExt = new Set(["mp3", "wav", "flac", "ogg"]);
const ext = (p) =>
  String(p || "")
    .split(".")
    .pop()
    .toLowerCase();
const mediaUrl = (key, index, download = false) =>
  BASE +
  "/api/media?" +
  new URLSearchParams({ key, index, ...(download ? { download: "1" } : {}) });
const fileUrl = (name) =>
  BASE + "/api/file?" + new URLSearchParams({ key: state.key, name });
const value = (v) =>
  Array.isArray(v)
    ? v.map(value).join(", ")
    : v === null || v === undefined
      ? "Unknown"
      : typeof v === "object"
        ? JSON.stringify(v)
        : String(v);
const date = (iso) => {
  const d = new Date(iso);
  return Number.isNaN(+d)
    ? "Time unknown"
    : new Intl.DateTimeFormat(undefined, {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      }).format(d);
};
const modelRows = (r) => r.models || r.model_file_inputs?.submitted || [];
function title(r) {
  const rows = modelRows(r);
  const model =
    rows.find((x) => /unet|checkpoint|ckpt|transformer/.test(x.input)) ||
    rows[0];
  return model
    ? value(model.value)
        .split(/[\\/]/)
        .pop()
        .replace(/\.(safetensors|gguf|ckpt|pt|bin)$/i, "")
        .replace(/_(bf16|fp16|fp8.*|int8.*)$/i, "")
        .replace(/[_-]/g, " ")
        .replace(/\b[a-z]/g, (c) => c.toUpperCase())
    : "Recorded workflow";
}
const label = (r) =>
  r.record_status === "completed_success"
    ? "Completed"
    : r.record_status === "completed_error"
      ? "Failed"
      : r.record_status === "running"
        ? "Unfinished"
        : "Unknown";
function statusBadge(r) {
  return el(
    "span",
    "badge" + (r.record_status === "completed_error" ? " error" : ""),
    label(r),
  );
}
async function get(path) {
  const r = await fetch(BASE + path, {
    cache: "no-store",
    headers: { Accept: "application/json" },
  });
  if (!r.ok) throw Error("Request failed (" + r.status + "). Try refreshing.");
  return r.json();
}
let toastTimer;
function toast(text) {
  $("#toast").textContent = text;
  $("#toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("#toast").hidden = true), 2600);
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("Copied to clipboard");
  } catch {
    toast("Clipboard unavailable. Select the text to copy it.");
  }
}
function button(text, action, cls = "button") {
  const b = el("button", cls, text);
  b.type = "button";
  b.addEventListener("click", action);
  return b;
}
function download(text, name, cls = "button") {
  const a = el("a", cls, text);
  a.href = fileUrl(name);
  a.download = name;
  return a;
}
async function refreshStatus() {
  try {
    const s = await get("/api/status");
    $("#status-dot").classList.toggle("active", !!s.active);
    $("#status-title").textContent = s.active
      ? "Recording automatically"
      : "Recorder unavailable";
    $("#status-subtitle").textContent = s.active
      ? "Run a workflow. We’ll keep the record."
      : s.message || "Saved records are still available.";
    $("#version").textContent = "v0.3.0 preview";
    state.canDelete =
      !!s.deletion_available &&
      ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
    updateDeleteControls();
    const url = new URL(s.comfyui_url || location.origin);
    if (
      url.protocol === "http:" &&
      ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname)
    )
      $("#open-comfy").href = url.origin + "/";
  } catch {
    $("#status-title").textContent = "Connection interrupted";
    $("#status-subtitle").textContent =
      "Refresh when your local server is available.";
  }
}
async function loadRuns(more = false) {
  const seq = ++state.listRequest;
  try {
    const params = new URLSearchParams({
      q: $("#search").value,
      kind: state.kind,
      state: $("#state").value,
      offset: more ? state.runs.length : 0,
    });
    const data = await get("/api/runs?" + params);
    if (seq !== state.listRequest) return;
    state.runs = more ? state.runs.concat(data.runs) : data.runs;
    state.total = data.total;
    state.recordCount = data.counts.all;
    updateDeleteControls();
    for (const kind of ["all", "images", "videos"])
      $("#count-" + kind).textContent = data.counts[kind];
    $("#library-count").textContent = data.counts.all;
    $("#load-more").hidden = state.runs.length >= state.total;
    renderList();
    if (!state.key && state.runs.length) await selectRun(state.runs[0].key);
    if (!state.key && !state.runs.length) {
      $("#detail").replaceChildren(
        empty(
          "Your next render starts here",
          "Run a workflow in ComfyUI. Its record will appear here automatically.",
        ),
      );
    }
    if (data.unavailable)
      toast(data.unavailable + " incomplete record(s) could not be read.");
  } catch (error) {
    $("#run-list").replaceChildren(
      el("div", "no-matches error-text", error.message),
    );
  }
}
function renderList() {
  const list = $("#run-list");
  list.replaceChildren();
  if (!state.runs.length) {
    list.append(
      el(
        "div",
        "no-matches",
        "No matching renders. Try another search or filter.",
      ),
    );
    return;
  }
  for (const r of state.runs) {
    const card = button(
      "",
      () => selectRun(r.key),
      "run-card" + (r.key === state.key ? " selected" : ""),
    );
    card.setAttribute("aria-label", title(r) + ", " + date(r.started_at));
    card.setAttribute("aria-pressed", String(r.key === state.key));
    const i = r.outputs.findIndex((x) =>
      imageExt.has(ext(x.relative_output_path)),
    );
    let thumb;
    if (i >= 0) {
      thumb = el("img", "run-thumb");
      thumb.src = mediaUrl(r.key, i);
      thumb.alt = "";
      thumb.loading = "lazy";
      thumb.addEventListener(
        "error",
        () => thumb.replaceWith(el("span", "run-thumb", "◫")),
        { once: true },
      );
    } else
      thumb = el(
        "span",
        "run-thumb",
        r.outputs.some((x) => videoExt.has(ext(x.relative_output_path)))
          ? "▷"
          : "◫",
      );
    const summary = el("div", "run-summary");
    const setting = (name) => r.settings.find((x) => x.input === name)?.value;
    const dimensions =
      setting("width") && setting("height")
        ? value(setting("width")) + " × " + value(setting("height"))
        : r.outputs.length + " output(s)";
    const meta = el("div", "run-meta");
    append(
      meta,
      el("span", "", date(r.started_at)),
      append(
        el("span"),
        el(
          "i",
          "run-dot" + (r.record_status === "completed_error" ? " error" : ""),
        ),
        document.createTextNode(label(r)),
      ),
    );
    append(
      summary,
      el("strong", "", title(r)),
      el("small", "", dimensions),
      meta,
    );
    append(card, thumb, summary);
    list.append(card);
  }
}
function empty(titleText, body) {
  return append(
    el("div", "empty-state"),
    el("span", "empty-symbol", "◫"),
    el("h2", "", titleText),
    el("p", "", body),
  );
}
async function selectRun(key) {
  const seq = ++state.request;
  state.key = key;
  state.output = 0;
  state.tab = "overview";
  renderList();
  $("#detail").replaceChildren(
    empty("Opening record", "Reading the saved output and settings…"),
  );
  try {
    const data = await get("/api/run?" + new URLSearchParams({ key }));
    if (seq !== state.request) return;
    state.detail = data;
    renderDetail();
  } catch (e) {
    if (seq === state.request)
      $("#detail").replaceChildren(
        empty("Could not open this record", e.message),
      );
  }
}
function texts() {
  const r = state.detail.record;
  const submitted = r.text_inputs?.submitted || [];
  const resolved = r.text_inputs?.resolved || [];
  const rows = [];
  const seen = new Set();
  for (const source of [...submitted, ...resolved]) {
    const matching = resolved.filter(
      (x) => x.node_id === source.node_id && x.input === source.input,
    );
    for (const row of matching.length ? matching : [source]) {
      const key = JSON.stringify([
        row.node_id,
        row.input,
        row.invocation_index,
        row.list_index,
        row.text,
      ]);
      if (!seen.has(key)) {
        seen.add(key);
        rows.push(row);
      }
    }
  }
  return rows;
}
function promptLabel(row) {
  const graph = state.detail.graph;
  for (const node of Object.values(graph)) {
    for (const [input, kind] of [
      ["positive", "Positive prompt"],
      ["negative", "Negative prompt"],
    ]) {
      if (
        Array.isArray(node.inputs?.[input]) &&
        node.inputs[input][0] === row.node_id
      )
        return kind;
    }
  }
  return "Text input · " + row.input;
}
function promptCard(row, compact = false) {
  const card = el("section", "prompt-card" + (compact ? " compact" : ""));
  const head = el("div", "prompt-card-head");
  append(
    head,
    el("span", "", promptLabel(row) + " · Node " + row.node_id),
    el(
      "span",
      "provenance",
      row.source === "resolved_node_input"
        ? "Observed at execution"
        : "Submitted text",
    ),
    button("Copy", () => copy(row.text), "text-button"),
  );
  append(card, head, el("p", "prompt-text", row.text));
  return card;
}
function rowsFor(group) {
  const r = state.detail.record[group] || {};
  const resolved = r.resolved || [];
  const submitted = r.submitted || [];
  return [
    ...resolved,
    ...submitted.filter(
      (s) =>
        !resolved.some((x) => x.node_id === s.node_id && x.input === s.input),
    ),
  ];
}
function getSetting(name) {
  return rowsFor("settings").find((x) => x.input === name)?.value;
}
function fact(name, v) {
  return append(el("div", "fact"), el("dt", "", name), el("dd", "", value(v)));
}
function renderDetail() {
  if (!state.detail) return;
  const r = state.detail.record;
  const detail = $("#detail");
  detail.replaceChildren();
  const heading = el("div", "detail-heading");
  const left = el("div");
  append(
    left,
    append(
      el("div", "record-kicker"),
      el(
        "span",
        "",
        "RUN " +
          String(r.prompt_id || "")
            .slice(0, 8)
            .toUpperCase(),
      ),
      statusBadge(r),
    ),
    el("h2", "", title(r)),
    el(
      "div",
      "detail-subtitle",
      date(r.started_at) +
        " · " +
        r.outputs.length +
        " output" +
        (r.outputs.length === 1 ? "" : "s"),
    ),
  );
  const actions = el("div", "actions");
  const first =
    texts().find((x) => promptLabel(x) === "Positive prompt") || texts()[0];
  if (first) actions.append(button("Copy prompt", () => copy(first.text)));
  actions.append(
    download("↓ Download record", "run-record.json", "button primary"),
  );
  const remove = button(
    "Delete record",
    () => openDeletion("record"),
    "button danger-text",
  );
  remove.dataset.deleteRecord = "true";
  remove.disabled = !state.canDelete;
  actions.append(remove);
  append(heading, left, actions);
  detail.append(heading);
  const tabs = el("nav", "tabs");
  tabs.setAttribute("aria-label", "Record views");
  for (const [id, name] of [
    ["overview", "Overview"],
    ["prompts", "Prompts"],
    ["settings", "Settings"],
    ["files", "Files"],
  ]) {
    const b = button(
      name,
      () => {
        state.tab = id;
        renderDetail();
      },
      "tab" + (state.tab === id ? " selected" : ""),
    );
    b.setAttribute("aria-current", state.tab === id ? "page" : "false");
    tabs.append(b);
  }
  detail.append(tabs);
  const body = el("div", "tab-body");
  detail.append(body);
  if (state.tab === "overview") overview(body);
  if (state.tab === "prompts") promptsView(body);
  if (state.tab === "settings") settingsView(body);
  if (state.tab === "files") filesView(body);
  const env = r.environment || {};
  append(
    detail,
    append(
      el("div", "environment"),
      el("span", "", "ComfyUI " + (env.comfyui_version || "unknown")),
      el("strong", "", env.gpu || "GPU not recorded"),
      el(
        "span",
        "",
        r.cached_node_ids?.length
          ? r.cached_node_ids.length + " cached node(s)"
          : "No cached nodes",
      ),
      el(
        "span",
        "",
        r.capture_errors?.length
          ? r.capture_errors.length + " capture notice(s)"
          : "No capture errors",
      ),
    ),
  );
}
function overview(body) {
  const r = state.detail.record;
  const layout = el("div", "preview-layout");
  const preview = el("div", "preview-wrap");
  const stage = el("div", "preview-stage");
  const artifact = r.outputs[state.output];
  if (artifact) {
    const path = artifact.relative_output_path;
    const extension = ext(path);
    let media;
    if (imageExt.has(extension)) {
      media = el("img");
      media.alt = "Recorded output " + path;
    } else if (videoExt.has(extension)) {
      media = el("video");
      media.controls = true;
      media.preload = "metadata";
    } else if (audioExt.has(extension)) {
      media = el("audio");
      media.controls = true;
      media.preload = "metadata";
    }
    if (media) {
      media.src = mediaUrl(state.key, state.output);
      media.addEventListener(
        "error",
        () =>
          stage.replaceChildren(
            el(
              "div",
              "no-preview",
              "This output cannot be previewed here. Use the original file.",
            ),
          ),
        { once: true },
      );
      stage.append(media);
    } else
      stage.append(
        el("div", "no-preview", "Preview unavailable for this format."),
      );
    const caption = el("div", "preview-caption");
    const link = el("a", "text-button", "↓ Original");
    link.href = mediaUrl(state.key, state.output, true);
    link.download = "";
    append(caption, el("span", "", path), link);
    append(preview, stage, caption);
    if (r.outputs.length > 1) {
      const picker = el("div", "output-picker");
      r.outputs.forEach((item, index) =>
        picker.append(
          button(
            "Output " + (index + 1) + (item.node_cached ? " · Cached" : ""),
            () => {
              state.output = index;
              renderDetail();
            },
            index === state.output ? "selected" : "",
          ),
        ),
      );
      preview.append(picker);
    }
  } else
    append(
      preview,
      append(
        stage,
        el(
          "div",
          "no-preview",
          r.record_status === "completed_error"
            ? "This job failed. Its submitted inputs are preserved."
            : "No saved output was reported for this job.",
        ),
      ),
    );
  const settings = el("aside");
  settings.append(el("h3", "section-label", "Run settings"));
  const dimensions =
    getSetting("width") && getSetting("height")
      ? value(getSetting("width")) + " × " + value(getSetting("height"))
      : undefined;
  append(
    settings,
    append(
      el("dl", "facts"),
      fact("Seed", getSetting("seed") ?? getSetting("noise_seed")),
      fact("Steps", getSetting("steps")),
      fact("Guidance / CFG", getSetting("cfg") ?? getSetting("guidance")),
      fact("Dimensions", dimensions),
      fact("Sampler", getSetting("sampler_name")),
      fact("Scheduler", getSetting("scheduler")),
    ),
  );
  settings.append(
    el(
      "p",
      "capture-note",
      "Observed inputs take priority. Values marked unknown were not captured. Check the full settings for workflows with multiple samplers.",
    ),
  );
  for (const model of modelRows(r).slice(0, 3))
    settings.append(
      append(
        el("div", "model-card"),
        el("small", "", model.input.replace(/_/g, " ")),
        el("code", "", value(model.value)),
      ),
    );
  append(layout, preview, settings);
  body.append(layout);
  const section = el("section", "prompt-section");
  append(
    section,
    append(
      el("div", "section-heading"),
      el("h3", "", "Captured prompt"),
      button(
        "View all text inputs →",
        () => {
          state.tab = "prompts";
          renderDetail();
        },
        "text-button",
      ),
    ),
  );
  const first =
    texts().find((x) => promptLabel(x) === "Positive prompt") || texts()[0];
  section.append(
    first
      ? promptCard(first, true)
      : el(
          "p",
          "capture-note",
          "No plain text input was captured for this job.",
        ),
  );
  body.append(section);
  if (r.capture_errors?.length || r.record_status === "running")
    body.append(
      el(
        "div",
        "info-banner warning",
        r.record_status === "running"
          ? "This archive has no completion confirmation. The job may still be running or may have been interrupted."
          : r.capture_errors.join(" · "),
      ),
    );
}
function promptsView(body) {
  body.append(el("h3", "section-label", "Text inputs, by node"));
  body.append(
    el(
      "div",
      "info-banner",
      "Observed text is the scalar text received by a node during execution. Internally generated text and opaque conditioning may not be visible. Cached nodes may have submitted text only.",
    ),
  );
  if (!texts().length)
    body.append(
      empty(
        "No captured text",
        "This workflow did not expose a recognized plain-text input.",
      ),
    );
  for (const row of texts()) {
    body.append(promptCard(row));
    body.append(
      el(
        "p",
        "capture-note",
        row.class_type +
          " · " +
          row.input +
          " · invocation " +
          row.invocation_index +
          " · list item " +
          row.list_index,
      ),
    );
  }
}
function table(body, titleText, rows) {
  body.append(el("h3", "section-label", titleText));
  const wrap = el("div", "table-wrap");
  const t = el("table");
  append(
    t,
    append(
      el("thead"),
      append(
        el("tr"),
        el("th", "", "Setting"),
        el("th", "", "Value"),
        el("th", "", "Node / source"),
      ),
    ),
  );
  const tbody = el("tbody");
  for (const row of rows)
    append(
      tbody,
      append(
        el("tr"),
        el("td", "", row.input),
        el("td", "value", value(row.value)),
        append(
          el("td"),
          el("span", "", row.class_type + " · " + row.node_id),
          el("br"),
          el(
            "small",
            "",
            row.source === "resolved_node_input"
              ? "Observed at execution"
              : "Submitted",
          ),
        ),
      ),
    );
  if (!rows.length)
    append(tbody, append(el("tr"), el("td", "", "No values captured")));
  append(t, tbody);
  append(wrap, t);
  body.append(wrap);
}
function settingsView(body) {
  table(body, "Generation settings", rowsFor("settings"));
  body.append(
    el(
      "div",
      "info-banner",
      "Seeds are displayed as decimal text to preserve their exact value. Timing in the record includes recording overhead; it is not GPU generation time.",
    ),
  );
  table(body, "Model filename inputs", rowsFor("model_file_inputs"));
}
const fileDescriptions = {
  "run-record.json": "Summary, prompts, settings and provenance",
  "prompts.txt": "Readable submitted and observed text inputs",
  "workflow.json": "Editable ComfyUI workflow, when supplied",
  "api-prompt.json": "Submitted execution graph",
  "resolved-inputs.json": "Inputs observed as nodes execute",
  "history.json": "Completed-job history and diagnostics",
};
function filesView(body) {
  body.append(el("h3", "section-label", "Keep the evidence with the output"));
  body.append(
    el(
      "div",
      "info-banner",
      "Downloads stay on your computer. Review prompts, workflow widgets, filenames and errors before sharing records. Named credential redaction is not a complete secret scanner.",
    ),
  );
  for (const name of state.detail.files) {
    append(
      body,
      append(
        el("div", "file-row"),
        el("span", "file-icon", name.endsWith(".txt") ? "TXT" : "JSON"),
        append(
          el("div", "file-description"),
          el("strong", "", name),
          el("small", "", fileDescriptions[name] || "Recorded file"),
        ),
        download("Download ↓", name),
      ),
    );
  }
  const r = state.detail.record;
  r.outputs.forEach((output, index) => {
    const a = el("a", "button", "Original ↓");
    a.href = mediaUrl(state.key, index, true);
    a.download = "";
    append(
      body,
      append(
        el("div", "file-row"),
        el("span", "file-icon", ext(output.relative_output_path).toUpperCase()),
        append(
          el("div", "file-description"),
          el("strong", "", output.relative_output_path),
          el(
            "small",
            "",
            Math.round(output.size_bytes / 1024) +
              " KB" +
              (output.node_cached ? " · Cached output" : ""),
          ),
        ),
        a,
      ),
    );
  });
}
let deletionPlan = null;
let deletionSequence = 0;
let deletionBusy = false;
const deletionDialog = $("#delete-dialog");
function updateDeleteControls() {
  $("#delete-all").disabled = !state.canDelete || !state.recordCount;
  $("#delete-availability").textContent = state.canDelete
    ? "Original media is kept."
    : "Restart ComfyUI with 0.3.0 to enable cleanup locally.";
  document
    .querySelectorAll("[data-delete-record]")
    .forEach((b) => (b.disabled = !state.canDelete));
}
async function postDeletion(action, payload) {
  const response = await fetch(BASE + "/api/deletion/" + action, {
    method: "POST",
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      "X-DF-Recorder-Client": "dashboard",
    },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw Error(await response.text());
  return response.json();
}
function enableDeleteConfirm() {
  $("#delete-confirm").disabled =
    deletionBusy ||
    !deletionPlan ||
    !deletionPlan.records ||
    (deletionPlan.scope === "all" &&
      $("#delete-phrase").value !== "DELETE ALL RECORDS");
}
async function openDeletion(scope) {
  if (!state.canDelete || deletionDialog.open) return;
  const seq = ++deletionSequence;
  deletionPlan = null;
  $("#delete-title").textContent =
    scope === "all" ? "Delete all records?" : "Delete this record?";
  $("#delete-confirm").textContent =
    scope === "all" ? "Delete all records" : "Delete record";
  $("#delete-description").textContent =
    "Checking which metadata files belong to these records…";
  $("#delete-phrase").value = "";
  $("#delete-phrase-label").hidden = scope !== "all";
  $("#delete-skipped").hidden = true;
  $("#delete-error").hidden = true;
  $("#delete-cancel").disabled = false;
  enableDeleteConfirm();
  deletionDialog.showModal();
  try {
    const plan = await postDeletion("prepare", { scope, key: state.key });
    if (seq !== deletionSequence || !deletionDialog.open) return;
    deletionPlan = plan;
    const filenames =
      scope === "all"
        ? " This applies to the whole library, including records hidden by filters."
        : plan.output_names.length
          ? " For: " + plan.output_names.join(", ") + "."
          : " Only this selected record will be removed.";
    $("#delete-description").textContent =
      "Permanently remove " +
      plan.records +
      " record(s) and " +
      plan.metadata_files +
      " metadata file(s), including " +
      plan.adjacent_json_files +
      " adjacent JSON file(s)." +
      filenames;
    $("#delete-skipped").hidden = !plan.skipped_records;
    $("#delete-skipped").textContent =
      plan.skipped_records +
      " unreadable or unverifiable record(s) will be preserved.";
    enableDeleteConfirm();
  } catch (error) {
    if (seq === deletionSequence && deletionDialog.open) {
      $("#delete-error").textContent = error.message;
      $("#delete-error").hidden = false;
    }
  }
}
$("#delete-all").addEventListener("click", () => openDeletion("all"));
$("#delete-cancel").addEventListener("click", () => deletionDialog.close());
$("#delete-phrase").addEventListener("input", enableDeleteConfirm);
deletionDialog.addEventListener("cancel", (event) => {
  if (deletionBusy) event.preventDefault();
});
deletionDialog.addEventListener("close", () => {
  ++deletionSequence;
  deletionPlan = null;
});
$("#delete-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!deletionPlan || deletionBusy || $("#delete-confirm").disabled) return;
  deletionBusy = true;
  $("#delete-cancel").disabled = true;
  enableDeleteConfirm();
  try {
    const result = await postDeletion("execute", {
      token: deletionPlan.token,
      confirmation:
        deletionPlan.scope === "all"
          ? $("#delete-phrase").value
          : "DELETE RECORD",
    });
    if (result.deleted_keys.includes(state.key)) {
      state.key = null;
      state.detail = null;
      ++state.request;
    }
    deletionDialog.close();
    await loadRuns();
    const message =
      "Deleted " +
      result.deleted_records +
      " record(s). Original images, videos and audio were kept." +
      (result.skipped_records
        ? " " +
          result.skipped_records +
          " record(s) could not be verified and were preserved."
        : "") +
      (result.failed_records
        ? " " +
          result.failed_records +
          " record(s) could not be fully removed; refresh and review them."
        : "");
    toast(message);
    $("#cleanup-result").textContent = message;
    $("#cleanup-result").hidden = false;
  } catch (error) {
    deletionPlan = null; // A changed/expired plan must be prepared and reviewed again.
    $("#delete-error").textContent =
      error.message + " Close this dialog and refresh before retrying.";
    $("#delete-error").hidden = false;
  } finally {
    deletionBusy = false;
    $("#delete-cancel").disabled = false;
    enableDeleteConfirm();
  }
});
let searchTimer;
$("#search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => loadRuns(), 180);
});
$("#state").addEventListener("change", () => loadRuns());
for (const b of document.querySelectorAll("[data-kind]"))
  b.addEventListener("click", () => {
    state.kind = b.dataset.kind;
    document.querySelectorAll("[data-kind]").forEach((x) => {
      x.classList.toggle("selected", x === b);
      x.setAttribute("aria-pressed", String(x === b));
    });
    loadRuns();
  });
$("#refresh").addEventListener("click", async () => {
  await Promise.all([refreshStatus(), loadRuns()]);
  if (state.key) await selectRun(state.key);
  toast("Library refreshed");
});
$("#load-more").addEventListener("click", () => loadRuns(true));
refreshStatus();
loadRuns();
setInterval(() => {
  if (!document.hidden) {
    refreshStatus();
    loadRuns();
  }
}, 15000);
