const PAPER_BASE_URL = "https://paper-api.alpaca.markets";
const CACHE_MS = 1000;
let cache = { at: 0, payload: null };

function accountError(message) {
  const error = new Error(message);
  error.name = "AccountError";
  return error;
}

function money(value, label) {
  const amount = Number(value);
  if (!Number.isFinite(amount)) throw accountError(`paper account is missing ${label}`);
  return Math.round(amount * 100) / 100;
}

/** Return the display fields only. Account ids and raw broker rows stay out. */
function parseLiveAccount(account, positions, asOf = new Date()) {
  const equity = money(account?.equity, "a value");
  if (!(equity > 0)) throw accountError("paper account is missing a value");
  const cash = money(account?.cash, "cash");
  let shares = 0;
  let ssoShares = 0;
  let price = null;
  let ssoPrice = null;
  for (const position of positions || []) {
    if (position?.symbol !== "SPY" && position?.symbol !== "SSO") continue;
    const quantity = Math.round(Number(position.qty));
    if (!Number.isFinite(quantity)) throw accountError(`paper account is missing its ${position.symbol} shares`);
    const mark = position.current_price != null && position.current_price !== ""
      ? money(position.current_price, `the ${position.symbol} price`)
      : null;
    if (position.symbol === "SPY") {
      shares = quantity;
      price = mark;
    } else {
      ssoShares = quantity;
      ssoPrice = mark;
    }
  }
  return {
    equity,
    cash,
    shares,
    sso_shares: ssoShares,
    price,
    sso_price: ssoPrice,
    as_of: asOf.toISOString().replace(/\.\d{3}Z$/, "Z"),
  };
}

async function alpacaGet(path) {
  const key = process.env.ALPACA_API_KEY_ID;
  const secret = process.env.ALPACA_API_SECRET_KEY;
  if (!key || !secret) throw accountError("the live paper account is not configured");
  const response = await fetch(`${PAPER_BASE_URL}${path}`, {
    headers: {
      "APCA-API-KEY-ID": key,
      "APCA-API-SECRET-KEY": secret,
      Accept: "application/json",
    },
  });
  if (!response.ok) throw accountError(`Alpaca returned ${response.status}`);
  return response.json();
}

async function liveAccount() {
  const now = Date.now();
  if (cache.payload && now - cache.at < CACHE_MS) return cache.payload;
  const [account, positions] = await Promise.all([
    alpacaGet("/v2/account"),
    alpacaGet("/v2/positions"),
  ]);
  const payload = parseLiveAccount(account, positions);
  cache = { at: now, payload };
  return payload;
}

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
  try {
    send(res, 200, await liveAccount());
  } catch (error) {
    send(res, 502, { error: `cannot read the paper account: ${error.message}` });
  }
};

module.exports.parseLiveAccount = parseLiveAccount;
