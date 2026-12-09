import { Tokenizer } from "@huggingface/tokenizers";
import { env, InferenceSession, Tensor } from "onnxruntime-web/wasm";

// The same FP32 MiniLM artifact and WordPiece tokenizer used by FastEmbed.
const modelBase = "https://huggingface.co/Qdrant/all-MiniLM-L6-v2-onnx/resolve/d13954661f83248295ba75c1ed411eef3b7b936e/";
const assetHashes = {
  "model.onnx": "bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5",
  "tokenizer.json": "851ca67100d372ca3ae031a6abd168f53489eebfd7d89523f35c5c9b4d372c3c",
  "tokenizer_config.json": "abda01c8c14c5151ae498aceb30db406d6b91242c394fd88d3b6fd5a63a101e6",
};
const batchSize = 16;
const modelTimeoutMs = 120_000;
const progressIntervalMs = 500;

let model;

async function verifiedAsset(name, signal) {
  const response = await fetch(new URL(name, modelBase), {
    credentials: "omit",
    referrerPolicy: "no-referrer",
    signal,
  });
  if (!response.ok) throw new Error(`Could not download ${name} for passage matching.`);
  const bytes = await response.arrayBuffer();
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const hash = Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
  if (hash !== assetHashes[name]) throw new Error(`Could not verify ${name} for passage matching.`);
  return bytes;
}

async function loadModel(reportStage) {
  // A dedicated worker already keeps inference off the page thread.
  env.wasm.numThreads = 1;
  env.wasm.proxy = false;
  env.wasm.initTimeout = modelTimeoutMs;
  env.wasm.wasmPaths = new URL("./inference/", import.meta.url).href;

  reportStage("model");
  const downloads = new AbortController();
  const timeout = setTimeout(() => {
    downloads.abort(new Error("The passage model download timed out. Try again."));
  }, modelTimeoutMs);
  let weights, vocabulary, config;
  try {
    [weights, vocabulary, config] = await Promise.all([
      verifiedAsset("model.onnx", downloads.signal),
      verifiedAsset("tokenizer.json", downloads.signal),
      verifiedAsset("tokenizer_config.json", downloads.signal),
    ]);
  } catch (error) {
    if (downloads.signal.aborted) throw downloads.signal.reason;
    throw error;
  } finally {
    clearTimeout(timeout);
    downloads.abort();
  }
  reportStage("model-init");
  const decoder = new TextDecoder();
  const definition = JSON.parse(decoder.decode(vocabulary));
  const tokenizer = new Tokenizer(definition, JSON.parse(decoder.decode(config)));
  const session = await InferenceSession.create(new Uint8Array(weights), { executionProviders: ["wasm"] });
  return { tokenizer, session, tokenLimit: definition.truncation.max_length };
}

function passageTokens(texts, { tokenizer, tokenLimit }) {
  return texts.map((text, index) => {
    const { ids } = tokenizer.encode(text, { add_special_tokens: true });
    // Truncate from the right while retaining the closing [SEP] token.
    const tokens = ids.length > tokenLimit ? [...ids.slice(0, tokenLimit - 1), ids.at(-1)] : ids;
    return { index, tokens };
  }).sort((left, right) => left.tokens.length - right.tokens.length);
}

async function embedBatch(tokens, { tokenizer, session }) {
  const lengths = tokens.map((sequence) => sequence.length);
  const width = Math.max(...lengths);
  const shape = [tokens.length, width];
  const ids = new BigInt64Array(tokens.length * width);
  const mask = new BigInt64Array(ids.length);
  ids.fill(BigInt(tokenizer.token_to_id("[PAD]")));
  for (const [index, sequence] of tokens.entries()) {
    const start = index * width;
    ids.set(sequence.map(BigInt), start);
    mask.fill(1n, start, start + sequence.length);
  }
  const feeds = {
    input_ids: new Tensor("int64", ids, shape),
    attention_mask: new Tensor("int64", mask, shape),
  };
  if (session.inputNames.includes("token_type_ids")) {
    feeds.token_type_ids = new Tensor("int64", new BigInt64Array(ids.length), shape);
  }
  const [outputName] = session.outputNames;
  const { [outputName]: output } = await session.run(feeds, [outputName]);
  const [, , dimensions] = output.dims;
  try {
    return lengths.map((length, row) => {
      const pooled = new Float64Array(dimensions);
      for (let position = 0; position < length; position += 1) {
        const start = (row * width + position) * dimensions;
        for (let dimension = 0; dimension < dimensions; dimension += 1) {
          pooled[dimension] += output.data[start + dimension];
        }
      }
      // The common mean divisor cancels out when normalizing a pooled vector.
      const norm = Math.hypot(...pooled);
      return Array.from(pooled, (value) => Math.fround(value / norm));
    });
  } finally {
    output.dispose();
  }
}

export async function embedPassages(texts, reportStage = () => {}) {
  if (!texts.length) return [];
  model ??= loadModel(reportStage).catch((error) => {
    model = undefined;
    throw error;
  });
  const loaded = await model;
  const total = texts.length;
  reportStage("embedding", { completed: 0, total });
  let lastProgress = performance.now();
  // Similar lengths avoid padding shorter passages to the longest one in each batch.
  const ordered = passageTokens(texts, loaded);
  const vectors = [];
  for (let start = 0; start < total; start += batchSize) {
    const batch = ordered.slice(start, start + batchSize);
    const embedded = await embedBatch(batch.map(({ tokens }) => tokens), loaded);
    for (const [index, passage] of batch.entries()) vectors[passage.index] = embedded[index];
    const completed = start + batch.length;
    const now = performance.now();
    if (completed === total || now - lastProgress >= progressIntervalMs) {
      reportStage("embedding", { completed, total });
      lastProgress = now;
    }
  }
  return vectors;
}
