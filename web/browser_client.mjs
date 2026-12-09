// The browser edition sends inputs only to its own worker.
let worker;
let nextId = 0;
const pending = new Map();

function stopWorker(instance, error) {
  if (worker !== instance) return;
  worker = undefined;
  instance.terminate();
  for (const { reject } of pending.values()) reject(error);
  pending.clear();
}

function launchWorker() {
  const instance = new Worker(new URL("./browser_worker.mjs", import.meta.url), { type: "module" });
  instance.addEventListener("message", ({ data }) => {
    if (worker !== instance) return;
    const { id, stage, progress, result, error } = data;
    const request = pending.get(id);
    if (!request) return;
    if (stage) {
      request.onStage(stage, progress);
      return;
    }
    pending.delete(id);
    if (error) request.reject(new Error(error));
    else request.resolve(result);
  });
  const stop = () => stopWorker(instance, new Error("Browser analysis stopped. Try again."));
  instance.addEventListener("error", stop);
  instance.addEventListener("messageerror", stop);
  return instance;
}

export function request(path, body, onStage = () => {}) {
  worker ??= launchWorker();
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { path, resolve, reject, onStage });
    try {
      worker.postMessage({ id, path, body });
    } catch (error) {
      pending.delete(id);
      reject(error);
    }
  });
}

export function cancelAnalysis() {
  if (!worker || !Array.from(pending.values()).some(({ path }) => path === "/api/analyze")) return;
  stopWorker(worker, new DOMException("Analysis cancelled.", "AbortError"));
}

export function fetchSettings() {
  return fetch(new URL("./settings.json", import.meta.url));
}
