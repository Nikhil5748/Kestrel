const SP500_URL =
  "https://query2.finance.yahoo.com/v8/finance/chart/%5EGSPC?interval=5m&range=1d";

function quoteError(message) {
  const error = new Error(message);
  error.name = "QuoteError";
  return error;
}

function parseSp500(payload) {
  let result;
  let meta;
  let price;
  let previous;
  let moment;
  try {
    result = payload.chart.result[0];
    meta = result.meta;
    price = Number(meta.regularMarketPrice);
    previous = Number("previousClose" in meta ? meta.previousClose : meta.chartPreviousClose);
    moment = new Date(Number(meta.regularMarketTime) * 1000);
  } catch (error) {
    throw quoteError(`unexpected S&P 500 quote: ${error.message}`);
  }
  if (!(price > 0) || !(previous > 0) || Number.isNaN(moment.getTime())) {
    throw quoteError("S&P 500 quote is missing a price");
  }

  const points = [];
  const timestamps = result.timestamp || [];
  const closes = (((result.indicators || {}).quote || [{}])[0] || {}).close || [];
  for (let i = 0; i < Math.min(timestamps.length, closes.length); i += 1) {
    if (closes[i] == null) continue;
    points.push({
      time: new Date(Number(timestamps[i]) * 1000).toISOString().replace(/\.\d{3}Z$/, "Z"),
      price: Math.round(Number(closes[i]) * 100) / 100,
    });
  }

  const change = price - previous;
  return {
    name: "S&P 500",
    symbol: "^GSPC",
    price: Math.round(price * 100) / 100,
    previous_close: Math.round(previous * 100) / 100,
    change: Math.round(change * 100) / 100,
    change_pct: Math.round((change / previous) * 10000) / 100,
    as_of: moment.toISOString().replace(/\.\d{3}Z$/, "Z"),
    points,
  };
}

module.exports = async function handler(req, res) {
  if (req.method !== "GET") {
    res.statusCode = 405;
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify({ error: "Method not allowed" }));
    return;
  }
  try {
    const response = await fetch(SP500_URL, {
      headers: { "User-Agent": "Mozilla/5.0 (Kestrel dashboard)" },
    });
    if (!response.ok) throw quoteError(`Yahoo returned ${response.status}`);
    const payload = parseSp500(await response.json());
    res.statusCode = 200;
    res.setHeader("Content-Type", "application/json");
    res.setHeader("Cache-Control", "no-store");
    res.end(JSON.stringify(payload));
  } catch (error) {
    res.statusCode = 502;
    res.setHeader("Content-Type", "application/json");
    res.setHeader("Cache-Control", "no-store");
    res.end(JSON.stringify({ error: `cannot read the S&P 500 quote: ${error.message}` }));
  }
};
