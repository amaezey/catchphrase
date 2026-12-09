"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("analyzer");
const textInput = byId("text-input");
const sample = byId("sample");
const files = byId("files");
const chooseFiles = byId("choose-files");
const fileHelpToggle = byId("file-help-toggle");
const fileHelpContent = byId("file-help-content");
const methodToggle = byId("method-toggle");
const methodHelp = byId("method-help");
const filePanel = byId("file-panel");
const fileAttention = byId("file-attention");
const fileList = byId("file-list");
const includedFiles = byId("included-files");
const includedFilesToggle = byId("included-files-toggle");
const includedFileList = byId("included-file-list");
const clearFiles = byId("clear-files");
const startOver = byId("start-over");
const analyze = byId("analyze");
const cancelAnalysis = byId("cancel-analysis");
const status = byId("status");
const analysisProgress = byId("analysis-progress");
const passageProgress = byId("passage-progress");
const passageProgressCount = byId("passage-progress-count");
const selection = byId("selection");
const error = byId("error");
const report = byId("report");
const reportNote = byId("report-note");
const reportHeading = byId("report-heading");
const runDetails = byId("run-details");
const editSources = byId("edit-sources");
const backToResults = byId("back-to-results");
const filter = byId("filter");
const resultCount = byId("result-count");
const matches = byId("matches");
const more = byId("show-more");
const views = Array.from(document.querySelectorAll('input[name="view"]'));
const viewNames = { phrases: "Catchphrases", words: "Words", ideas: "Similar passages" };
const inBrowser = document.documentElement.dataset.processing === "browser";
const stages = {
  loading: "Loading browser analysis tools…",
  model: inBrowser ? "Downloading the passage model…" : "Loading the passage model…",
  "model-init": "Preparing the passage model…",
  reading: "Reading inputs…",
  phrases: "Finding catchphrases…",
  passages: "Preparing passages…",
  embedding: "Processing passages…",
  scoring: "Comparing passages…",
};
const browserClient = inBrowser ? import("./browser_client.mjs") : null;

const sampleText = `We keep a paper trail for every change. The paper trail should tell the next person what happened.

Leave the decision in the notes so whoever comes next can understand the reason.

For each delivery, the last mile is where we lose the most time. The last mile takes longer when the handoff is unclear.

Make the reason for the decision visible in the notes so the next person can follow it. Keep a paper trail for changes made on Friday.`;

const pageSize = 20;
const requestLimit = 16 * 1024 * 1024;
const textFile = /\.(txt|md|markdown|json|jsonl|ndjson)$/i;
const archiveFile = /\.(zip|zst)$/i;
const databaseFile = /\.(sqlite3?|db)(?:-(?:wal|shm))?$/i;
const numbers = new Intl.NumberFormat();
let uploads = [];
let pending = false;
let analysisController;
let reading = false;
let result;
let filtered = [];
let inputVersion = 0;
let reportVersion = 0;
let fileDragDepth = 0;
let longIncludedList = false;
const searchText = new WeakMap();
const renderedUploadRows = new WeakMap();
const runFileUrls = new Set();

function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function count(value, singular, plural = `${singular}s`) {
  return `${numbers.format(value)} ${value === 1 ? singular : plural}`;
}

function showError(message = "") {
  error.textContent = message;
}

function announce(message, visible = false) {
  if (status.textContent !== message) status.textContent = message;
  status.classList.toggle("visually-hidden", !visible);
}

function showAnalysisStage(stage, progress) {
  if (!stages[stage]) return;
  announce(stages[stage], true);
  analysisProgress.hidden = !progress?.total;
  if (progress?.total) {
    const { completed, total } = progress;
    passageProgress.max = total;
    passageProgress.value = completed;
    passageProgressCount.textContent = `${numbers.format(completed)} of ${numbers.format(total)}`;
  }
}

function ready(upload) {
  return upload.inspection.status === "ready" && upload.inspection.kept > 0;
}

function selectedSources() {
  const sources = uploads.filter(ready).map(({ source }) => source);
  if (textInput.value.trim()) {
    sources.unshift({ name: "Pasted text", text: textInput.value, format: "text" });
  }
  return sources;
}

function updateReportNote() {
  if (!result) return;
  const message = !result.isSample && reportVersion !== inputVersion
    ? "Inputs changed. Run again to update these results."
    : "";
  if (reportNote.textContent !== message) reportNote.textContent = message;
  reportNote.hidden = !message;
}

function inputsChanged() {
  inputVersion += 1;
  updateReportNote();
}

