import assert from "node:assert/strict";
import { test } from "node:test";
import { request } from "./browser_client.mjs";

test("transcript data goes to a browser worker and analysis handles progress and failures", async (t) => {
  let instance;
  class WorkerDouble extends EventTarget {
    constructor(url, options) {
      super();
      assert.equal(url.pathname.split("/").at(-1), "browser_worker.mjs");
      assert.equal(options.type, "module");
      instance = this;
    }
    postMessage(payload) {
      this.payload = payload;
    }
    terminate() {}
  }
  t.mock.method(globalThis, "fetch", () => assert.fail("Transcript data reached fetch"));
  globalThis.Worker = WorkerDouble;
  t.after(() => { delete globalThis.Worker; });
  const stages = [];
  const text = '{"sources":[{"name":"test.txt","text":"A private transcript."}]}';
  const result = request("/api/analyze", text, (stage) => stages.push(stage));
  const { id } = instance.payload;
  assert.deepEqual(instance.payload, { id, path: "/api/analyze", body: text });
  instance.dispatchEvent(new MessageEvent("message", { data: { id, stage: "phrases" } }));
  instance.dispatchEvent(new MessageEvent("message", { data: { id, result: { words_analyzed: 3 } } }));
  assert.deepEqual(await result, { words_analyzed: 3 });
  assert.deepEqual(stages, ["phrases"]);

  const rejected = request("/api/inspect", text);
  instance.dispatchEvent(new Event("error"));
  await assert.rejects(rejected, /Browser analysis stopped/u);
});
