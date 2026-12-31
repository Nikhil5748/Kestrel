const SNAPSHOT_URL =
  "https://api.github.com/repos/Nikhil5748/Kestrel/contents/docs/data/crypto_paper.json?ref=main";
const RECORD_URL =
  "https://api.github.com/repos/Nikhil5748/Kestrel/contents/docs/data/crypto_record.json?ref=main";
const CACHE_MS = 4000;
let cache = { at: 0, payload: null };

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}

async function githubJson(url) {
  const headers = {
    Accept: "application/vnd.github.raw",
    "User-Agent": "Kestrel crypto status",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(url, { headers });
  if (!response.ok) throw new Error(`GitHub returned ${response.status}`);
  return response.json();
}

async function cryptoStatus() {
  const now = Date.now();
  if (cache.payload && now - cache.at < CACHE_MS) return cache.payload;
  const [snapshot, record] = await Promise.all([githubJson(SNAPSHOT_URL), githubJson(RECORD_URL)]);
  const decisions = Array.isArray(record?.decisions) ? record.decisions : [];
  const payload = { snapshot, decisions };
  cache = { at: now, payload };
  return payload;
}

module.exports = async function handler(req, res) {
  if (req.method !== "GET") {
    send(res, 405, { error: "Method not allowed" });
    return;
  }
  try {
    send(res, 200, await cryptoStatus());
  } catch (error) {
    send(res, 502, { error: `cannot read the latest crypto result: ${error.message}` });
  }
};