function updateInputs() {
  const pasted = Boolean(textInput.value.trim());
  const filesReady = uploads.filter(ready).length;
  const filesChecking = uploads.filter(({ inspection }) => inspection.status === "checking").length;
  const filesToReview = uploads.filter(({ inspection }) => inspection.status === "choose").length;
  const filesExcluded = uploads.length - filesReady - filesChecking - filesToReview;
  sample.hidden = pending || pasted || uploads.length > 0;
  sample.disabled = pending || reading;
  textInput.disabled = pending;
  chooseFiles.disabled = pending || reading;
  byId("choose-files-label").textContent = uploads.length ? "Add more files" : "Choose files";
  clearFiles.hidden = uploads.length < 2;
  clearFiles.disabled = pending || reading;
  backToResults.disabled = pending || reading;
  startOver.hidden = !result && uploads.length === 0 && !textInput.value;
  startOver.disabled = pending || reading;
  analyze.disabled = pending || reading || (!pasted && filesReady === 0);
  cancelAnalysis.hidden = !pending;
  const message = uploads.length ? [
    `${numbers.format(filesReady)} included`,
    filesToReview ? `${numbers.format(filesToReview)} need${filesToReview === 1 ? "s" : ""} review` : "",
    filesExcluded ? `${numbers.format(filesExcluded)} excluded` : "",
    filesChecking ? `${numbers.format(filesChecking)} checking` : "",
  ].filter(Boolean).join(" · ") : "";
  if (selection.textContent !== message) selection.textContent = message;
  for (const control of filePanel.querySelectorAll(".file-list :is(button, select)")) {
    control.disabled = pending || reading;
  }
}

async function resolveUpload(upload, format) {
  if (pending || reading) return;
  const focused = document.activeElement;
  const { detected, options } = upload.inspection;
  const source = { ...upload.source };
  if (format === "auto") {
    delete source.format;
  } else if (format) {
    source.format = format;
  }
  reading = true;
  announce("Checking file…", true);
  upload.inspection = { status: "checking" };
  renderFiles();
  upload.inspection = await inspectFile(source);
  if (source.format || upload.inspection.retry) {
    upload.inspection.detected ??= detected;
    upload.inspection.options ??= options;
  }
  upload.inspection.formatOverride = source.format;
  upload.source = source;
  inputsChanged();
  reading = false;
  announce(ready(upload) ? `${upload.name} is ready.` : "");
  const keepFocus = document.activeElement === focused || document.activeElement === document.body;
  renderFiles();
  if (!keepFocus) return;
  const row = renderedUploadRows.get(upload);
  if (ready(upload) && !includedFiles.open) {
    const next = fileList.querySelector(".file-format, .format-action, .retry-file");
    (next ?? includedFiles.querySelector("summary")).focus({ preventScroll: true });
    return;
  }
  const target = row?.querySelector(".file-format, .format-action, .retry-file") ?? row;
  target?.focus({ preventScroll: true });
}

function formatName(value, label) {
  return value === "prepared" ? "JSON text entries" : label;
}

function formatPicker(upload, descriptionIds) {
  const { options, status: state, format, formatOverride } = upload.inspection;
  if (options.length === 1 && state === "choose") {
    const [option] = options;
    const label = option.value === "antigravity" ? "Confirm direct Antigravity session" : option.label;
    const button = element("button", "file-button format-action", label);
    button.type = "button";
    button.setAttribute("aria-label", `${label} for ${upload.name}`);
    button.setAttribute("aria-describedby", descriptionIds);
    button.addEventListener("click", () => void resolveUpload(upload, option.value));
    return button;
  }
  const control = element("select", "file-format");
  control.setAttribute("aria-label", `Format for ${upload.name}`);
  control.setAttribute("aria-describedby", descriptionIds);
  if (state !== "ready") {
    const placeholder = element("option", "", "Choose a format");
    placeholder.value = "";
    placeholder.disabled = true;
    control.append(placeholder);
  }
  for (const option of options) {
    const label = option.value === "text" ? "Read all text" : formatName(option.value, option.label);
    const choice = element("option", "", label);
    choice.value = option.value;
    control.append(choice);
  }
  if (formatOverride) {
    const detect = element("option", "", "Detect format again");
    detect.value = "auto";
    control.append(detect);
  }
  control.value = state === "ready" ? format : "";
  control.addEventListener("change", () => void resolveUpload(upload, control.value));
  return control;
}

function fileStatus(inspection) {
  const formats = (inspection.detected ?? []).map(({ value }) => value);
  if (inspection.status === "checking") {
    return { kind: "checking", label: "Checking", help: "Checking format and speaker fields" };
  }
  if (inspection.status === "error") {
    return { kind: "error", label: "Couldn’t read", help: `Excluded · ${fileDetail(inspection)}` };
  }
  if (inspection.status === "choose") {
    let help = "Choose Read all text to include this file";
    if (formats.includes("antigravity")) {
      help = "Confirm direct sessions only. For T3, upload a T3 message export";
    } else if (formats.includes("speaker-text")) {
      help = "Choose user messages only or include every speaker";
    } else if (formats.length > 1) {
      help = "Choose one of the matching formats to include this file";
    }
    return { kind: "review", label: "Needs review", help };
  }
  if (!inspection.kept) {
    return { kind: "error", label: "No usable text", help: "This format provided no text for the run" };
  }
  const help = inspection.format === "text"
    ? "All text, including any speaker labels or metadata"
    : inspection.format === "prepared"
      ? "Text fields and strings from the JSON file are included"
      : "Only user messages are included";
  return { kind: "ready", label: "Included", help };
}

