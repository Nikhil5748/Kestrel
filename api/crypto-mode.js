const MODE_PATH = "docs/data/crypto_mode.json";
const MODE_URL = `https://api.github.com/repos/Nikhil5748/Kestrel/contents/${MODE_PATH}`;
const DISPATCH_URL =
  "https://api.github.com/repos/Nikhil5748/Kestrel/actions/workflows/crypto.yml/dispatches";
const MODES = new Set(["btc3", "aggressive"]);

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}

function githubHeaders(accept) {
  const headers = {
    Accept: accept,
    "User-Agent": "Kestrel crypto mode",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

function parseMode(payload) {
  const mode = MODES.has(payload?.mode) ? payload.mode : "btc3";
  return { mode, updated_at: payload?.updated_at || null };
}

async function readMode() {
  const response = await fetch(`${MODE_URL}?ref=main&ts=${Date.now()}`, {
    headers: githubHeaders("application/vnd.github.raw"),
    cache: "no-store",
  });
  if (response.status === 404) return { mode: "btc3" };
  if (!response.ok) throw new Error(`GitHub returned ${response.status}`);
  return parseMode(await response.json());
}

async function readBody(req) {
  if (req.body && typeof req.body === "object") return req.body;
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const text = Buffer.concat(chunks).toString("utf8").trim();
  return text ? JSON.parse(text) : {};
}

async function currentFile() {
  const response = await fetch(`${MODE_URL}?ref=main&ts=${Date.now()}`, {
    headers: githubHeaders("application/vnd.github+json"),
    cache: "no-store",
  });
  if (response.status === 404) return { sha: null };
  if (!response.ok) throw new Error(`GitHub returned ${response.status}`);
  return response.json();
}

async function writeMode(mode) {
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  if (!token) throw new Error("The crypto rule switch is not configured.");
  const updated_at = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  const content = `${JSON.stringify({ mode, updated_at }, null, 2)}\n`;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const current = await currentFile();
    const body = {
      message: "Save the crypto rule",
      content: Buffer.from(content, "utf8").toString("base64"),
      branch: "main",
    };
    if (current.sha) body.sha = current.sha;
    const response = await fetch(MODE_URL, {
      method: "PUT",
      headers: {
        ...githubHeaders("application/vnd.github+json"),
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    });
    if (response.ok) return { mode, updated_at };
    if (response.status !== 409 && response.status !== 422) {
      throw new Error(`GitHub did not save the rule (HTTP ${response.status}).`);
    }
  }
  throw new Error("GitHub did not save the rule.");
}

async function startMode(mode) {
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  if (!token) throw new Error("The crypto rule switch is not configured.");
  const response = await fetch(DISPATCH_URL, {
    method: "POST",
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${token}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "Kestrel crypto mode",
    },
    body: JSON.stringify({ ref: "main", inputs: { mode } }),
  });
  if (response.status !== 204) throw new Error(`GitHub did not start the rule change (HTTP ${response.status}).`);
}

module.exports = async function handler(req, res) {
  if (req.method === "GET") {
    try {
      send(res, 200, await readMode());
    } catch (error) {
      send(res, 502, { error: `cannot read the crypto rule: ${error.message}` });
    }
    return;
  }
  if (req.method !== "POST") {
    send(res, 405, { error: "Method not allowed" });
    return;
  }
  try {
    const body = await readBody(req);
    const mode = String(body.mode || "");
    if (!MODES.has(mode)) {
      send(res, 400, { error: "Choose btc3 or aggressive." });
      return;
    }
    const saved = await writeMode(mode);
    let started = false;
    try {
      await startMode(mode);
      started = true;
    } catch {
      started = false;
    }
    send(res, 200, { ...saved, started });
  } catch (error) {
    send(res, 502, { error: `cannot change the crypto rule: ${error.message}` });
  }
};
