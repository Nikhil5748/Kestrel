const DISPATCH_URL =
  "https://api.github.com/repos/Nikhil5748/Kestrel/actions/workflows/close.yml/dispatches";

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}

module.exports = async function handler(req, res) {
  if (req.method !== "GET") {
    send(res, 405, { error: "Method not allowed" });
    return;
  }

  const secret = process.env.CRON_SECRET;
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  if (!secret || req.headers.authorization !== `Bearer ${secret}`) {
    send(res, 401, { error: "Unauthorized" });
    return;
  }
  if (!token) {
    send(res, 500, { error: "The close mark starter is not configured." });
    return;
  }

  try {
    const response = await fetch(DISPATCH_URL, {
      method: "POST",
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${token}`,
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Kestrel close mark starter",
      },
      body: JSON.stringify({ ref: "main" }),
    });
    if (response.status !== 204) {
      send(res, 502, { error: `GitHub did not start the close mark (HTTP ${response.status}).` });
      return;
    }
    send(res, 200, { started: true });
  } catch (error) {
    send(res, 502, { error: `GitHub did not start the close mark: ${error.message}` });
  }
};