function detectedFormatNames(inspection) {
  return (inspection.detected ?? []).map(({ value, label }) => formatName(value, label)).join(" and ");
}

function fileSearchScope(inspection) {
  if (!inspection.kept) return "No usable text";
  const skipped = inspection.skipped ? ` · ${numbers.format(inspection.skipped)} skipped` : "";
  if (inspection.format === "text") return "All text and speakers";
  if (inspection.format === "prepared") return `Text from ${count(inspection.kept, "entry", "entries")}${skipped}`;
  return `${count(inspection.kept, "user message")} only${skipped}`;
}

function changedFormat(inspection) {
  const detected = inspection.detected ?? [];
  return inspection.formatOverride && detected.length
    && (detected.length > 1 || detected[0].value !== inspection.format);
}

function fileDetail(inspection) {
  if (inspection.status === "checking") return "Checking…";
  if (inspection.status === "error") return (inspection.message || "File could not be read").replace(/\.+$/u, "");
  const detected = detectedFormatNames(inspection);
  if (inspection.status === "choose") {
    return detected ? `Detected ${detected}` : "No recognised transcript format";
  }
  const format = formatName(inspection.format, inspection.label);
  const prefix = inspection.formatOverride ? "Read as" : "Detected";
  const original = changedFormat(inspection) ? ` · Detected ${detected}` : "";
  return `${prefix} ${format}${original} · ${fileSearchScope(inspection)}`;
}

function closeFileStatusTips(except) {
  for (const tip of filePanel.querySelectorAll(".file-status-tooltip:not([hidden])")) {
    if (tip !== except) tip.hidden = true;
  }
}

function fileGlyph(path) {
  const namespace = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(namespace, "svg");
  svg.setAttribute("class", "button-icon");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const shape = document.createElementNS(namespace, "path");
  shape.setAttribute("d", path);
  svg.append(shape);
  return svg;
}

function fileStatusHelp(inspection, tooltipId) {
  const { kind, label, help } = fileStatus(inspection);
  const wrapper = element("span", "file-status-help");
  const badge = element("button", `file-status file-status-${kind}`);
  badge.type = "button";
  if (kind === "ready") badge.append(fileGlyph("m5 12 4 4L19 6"));
  badge.append(label);
  badge.setAttribute("aria-describedby", tooltipId);
  const tooltip = element("span", "file-status-tooltip", help);
  tooltip.id = tooltipId;
  tooltip.setAttribute("role", "tooltip");
  tooltip.hidden = true;
  const show = () => {
    closeFileStatusTips(tooltip);
    tooltip.hidden = false;
  };
  wrapper.addEventListener("pointerenter", (event) => {
    if (event.pointerType !== "touch") show();
  });
  wrapper.addEventListener("pointerleave", () => {
    if (document.activeElement !== badge) tooltip.hidden = true;
  });
  badge.addEventListener("focus", show);
  badge.addEventListener("blur", () => {
    if (!wrapper.matches(":hover")) tooltip.hidden = true;
  });
  badge.addEventListener("click", show);
  wrapper.append(badge, tooltip);
  return wrapper;
}

function revokeUploadFileUrl(upload) {
  if (upload.fileUrl) URL.revokeObjectURL(upload.fileUrl);
}

function clearUploadedFiles() {
  uploads.forEach(revokeUploadFileUrl);
  uploads = [];
}

