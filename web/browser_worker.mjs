import { embedPassages } from "./browser_model.mjs";

const runtime = new URL("./runtime/", import.meta.url);
const modules = [
  "__init__.py", "browser_runtime.py", "families.py", "lexical.py",
  "report.py", "semantic.py", "text.py", "transcript_import.py",
];
let engine;
let queue = Promise.resolve();

async function readAsset(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Couldn’t load the browser analysis tools. Try again.");
  return response.arrayBuffer();
}

async function loadEngine() {
  const { loadPyodide } = await import(new URL("pyodide.mjs", runtime).href);
  const python = await loadPyodide({ indexURL: runtime.href });
  const wheel = new URL("snowballstemmer-3.0.1-py3-none-any.whl", runtime);
  python.FS.mkdir("/catchphrase");
  python.FS.mkdir("/catchphrase/catchphrase");
  await Promise.all([
    python.loadPackage(["numpy", "zstandard"]),
    readAsset(wheel).then((bytes) => python.unpackArchive(bytes, "zip", { extractDir: "/catchphrase" })),
    ...modules.map(async (name) => {
      const bytes = await readAsset(new URL(`./python/${name}`, import.meta.url));
      python.FS.writeFile(`/catchphrase/catchphrase/${name}`, new Uint8Array(bytes));
    }),
  ]);
  python.runPython("import sys\nsys.path.insert(0, '/catchphrase')");
  return python.pyimport("catchphrase.browser_runtime");
}

async function handle({ id, path, body }) {
  const stage = (value, progress) => self.postMessage({ id, stage: value, progress });
  try {
    if (!engine && path === "/api/analyze") stage("loading");
    engine ??= loadEngine().catch((error) => {
      engine = undefined;
      throw error;
    });
    const api = await engine;
    let payload;
    switch (path) {
      case "/api/inspect":
        payload = api.inspect(body);
        break;
      case "/api/source":
        payload = api.excerpt(body);
        break;
      case "/api/analyze": {
        stage("reading");
        const analysis = api.Analysis(body);
        try {
          stage("phrases");
          analysis.find_phrases();
          stage("passages");
          const texts = JSON.parse(analysis.prepare_passages());
          const vectors = await embedPassages(texts, stage);
          stage("scoring");
          payload = analysis.finish(JSON.stringify(vectors));
        } finally {
          analysis.destroy();
        }
        break;
      }
      default:
        throw new Error("The browser couldn’t recognise that analysis request.");
    }
    self.postMessage({ id, result: JSON.parse(payload) });
  } catch (error) {
    const line = error.message?.trim().split("\n").at(-1) || "Browser analysis stopped. Try again.";
    self.postMessage({ id, error: line.replace(/^(?:ValueError|TypeError): /u, "") });
  }
}

self.addEventListener("message", ({ data }) => {
  queue = queue.then(() => handle(data));
});
