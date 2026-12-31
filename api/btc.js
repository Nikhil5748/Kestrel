const BTC_URL =
  "https://query2.finance.yahoo.com/v8/finance/chart/BTC-USD?interval=5m&range=1d";

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}

function parseBtc(payload) {
  const result = payload.chart.result[0];
  const meta = result.meta;
  const price = Number(meta.regularMarketPrice);
  const previous = Number("previousClose" in meta ? meta.previousClose : meta.chartPreviousClose);
  const moment = new Date(Number(meta.regularMarketTime) * 1000);
  if (!(price > 0) || !(previous > 0) || Number.isNaN(moment.getTime())) {
    throw new Error("Bitcoin quote is missing a price");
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
    name: "Bitcoin",
    symbol: "BTC-USD",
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
    send(res, 405, { error: "Method not allowed" });
    return;
  }
  try {
    const response = await fetch(BTC_URL, {
      headers: { "User-Agent": "Mozilla/5.0 (Kestrel dashboard)" },
    });
    if (!response.ok) throw new Error(`Yahoo returned ${response.status}`);
    send(res, 200, parseBtc(await response.json()));
  } catch (error) {
    send(res, 502, { error: `cannot read the Bitcoin quote: ${error.message}` });
  }
};