function renderUploadRow(upload, index) {
  const { name, inspection } = upload;
  const row = element("li", "file-row");
  row.tabIndex = -1;
  renderedUploadRows.set(upload, row);
  const overview = element("div", "file-overview");
  const fileName = element("a", "file-name", name);
  upload.fileUrl ??= URL.createObjectURL(upload.file);
  fileName.href = upload.fileUrl;
  fileName.download = name;
  fileName.title = name;
  fileName.setAttribute("aria-label", `Download ${name}`);
  const tooltipId = `file-status-help-${index}`;
  overview.append(fileName, fileStatusHelp(inspection, tooltipId));

  const format = element("div", "file-reading");
  const scope = element("div", "file-scope");
  const interpreted = inspection.status === "ready";
  const canChoose = inspection.options?.length
    && (!interpreted || inspection.options.length > 1 || inspection.formatOverride);
  const detail = element(
    "p",
    inspection.status === "error" ? "file-detail file-error" : "file-detail",
    interpreted ? fileSearchScope(inspection) : fileDetail(inspection),
  );
  detail.id = `file-detail-${index}`;
  if (interpreted) {
    const formatLabel = inspection.formatOverride ? "Reading as" : "Detected format";
    format.append(element("p", "file-field-label", formatLabel));
    scope.append(element("p", "file-field-label", inspection.kept ? "Included in search" : "Excluded from search"));
  } else if (canChoose) {
    format.append(element("p", "file-field-label", "Choose how to read"));
    scope.append(element("p", "file-field-label", "Excluded from search"));
  }
  if (canChoose) {
    format.append(formatPicker(upload, `${detail.id} ${tooltipId}`));
  } else if (interpreted) {
    format.append(element("p", "file-selected-format", formatName(inspection.format, inspection.label)));
  }
  if (changedFormat(inspection)) {
    format.append(element("p", "file-detail", `Detected ${detectedFormatNames(inspection)}`));
  }
  if (inspection.status !== "checking") scope.append(detail);
  if (inspection.retry) {
    const retry = element("button", "file-button retry-file", "Retry");
    retry.type = "button";
    retry.setAttribute("aria-label", `Retry ${name}`);
    retry.addEventListener("click", () => void resolveUpload(upload));
    format.append(retry);
  }
  const remove = element("button", "text-button file-remove");
  remove.type = "button";
  remove.title = `Remove ${name}`;
  remove.setAttribute("aria-label", remove.title);
  remove.append(fileGlyph("M4 7h16m-10 0V4h4v3M6 7l1 13h10l1-13M10 10v7m4-7v7"));
  remove.addEventListener("click", () => {
    const sameGroup = uploads.filter((file) => ready(file) === ready(upload));
    const position = sameGroup.indexOf(upload);
    const near = sameGroup[position + 1] ?? sameGroup[position - 1];
    revokeUploadFileUrl(upload);
    uploads = uploads.filter((file) => file !== upload);
    inputsChanged();
    announce(`${name} removed.`);
    renderFiles();
    const next = near && (!ready(near) || includedFiles.open)
      ? renderedUploadRows.get(near)?.querySelector(".file-remove") : null;
    const includedSummary = includedFiles.hidden || includedFilesToggle.hidden
      ? null : includedFilesToggle;
    (next ?? includedSummary ?? fileList.querySelector(".file-remove") ?? chooseFiles).focus();
  });
  row.append(overview, format, scope, remove);
  return row;
}

function renderFiles() {
  const review = [];
  const included = [];
  for (const [index, upload] of uploads.entries()) {
    const target = ready(upload) ? included : review;
    target.push(renderUploadRow(upload, index));
  }
  fileList.replaceChildren(...review);
  includedFileList.replaceChildren(...included);
  fileAttention.hidden = review.length === 0;
  includedFiles.hidden = included.length === 0;
  const issues = uploads.filter((upload) => !ready(upload) && upload.inspection.status !== "checking").length;
  byId("file-attention-heading").textContent = issues
    ? `Needs attention (${numbers.format(issues)})`
    : `Checking ${count(review.length, "file")}`;
  byId("show-included-files").textContent = `Show ${count(included.length, "included file")}`;
  byId("hide-included-files").textContent = `Hide ${count(included.length, "included file")}`;
  const long = included.length > 5;
  includedFilesToggle.hidden = !long;
  if (!long) includedFiles.open = true;
  else if (!reading && !longIncludedList) includedFiles.open = false;
  if (!reading) longIncludedList = long;
  filePanel.hidden = uploads.length === 0;
  byId("files-heading").textContent = `Files (${numbers.format(uploads.length)})`;
  updateInputs();
}

document.addEventListener("pointerdown", (event) => {
  if (!event.target.closest?.(".file-status-help")) closeFileStatusTips();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeFileStatusTips();
});

async function postSources(path, body, stream = false, signal) {
  if (new Blob([body]).size > requestLimit) {
    throw new Error("The selected input exceeds 16 MiB. Remove a file or shorten the pasted text.");
  }
  if (browserClient) {
    const { request, cancelAnalysis: stopWorker } = await browserClient;
    signal?.throwIfAborted();
    signal?.addEventListener("abort", stopWorker, { once: true });
    try {
      return await request(path, body, showAnalysisStage);
    } finally {
      signal?.removeEventListener("abort", stopWorker);
    }
  }
  const headers = { "Content-Type": "application/json" };
  if (stream) headers.Accept = "application/x-ndjson";
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers,
      body,
      signal,
    });
  } catch {
    signal?.throwIfAborted();
    throw new Error("Couldn’t reach the app. Check that it’s running and try again.");
  }
  if (response.ok && response.headers.get("Content-Type")?.includes("application/x-ndjson")) {
    return readReport(response.body);
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The app couldn’t read the request.");
  return data;
}

async function readReport(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let fragments = [];
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw new Error("Analysis ended before the report was ready. Try again.");
      const parts = value.split("\n");
      for (const part of parts.slice(0, -1)) {
        fragments.push(part);
        const { stage, progress, report: data, error: message } = JSON.parse(fragments.join(""));
        fragments = [];
        if (message) throw new Error(message);
        if (data) return data;
        showAnalysisStage(stage, progress);
      }
      fragments.push(parts.at(-1));
    }
  } finally {
    reader.releaseLock();
  }
}

