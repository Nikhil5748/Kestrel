const MODE_URL =
  "https://api.github.com/repos/Nikhil5748/Kestrel/contents/docs/data/crypto_mode.json?ref=main";
const DISPATCH_URL =
  "https://api.github.com/repos/Nikhil5748/Kestrel/actions/workflows/crypto.yml/dispatches";
const MODES = new Set(["btc3", "aggressive"]);

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}

function githubHeaders() {
  const headers = {
    Accept: "application/vnd.github.raw",
    "User-Agent": "Kestrel crypto mode",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

async function readMode() {
  const response = await fetch(MODE_URL, { headers: githubHeaders() });
  if (response.status === 404) return { mode: "btc3" };
  if (!response.ok) throw new Error(`GitHub returned ${response.status}`);
  const payload = await response.json();
  const mode = MODES.has(payload?.mode) ? payload.mode : "btc3";
  return { mode, updated_at: payload?.updated_at || null };
}

async function readBody(req) {
  if (req.body && typeof req.body === "object") return req.body;
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const text = Buffer.concat(chunks).toString("utf8").trim();
  return text ? JSON.parse(text) : {};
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
    await startMode(mode);
    send(res, 200, { mode, started: true });
  } catch (error) {
    send(res, 502, { error: `cannot change the crypto rule: ${error.message}` });
  }
};
