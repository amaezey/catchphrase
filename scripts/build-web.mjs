import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFile, cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const root = resolve(import.meta.dirname, "..");
const output = join(root, "dist/web");
const downloads = join(root, "dist/downloads");
const pyodide = dirname(fileURLToPath(import.meta.resolve("pyodide")));
const ort = join(root, "node_modules/onnxruntime-web/dist");
const packageIndex = "https://cdn.jsdelivr.net/pyodide/v0.28.3/full/";
const stemmerUrl = "https://files.pythonhosted.org/packages/c8/78/3565d011c61f5a43488987ee32b6f3f656e7f107ac2782dd57bdd7d91d9a/snowballstemmer-3.0.1-py3-none-any.whl";
const stemmerHash = "6cd7b3897da8d6c9ffb968a6781fa6532dce9c3618a4b127d920dab764a19064";

function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

async function bundleWheel(url, hash) {
  const name = new URL(url).pathname.split("/").at(-1);
  const cache = join(downloads, name);
  let bytes = await readFile(cache).catch(() => null);
  if (!bytes || sha256(bytes) !== hash) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`Could not download ${name} (${response.status}).`);
    bytes = Buffer.from(await response.arrayBuffer());
    if (sha256(bytes) !== hash) throw new Error(`Could not verify ${name}.`);
    await writeFile(cache, bytes);
  }
  await copyFile(cache, join(output, "runtime", name));
}

await Promise.all(
  ["runtime", "python", "vendor", "inference"].map((directory) =>
    mkdir(join(output, directory), { recursive: true })),
);
await mkdir(downloads, { recursive: true });

const html = (await readFile(join(root, "app.html"), "utf8"))
  .replace('<html lang="en">', '<html lang="en" data-processing="browser">')
  .replace('<footer class="app-footer" hidden>', '<footer class="app-footer">')
  .replace(/(href|src)="\/(app\.(?:css|js)|vendor\/[^"]+)"/gu, '$1="./$2"')
  .replace("Stays on your device.", "Stays in your browser.")
  .replace("Files and pasted text stay on your device.", "Analysis runs in your browser. Files and pasted text stay on your device.");
await writeFile(join(output, "app.html"), html);

const requirements = execFileSync("uv", ["export", "--locked", "--script", "recurring_text.py", "--no-header"], { cwd: root });
const settings = execFileSync(
  "uv",
  ["run", "--with-requirements", "-", "python", "-c",
    "import json; from report import matching_settings; print(json.dumps(matching_settings()))"],
  { cwd: root, input: requirements },
);
await writeFile(join(output, "settings.json"), settings);

const lock = JSON.parse(await readFile(join(pyodide, "pyodide-lock.json"), "utf8"));
const staticFiles = [
  ...["app.css", "app.js", "browser_client.mjs", "browser_worker.mjs", "vendor/pico-2.1.1.min.css", "vendor/LICENSE.pico"]
    .map((name) => [join(root, name), name]),
  ...["browser_runtime.py", "families.py", "lexical.py", "recurring_text.py", "report.py", "semantic.py", "transcript_import.py"]
    .map((name) => [join(root, name), `python/${name}`]),
  ...["pyodide.mjs", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
    .map((name) => [join(pyodide, name), `runtime/${name}`]),
  ...["ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"]
    .map((name) => [join(ort, name), `inference/${name}`]),
];

await Promise.all([
  ...staticFiles.map(([source, destination]) => copyFile(source, join(output, destination))),
  cp(join(root, "licenses"), join(output, "licenses"), { recursive: true }),
  ...["numpy", "zstandard", "cffi", "pycparser"].map((name) => {
    const entry = lock.packages[name];
    return bundleWheel(new URL(entry.file_name, packageIndex), entry.sha256);
  }),
  bundleWheel(stemmerUrl, stemmerHash),
  build({
    entryPoints: [join(root, "browser_model.mjs")],
    outfile: join(output, "browser_model.mjs"),
    bundle: true,
    minify: true,
    legalComments: "eof",
    format: "esm",
    platform: "browser",
    target: "es2022",
  }),
]);

console.log(`Browser build written to ${output}`);