function readArchive(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",", 2)[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function readFile(file) {
  const name = file.name;
  if (databaseFile.test(name)) {
    throw new Error("Choose a T3 conversation export with author fields instead of the SQLite database.");
  }
  const archive = archiveFile.test(name);
  if (!archive && !textFile.test(name) && file.type !== "text/plain") {
    throw new Error("Choose an export in JSON, JSONL, ZIP, or ZST format, or a text file.");
  }
  const requestSize = archive ? 4 * Math.ceil(file.size / 3) : file.size;
  if (requestSize > requestLimit) throw new Error("Choose a smaller export for the 16 MiB upload limit.");
  if (archive) return { name, data: await readArchive(file) };
  try {
    const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
    return { name, text };
  } catch {
    throw new Error("Couldn’t read the file as UTF-8 text.");
  }
}

async function inspectBatch(sources) {
  try {
    return (await postSources("/api/inspect", JSON.stringify({ sources }))).sources;
  } catch (exception) {
    const message = exception.message || "The app couldn’t check this file.";
    return sources.map(() => ({ status: "error", retry: true, message }));
  }
}

async function inspectSources(sources) {
  const inspections = [];
  let batch = [];
  let bytes = 0;
  for (const source of sources) {
    // A text character may need a six-byte JSON escape. Archive data is already base64.
    const size = (source.data?.length ?? source.text.length * 6) + source.name.length * 6 + 128;
    if (batch.length && bytes + size > requestLimit) {
      inspections.push(...await inspectBatch(batch));
      batch = [];
      bytes = 0;
    }
    batch.push(source);
    bytes += size;
  }
  if (batch.length) inspections.push(...await inspectBatch(batch));
  return inspections;
}

async function inspectFile(source) {
  const [inspection] = await inspectSources([source]);
  return inspection;
}

async function addFiles(selected) {
  if (selected.length === 0 || pending || reading) return;
  reading = true;
  showError();
  const batch = selected.map((file) => ({ name: file.name, file, inspection: { status: "checking" } }));
  const readable = [];
  let duplicates = 0;
  uploads.push(...batch);
  announce(`Checking ${count(batch.length, "file")}…`, true);
  renderFiles();
  for (const [index, file] of selected.entries()) {
    const upload = batch[index];
    try {
      const source = await readFile(file);
      if (uploads.some(({ source: other }) => other?.name === source.name && other.text === source.text && other.data === source.data)) {
        duplicates += 1;
        revokeUploadFileUrl(upload);
        uploads = uploads.filter((row) => row !== upload);
      } else {
        upload.source = source;
        readable.push(upload);
      }
    } catch (exception) {
      upload.inspection = { status: "error", message: exception.message };
    }
  }
  try {
    if (readable.length) {
      const inspections = await inspectSources(readable.map(({ source }) => source));
      for (const [index, upload] of readable.entries()) upload.inspection = inspections[index];
    }
    if (duplicates < batch.length) inputsChanged();
    if (duplicates) {
      announce(`Skipped ${count(duplicates, "duplicate file")}.`, true);
    } else {
      announce(`${count(uploads.filter(ready).length, "file")} ready.`);
    }
  } finally {
    reading = false;
    renderFiles();
  }
}

function hasFiles(event) {
  return Array.from(event.dataTransfer?.types ?? []).includes("Files");
}

function clearFileDrag() {
  fileDragDepth = 0;
  document.body.classList.remove("is-dragging");
}

sample.addEventListener("click", () => {
  if (textInput.value.trim() || uploads.length || pending || reading) return;
  void runAnalysis([{ name: "Sample", text: sampleText, format: "text" }], true);
});

textInput.addEventListener("input", () => {
  showError();
  inputsChanged();
  updateInputs();
});

clearFiles.addEventListener("click", () => {
  inputsChanged();
  clearUploadedFiles();
  announce("Files removed.");
  renderFiles();
  chooseFiles.focus();
});

chooseFiles.addEventListener("click", () => files.click());
files.addEventListener("change", () => {
  const selection = Array.from(files.files);
  files.value = "";
  void addFiles(selection);
});

function setDisclosure(toggle, panel, open) {
  panel.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
}

for (const [toggle, panel] of [[fileHelpToggle, fileHelpContent], [methodToggle, methodHelp]]) {
  toggle.addEventListener("click", () => setDisclosure(toggle, panel, panel.hidden));
  toggle.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) setDisclosure(toggle, panel, false);
  });
}

window.addEventListener("dragenter", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  if (pending || reading) return;
  fileDragDepth += 1;
  document.body.classList.add("is-dragging");
});
window.addEventListener("dragleave", () => {
  fileDragDepth = Math.max(0, fileDragDepth - 1);
  if (fileDragDepth === 0) clearFileDrag();
});
window.addEventListener("dragover", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = pending || reading ? "none" : "copy";
});
window.addEventListener("drop", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  clearFileDrag();
  const dropped = Array.from(event.dataTransfer.files);
  if (pending || reading || dropped.length === 0) return;
  if (!report.hidden) showInputs();
  void addFiles(dropped);
});
window.addEventListener("dragend", clearFileDrag);

function quoteExcerpt(tag, example) {
  const quote = element(tag);
  const text = tag === "blockquote" ? element("q") : quote;
  text.append(example.before, element("mark", "", example.match), example.after);
  if (text !== quote) quote.append(text);
  return quote;
}

