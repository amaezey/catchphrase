// The browser edition sends inputs only to its own worker.
let worker;
let nextId = 0;
const pending = new Map();

function launchWorker() {
  const instance = new Worker(new URL("./browser_worker.mjs", import.meta.url), { type: "module" });
  instance.addEventListener("message", ({ data }) => {
    const { id, stage, result, error } = data;
    const request = pending.get(id);
    if (!request) return;
    if (stage) {
      request.onStage(stage);
      return;
    }
    pending.delete(id);
    if (error) request.reject(new Error(error));
    else request.resolve(result);
  });
  const stop = () => {
    instance.terminate();
    worker = undefined;
    for (const { reject } of pending.values()) {
      reject(new Error("Browser analysis stopped. Reload the page and try again."));
    }
    pending.clear();
  };
  instance.addEventListener("error", stop);
  instance.addEventListener("messageerror", stop);
  return instance;
}

export function request(path, body, onStage = () => {}) {
  worker ??= launchWorker();
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject, onStage });
    try {
      worker.postMessage({ id, path, body });
    } catch (error) {
      pending.delete(id);
      reject(error);
    }
  });
}

export function fetchSettings() {
  return fetch(new URL("./settings.json", import.meta.url));
}