async function loadMatchingParameters() {
  try {
    const response = await (browserClient
      ? browserClient.then(({ fetchSettings }) => fetchSettings())
      : fetch("/api/settings"));
    if (!response.ok) return;
    const settings = await response.json();
    byId("method-wording").textContent = `At least ${count(settings.phrase_min_occurrences, "non-overlapping occurrence")} across all included text. These can be in the same file.`;
    const percent = (share) => `${Math.round(share * 100)}%`;
    byId("method-pairs").textContent = `The pair needs two distinct contexts with words on both sides. It must account for at least ${percent(settings.bigram_rarer_word_share)} of uses of the rarer word and ${percent(settings.bigram_commoner_word_share)} of uses of the other word.`;
    byId("method-rare-pairs").textContent = `A pair can also qualify at ${percent(settings.bigram_rare_word_share)} of uses of the rarer word. It still needs different surrounding words, and fewer than half its uses can stand alone.`;
    byId("method-passages").textContent = `Cosine similarity compares the direction of two vectors. Passages need a score of ${settings.similarity_threshold.toFixed(2)} or higher, where 1 means the vectors point in the same direction. Related passages can score highly even if they disagree.`;
    byId("method-typos").textContent = `Up to ${count(settings.typo_edits, "edit")} per word. Add, remove or replace a letter, or swap two adjacent letters.`;
    byId("method-windows").textContent = `Candidates come from sentences or lines and need at least ${count(settings.passage_min_words, "word")}, including ${count(settings.passage_min_content_words, "distinct content word")}. Excerpts run up to ${count(settings.passage_words, "word")}. Longer units use windows with ${count(settings.passage_overlap_words, "word")} of overlap.`;
    byId("method-model").textContent = `${settings.passage_model} averages the token embeddings within each passage and normalizes the resulting 384-dimensional vector.`;
    byId("method-quotes").textContent = `Up to ${count(settings.example_limit, "excerpt")} per result, with links to the source context.`;
  } catch {
    // Keep the static method visible if settings are unavailable.
  }
}

void loadMatchingParameters();

const sourceDialog = byId("source-dialog");
const sourceDialogLocation = byId("source-dialog-location");
const sourceDialogStatus = byId("source-dialog-status");
const sourceDialogExcerpt = byId("source-dialog-excerpt");
let sourceRequest;

byId("source-dialog-close").addEventListener("click", () => sourceDialog.close());
sourceDialog.addEventListener("close", () => {
  sourceRequest = undefined;
  sourceDialogLocation.textContent = "";
  sourceDialogStatus.textContent = "";
  sourceDialogExcerpt.replaceChildren();
});

function renderSourceExcerpt(example) {
  sourceDialogLocation.textContent = example.label;
  sourceDialogExcerpt.replaceChildren(quoteExcerpt("span", example));
  sourceDialogExcerpt.querySelector("mark").scrollIntoView({ block: "nearest" });
}

async function showSourceExcerpt(example) {
  const source = result.runSources?.[example.source_id];
  const request = Symbol();
  sourceRequest = request;
  sourceDialogStatus.textContent = source ? "Loading more context…" : "";
  sourceDialog.showModal();
  renderSourceExcerpt(example);
  if (!source) return;

  const { record_index, start, end } = example;
  const requestBody = { sources: [source], reference: { record_index, start, end } };
  try {
    const excerpt = await postSources("/api/source", JSON.stringify(requestBody));
    if (sourceRequest !== request || !sourceDialog.open) return;
    renderSourceExcerpt(excerpt);
    sourceDialogStatus.textContent = "";
  } catch {
    if (sourceRequest === request && sourceDialog.open) {
      sourceDialogStatus.textContent = "Showing the report excerpt. More context is unavailable.";
    }
  }
}

function sourceCitation(example) {
  const cite = element("cite");
  const link = element("a", "source-citation", example.label);
  link.href = Number.isInteger(example.source_id) ? `#run-input-${example.source_id}` : "#source-dialog";
  link.setAttribute("aria-haspopup", "dialog");
  link.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    void showSourceExcerpt(example);
  });
  cite.append(link);
  return cite;
}

function evidence(record, previewIndex) {
  const content = element("div", "evidence");
  const examples = element("ul", "examples");
  for (const [index, example] of record.examples.entries()) {
    if (index === previewIndex) continue;
    const item = element("li");
    item.append(quoteExcerpt("blockquote", example), sourceCitation(example));
    examples.append(item);
  }
  if (examples.childElementCount) {
    content.append(element("p", "evidence-title", "Additional quotes"), examples);
  }
  if (record.examples.length < record.count) {
    const shown = `${numbers.format(record.examples.length)} of ${count(record.count, "occurrence")} shown`;
    content.append(element("p", "evidence-heading", shown));
  }
  const shown = new Set(record.examples.map(({ match }) => match.trim().replace(/\s+/gu, " ")));
  const extra = record.variants.filter((wording) => !shown.has(wording));
  if (extra.length) {
    const wordings = element("details", "other-wordings");
    const variants = element("ul", "variants");
    for (const wording of extra) variants.append(element("li", "", wording));
    wordings.append(element("summary", "", `Other wordings (${numbers.format(extra.length)})`), variants);
    content.append(wordings);
  }
  return content;
}

function match(record) {
  const [preview] = record.examples;
  const details = element("details", "match");
  const summary = element("summary");
  const sources = result.sources > 1 ? ` · ${count(record.source_count, "input")}` : "";
  const title = record.label.replace(/^\s*(?:[-+*]|#{1,6}|>)\s+/u, "");
  const action = element("span", "match-action");
  action.append(
    element("span", "show-examples", "More examples"),
    element("span", "hide-examples", "Hide examples"),
  );
  summary.append(
    element("span", "match-title", title),
    element("span", "match-count", `${count(record.count, "occurrence")}${sources}`),
    action,
  );
  if (preview) {
    const excerpt = element("span", "preview");
    excerpt.append(quoteExcerpt("q", preview), sourceCitation(preview));
    summary.append(excerpt);
  }
  details.append(summary);
  details.addEventListener("toggle", () => {
    if (details.open && details.childElementCount === 1) details.append(evidence(record, 0));
  });
  return details;
}

function passageQuote(example) {
  const quote = element("div", "passage-quote");
  quote.append(element("q", "", example.match.trim()), sourceCitation(example));
  return quote;
}

function passageMatch(record) {
  const group = element("article", "passage-match");
  const countLabel = count(record.count, "passage");
  const inputs = result.sources > 1 ? ` · ${count(record.source_count, "input")}` : "";
  const comparison = element("div", "passage-pair");
  comparison.append(...record.examples.slice(0, 2).map(passageQuote));
  group.append(element("h2", "passage-count", `${countLabel}${inputs}`), comparison);

  if (record.examples.length > 2) {
    const more = element("details", "passage-more");
    const examples = element("div", "passage-pair");
    const additional = record.examples.slice(2);
    more.append(element("summary", "", `${count(additional.length, "more passage")}`));
    more.addEventListener("toggle", () => {
      if (more.open && !examples.childElementCount) {
        examples.append(...additional.map(passageQuote));
        more.append(examples);
      }
    });
    group.append(more);
  }
  if (record.examples.length < record.count) {
    group.append(element("p", "passage-shown", `${numbers.format(record.examples.length)} of ${countLabel} shown`));
  }
  return group;
}

function moreMatches(focusFirst = false) {
  const start = matches.childElementCount;
  const render = views.find((radio) => radio.checked).value === "ideas" ? passageMatch : match;
  const next = filtered.slice(start, start + pageSize).map(render);
  matches.append(...next);
  const shown = matches.childElementCount;
  const remaining = filtered.length - shown;
  more.hidden = remaining === 0;
  more.textContent = `Show ${numbers.format(Math.min(pageSize, remaining))} more`;
  const message = filtered.length
    ? remaining ? `Showing ${numbers.format(shown)} of ${count(filtered.length, "match", "matches")}`
      : count(filtered.length, "match", "matches")
    : byId("empty").textContent;
  if (resultCount.textContent !== message) resultCount.textContent = message;
  if (focusFirst) next[0]?.querySelector("summary, a")?.focus();
}

function normalize(text) {
  return text.normalize("NFKC").toLocaleLowerCase();
}

function matchesQuery(row, query) {
  if (!searchText.has(row)) searchText.set(row, [row.label, ...row.variants].map(normalize));
  return searchText.get(row).some((wording) => wording.includes(query));
}

function renderView() {
  if (!result) return;
  const view = views.find((radio) => radio.checked).value;
  const query = normalize(filter.value.trim());
  for (const { value } of views) {
    const rows = query
      ? result[value].filter((row) => matchesQuery(row, query))
      : result[value];
    byId(`${value}-count`).textContent = `(${numbers.format(rows.length)})`;
    if (value === view) filtered = rows;
  }
  const empty = byId("empty");
  empty.hidden = filtered.length > 0;
  const absence = query
    ? `No ${viewNames[view].toLowerCase()} match your filter`
    : `No ${viewNames[view].toLowerCase()} found`;
  empty.textContent = `${absence}.`;
  matches.replaceChildren();
  moreMatches();
}

function revokeRunFileUrls() {
  for (const url of runFileUrls) URL.revokeObjectURL(url);
  runFileUrls.clear();
}

function runInput(name, details, sourceId, file) {
  const item = element("li", "run-input");
  const title = element("strong", "run-input-name");
  if (file) {
    const link = element("a", "run-file-link", name);
    const url = URL.createObjectURL(file);
    runFileUrls.add(url);
    link.href = url;
    link.download = file.name;
    link.setAttribute("aria-label", `Download ${name}`);
    title.append(link);
  } else {
    title.textContent = name;
  }
  item.append(title, element("p", "run-input-detail", details));
  if (sourceId !== undefined) item.id = `run-input-${sourceId}`;
  return item;
}

function renderRunDetails(data, sources) {
  revokeRunFileUrls();
  const submitted = new Map(sources.map((source, id) => [source, id]));
  const uploaded = result.isSample ? [] : uploads;
  const uploadedSources = new Set(uploaded.map(({ source }) => source));
  const included = sources.flatMap((source, id) => (
    uploadedSources.has(source) ? [] : [
      runInput(result.isSample ? "Built-in example" : source.name, "All text included", id),
    ]
  ));
  const excluded = [];
  for (const { file, name, source, inspection } of uploaded) {
    const id = submitted.get(source);
    const detail = fileDetail(inspection);
    if (id === undefined) {
      const reason = inspection.status === "choose" ? `Format not confirmed · ${detail}` : detail;
      excluded.push(runInput(name, reason, undefined, file));
    } else {
      included.push(runInput(name, detail, id, file));
    }
  }
  byId("run-excluded").hidden = excluded.length === 0;
  byId("run-excluded-heading").textContent = `Excluded files (${numbers.format(excluded.length)})`;
  byId("report-excluded-list").replaceChildren(...excluded);
  byId("run-included").open = included.length <= 4;
  byId("run-included-count").textContent = `Included inputs (${numbers.format(included.length)})`;
  byId("report-source-list").replaceChildren(...included);
  byId("run-input-word-count").textContent = numbers.format(data.words_analyzed);
  byId("run-phrase-count").textContent = numbers.format(result.phrases.length);
  byId("run-word-count").textContent = numbers.format(result.words.length);
  byId("run-idea-count").textContent = numbers.format(result.ideas.length);
  byId("passage-comparisons").textContent = numbers.format(data.passages_compared);
  runDetails.open = false;
}

function showInputs() {
  report.hidden = true;
  form.hidden = false;
  editSources.hidden = true;
  backToResults.hidden = !result;
  window.scrollTo(0, 0);
  byId("sources-heading").focus({ preventScroll: true });
}

function showResults() {
  form.hidden = true;
  report.hidden = false;
  editSources.hidden = false;
  backToResults.hidden = true;
  updateReportNote();
  window.scrollTo(0, 0);
  reportHeading.focus({ preventScroll: true });
}

function renderReport(data, sources, isSample) {
  const phrases = [];
  const words = [];
  for (const record of data.phrases) {
    (/\s/u.test(record.label.trim()) ? phrases : words).push(record);
  }
  result = {
    isSample,
    sources: data.sources,
    phrases,
    words,
    ideas: data.ideas,
    runSources: sources.map((source) => ({ ...source })),
  };
  for (const { value } of views) {
    const total = numbers.format(result[value].length);
    byId(`${value}-count`).style.minInlineSize = `${total.length + 1}ch`;
  }
  reportVersion = inputVersion;
  filter.value = "";
  const firstView = views.find(({ value }) => result[value].length) ?? views[0];
  firstView.checked = true;
  reportHeading.textContent = isSample ? "Sample results" : "Repeated text";
  renderRunDetails(data, sources);
  showResults();
  renderView();
}

filter.addEventListener("input", renderView);
cancelAnalysis.addEventListener("click", () => analysisController?.abort());
editSources.addEventListener("click", showInputs);
backToResults.addEventListener("click", showResults);
for (const view of views) view.addEventListener("change", renderView);
more.addEventListener("click", () => moreMatches(true));
startOver.addEventListener("click", () => {
  clearUploadedFiles();
  result = undefined;
  filtered = [];
  inputVersion = 0;
  reportVersion = 0;
  form.reset();
  filter.value = "";
  views[0].checked = true;
  resultCount.textContent = "";
  reportNote.textContent = "";
  reportNote.hidden = true;
  matches.replaceChildren();
  more.hidden = true;
  revokeRunFileUrls();
  byId("report-source-list").replaceChildren();
  byId("report-excluded-list").replaceChildren();
  runDetails.open = false;
  setDisclosure(fileHelpToggle, fileHelpContent, false);
  setDisclosure(methodToggle, methodHelp, false);
  clearFileDrag();
  showError();
  announce("Ready to start over.");
  showInputs();
  renderFiles();
});

async function runAnalysis(sources, isSample = false) {
  const trigger = isSample ? sample : analyze;
  const controller = new AbortController();
  analysisController = controller;
  pending = true;
  showError();
  updateInputs();
  updateReportNote();
  showAnalysisStage("reading");
  try {
    const data = await postSources("/api/analyze", JSON.stringify({ sources }), true, controller.signal);
    controller.signal.throwIfAborted();
    renderReport(data, sources, isSample);
  } catch (exception) {
    if (!controller.signal.aborted) {
      showError(exception.message || "The app couldn’t complete the analysis. Check that it’s running and try again.");
    }
  } finally {
    const cancelled = controller.signal.aborted;
    announce(cancelled ? "Analysis cancelled." : "", cancelled);
    analysisProgress.hidden = true;
    analysisController = undefined;
    pending = false;
    updateInputs();
    updateReportNote();
    if (!form.hidden && (cancelled || document.activeElement === document.body)) trigger.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (analyze.disabled) return;
  const sources = selectedSources();
  if (sources.length) void runAnalysis(sources);
});

updateInputs();
