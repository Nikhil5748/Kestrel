"use strict";

const DATA_FILES = {
  historical_backtest: "data/historical_backtest.json",
  forward_paper: "data/forward_paper.json",
  crypto_paper: "data/crypto_paper.json",
};

// The cloud runs commit their results here, so the page needs no redeploy.
// The GitHub API is used because raw.githubusercontent.com can stay cached for minutes.
const LATEST_FORWARD =
  "https://api.github.com/repos/Nikhil5748/Kestrel/contents/docs/data/forward_paper.json?ref=main";
const LATEST_CRYPTO =
  "https://api.github.com/repos/Nikhil5748/Kestrel/contents/docs/data/crypto_paper.json?ref=main";
// The same runs record what the bot decided each day.
const DAILY_RECORD =
  "https://api.github.com/repos/Nikhil5748/Kestrel/contents/run/forward_state.json?ref=main";
const CRYPTO_RECORD =
  "https://api.github.com/repos/Nikhil5748/Kestrel/contents/run/crypto_state.json?ref=main";
const RAW_FILES = "https://raw.githubusercontent.com/Nikhil5748/Kestrel/main/";

const MODE_LABELS = {
  historical_backtest: "Historical backtest",
  forward_paper: "Forward paper",
  crypto_paper: "Crypto ventures",
};

// Forward snapshots are weekly, with one day of slack.
const STALE_AFTER_DAYS = 8;
const ROWS_SHOWN = 10;
const SVG_NS = "http://www.w3.org/2000/svg";

const $ = (id) => document.getElementById(id);

const state = {
  mode: "forward_paper",
  data: null,
  savedTrades: [],
  range: "all",
  sort: { key: "date", direction: -1 },
  showAll: false,
  cryptoRule: "btc3",
  cryptoRulePending: null,
  decisions: [],
  days: [],
  dayIndex: 0,
  request: 0,
};

/* Formatting */

const parseDate = (text) => new Date(`${text}T00:00:00Z`);

const dateFormat = (options) =>
  new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...options });
const longDate = dateFormat({ year: "numeric", month: "short", day: "numeric" });
const shortDate = dateFormat({ month: "short", day: "numeric" });
const weekdayDate = dateFormat({ weekday: "short", year: "numeric", month: "short", day: "numeric" });
const localTime = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const monthDate = dateFormat({ year: "numeric", month: "short" });
const timeOfDay = dateFormat({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

const formatDate = (text) => longDate.format(parseDate(text));

function formatTimestamp(text) {
  const time = new Date(text);
  return `${longDate.format(time)}, ${timeOfDay.format(time)} UTC`;
}

const formatMoney = (value, digits = 2) =>
  value.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });

function formatSignedMoney(value) {
  const rounded = Number(value.toFixed(2));
  const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "";
  return `${sign}${formatMoney(Math.abs(rounded))}`;
}

function formatSigned(value, unit) {
  const rounded = Number(value.toFixed(2));
  const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "";
  const digits = Math.abs(rounded).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${sign}${digits}${unit}`;
}

function toneOf(value) {
  const rounded = Number(value.toFixed(2));
  return rounded > 0 ? "positive" : rounded < 0 ? "negative" : "";
}

/* DOM helpers */

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function svg(tag, attributes, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function setText(id, text, tone = "") {
  const node = $(id);
  node.textContent = text;
  node.classList.remove("positive", "negative", "unavailable");
  if (tone) node.classList.add(tone);
}

/* Data */

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);
const isNumberOrNull = (value) => value === null || isNumber(value);
const isDate = (value) =>
  typeof value === "string" &&
  /^\d{4}-\d{2}-\d{2}$/.test(value) &&
  !Number.isNaN(parseDate(value).getTime());

/** Return a description of the first contract problem, or null if the data is valid. */
function findProblem(data, mode) {
  if (data === null || typeof data !== "object") return "the file is not a JSON object";
  if (data.schema_version !== 1) return "schema_version must be 1";
  if (data.mode !== mode) return `mode must be ${mode}`;
  if (!["pending", "active"].includes(data.status)) return "status must be pending or active";
  if (typeof data.strategy_version !== "string") return "strategy_version must be text";
  if (data.start_date !== null && !isDate(data.start_date)) {
    return "start_date must be YYYY-MM-DD or null";
  }
  if (
    data.updated_at !== null &&
    (typeof data.updated_at !== "string" || Number.isNaN(Date.parse(data.updated_at)))
  ) {
    return "updated_at must be an ISO 8601 timestamp or null";
  }
  for (const key of ["strategy_return_pct", "benchmark_return_pct", "max_drawdown_pct"]) {
    if (!isNumberOrNull(data[key])) return `${key} must be a number or null`;
  }
  if (data.max_drawdown_pct < 0) return "max_drawdown_pct must not be negative";
  if (!Number.isInteger(data.trade_count) || data.trade_count < 0) {
    return "trade_count must be a nonnegative integer";
  }
  if (!Array.isArray(data.equity)) return "equity must be a list";
  if (!Array.isArray(data.trades)) return "trades must be a list";
  for (const [index, record] of data.equity.entries()) {
    if (
      !isDate(record?.date) ||
      !isNumber(record.strategy_equity) ||
      !isNumber(record.benchmark_equity)
    ) {
      return `equity record ${index + 1} is incomplete`;
    }
    if (index > 0 && record.date <= data.equity[index - 1].date) {
      return `equity record ${index + 1} is out of date order`;
    }
  }
  for (const [index, fill] of data.trades.entries()) {
    if (
      !isDate(fill?.date) ||
      !["buy", "sell"].includes(fill.side) ||
      !isNumber(fill.shares) ||
      !isNumber(fill.fill_price)
    ) {
      return `trade record ${index + 1} is incomplete`;
    }
  }
  return null;
}

async function loadData(mode, path) {
  let response;
  try {
    response = await fetch(path, {
      cache: "no-cache",
      headers: path.startsWith("https://api.github.com/")
        ? { Accept: "application/vnd.github.raw" }
        : undefined,
    });
  } catch {
    throw new Error(
      location.protocol === "file:"
        ? "Browsers block data files when the page is opened directly. Serve the docs folder over HTTP instead."
        : "The data file could not be reached. Check your connection and reload the page."
    );
  }
  if (!response.ok) {
    throw new Error(`The data file ${path} could not be loaded (HTTP ${response.status}).`);
  }
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(`The data file ${path} is not valid JSON.`);
  }
  const problem = findProblem(data, mode);
  if (problem) throw new Error(`The data file ${path} does not match the contract: ${problem}.`);
  return data;
}

/** Prefer the newest published result from GitHub or the copy beside this page. */
async function loadCryptoStatus() {
  const response = await fetch(`api/crypto-status?ts=${Date.now()}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "The latest crypto result could not be loaded.");
  const problem = findProblem(payload.snapshot, "crypto_paper");
  if (problem) throw new Error(`The latest crypto result does not match the contract: ${problem}.`);
  return payload;
}

async function loadResults(mode) {
  if (mode === "crypto_paper") {
    try {
      return (await loadCryptoStatus()).snapshot;
    } catch {
      // Fall back to the published files if the live status route is unavailable.
    }
  }
  const latest = mode === "crypto_paper" ? LATEST_CRYPTO : mode === "forward_paper" ? LATEST_FORWARD : null;
  if (!latest) return loadData(mode, DATA_FILES[mode]);
  const stamp = Date.now();
  const loaded = await Promise.allSettled([
    // The API allows 60 requests an hour, so fall back to the slower raw copy.
    loadData(mode, `${latest}&ts=${stamp}`).catch(() =>
      loadData(mode, `${RAW_FILES}docs/${DATA_FILES[mode]}`)
    ),
    loadData(mode, `${DATA_FILES[mode]}?ts=${stamp}`),
  ]);
  const snapshots = loaded.filter((item) => item.status === "fulfilled").map((item) => item.value);
  if (snapshots.length === 0) throw loaded[0].reason;
  snapshots.sort((left, right) => String(right.updated_at || "").localeCompare(String(left.updated_at || "")));
  return snapshots[0];
}

/** Return the bot's daily decisions, or an empty list if they cannot be read. */
async function loadDecisions(mode) {
  const record = mode === "crypto_paper" ? CRYPTO_RECORD : mode === "forward_paper" ? DAILY_RECORD : null;
  const rawName = mode === "crypto_paper" ? "run/crypto_state.json" : "run/forward_state.json";
  if (!record) return [];
  const read = async (url, headers) => {
    const response = await fetch(url, {
      cache: "no-store",
      headers,
      signal: AbortSignal.timeout(6000),
    });
    if (!response.ok) throw new Error("decision record unavailable");
    const { decisions } = await response.json();
    return Array.isArray(decisions)
      ? decisions.filter((item) => item && isDate(item.session) && isDate(item.signal_date))
      : [];
  };
  const sources = [];
  if (mode === "crypto_paper") {
    sources.push(async () => {
      const payload = await loadCryptoStatus();
      return Array.isArray(payload.decisions)
        ? payload.decisions.filter((item) => item && isDate(item.session) && isDate(item.signal_date))
        : [];
    });
    sources.push(() => read(`data/crypto_record.json?ts=${Date.now()}`));
  }
  sources.push(() =>
    read(`${record}&ts=${Date.now()}`, { Accept: "application/vnd.github.raw" }).catch(() =>
      read(`${RAW_FILES}${rawName}?ts=${Date.now()}`)
    )
  );
  for (const source of sources) {
    try {
      const decisions = await source();
      if (decisions.length) return decisions;
    } catch {
      // Try the next copy. A missing record should not hide the saved result.
    }
  }
  return [];
}

function drawdownSeries(equity) {
  let peak = -Infinity;
  return equity.map((record) => {
    peak = Math.max(peak, record.strategy_equity);
    const drawdown = peak > 0 ? ((peak - record.strategy_equity) / peak) * 100 : 0;
    return { date: record.date, drawdown };
  });
}

function filterByRange(equity, range) {
  if (range === "all" || equity.length === 0) return equity;
  const last = parseDate(equity[equity.length - 1].date);
  const cutoff = new Date(last);
  cutoff.setUTCMonth(cutoff.getUTCMonth() - Number(range));
  // Subtracting a month from the 31st can roll forward, so clamp to month end.
  if (cutoff.getUTCDate() !== last.getUTCDate()) cutoff.setUTCDate(0);
  return equity.filter((record) => parseDate(record.date) >= cutoff);
}

const isDemo = (data) => /\bdemo\b/i.test(data.strategy_version);

// A snapshot can be exported again without new results, so judge by its last record.
function isStale(data) {
  const last = data.equity[data.equity.length - 1];
  if (data.status !== "active" || !last) return false;
  if (data.mode === "crypto_paper") {
    const updated = Date.parse(data.updated_at || "");
    return !Number.isFinite(updated) || Date.now() - updated > 30 * 60000;
  }
  if (data.mode !== "forward_paper") return false;
  return Date.now() - parseDate(last.date) > STALE_AFTER_DAYS * 86400000;
}

/* Charts */

function niceTicks(min, max, count) {
  const raw = (max - min) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].find((factor) => factor * magnitude >= raw) * magnitude;
  const ticks = [];
  for (let n = Math.ceil(min / step); n * step <= max + step * 1e-9; n += 1) ticks.push(n * step);
  return ticks;
}

/**
 * Draw a responsive SVG line chart that can be read by mouse, touch or arrow keys.
 * Each series is { key, label, name }, where name picks the CSS classes.
 */
function createChart(host, { label, series, domain, inverted, area, tickCount, formatTick, formatValue }) {
  let records = [];
  let emptyText = "";
  let layout = null;

  function draw() {
    host.replaceChildren();
    layout = null;
    if (records.length === 0) {
      host.append(element("p", "chart-empty", emptyText));
      return;
    }

    const width = host.clientWidth;
    const height = host.clientHeight;
    if (width === 0) return;

    const [min, max] = domain(records);
    const ticks = niceTicks(min, max, tickCount);
    const tickLabels = ticks.map(formatTick);
    const left = Math.max(...tickLabels.map((text) => text.length)) * 6.6 + 16;
    const right = width - 8;
    const top = 10;
    const bottom = height - 26;

    const x = (index) =>
      records.length === 1
        ? (left + right) / 2
        : left + (index / (records.length - 1)) * (right - left);
    const y = (value) => {
      const share = (value - min) / (max - min);
      return top + (inverted ? share : 1 - share) * (bottom - top);
    };

    const root = svg("svg", {
      viewBox: `0 0 ${width} ${height}`,
      tabindex: 0,
      role: "slider",
      "aria-label": `${label}. Use the arrow keys to read each day.`,
      "aria-valuemin": 1,
      "aria-valuemax": records.length,
    });

    ticks.forEach((tick, index) => {
      root.append(
        svg("line", { class: "gridline", x1: left, x2: right, y1: y(tick), y2: y(tick) }),
        svg("text", { x: left - 8, y: y(tick) + 4, "text-anchor": "end" }, tickLabels[index])
      );
    });

    const spanDays =
      (parseDate(records[records.length - 1].date) - parseDate(records[0].date)) / 86400000;
    const axisDate = spanDays > 200 ? monthDate : shortDate;
    const slots = Math.min(records.length, Math.max(2, Math.floor((right - left) / 95)));
    for (let slot = 0; slot < slots; slot += 1) {
      const index = slots === 1 ? 0 : Math.round((slot / (slots - 1)) * (records.length - 1));
      const anchor =
        records.length === 1 ? "middle" : slot === 0 ? "start" : slot === slots - 1 ? "end" : "middle";
      root.append(
        svg(
          "text",
          { x: x(index), y: height - 6, "text-anchor": anchor },
          axisDate.format(parseDate(records[index].date))
        )
      );
    }

    // Draw in reverse so that the first series sits on top.
    for (const { key, name } of [...series].reverse()) {
      const points = records.map(
        (record, index) => `${x(index).toFixed(1)},${y(record[key]).toFixed(1)}`
      );
      if (area) {
        const base = y(0).toFixed(1);
        root.append(
          svg("polygon", {
            class: `area-${name}`,
            points: `${x(0)},${base} ${points.join(" ")} ${x(records.length - 1)},${base}`,
          })
        );
      }
      root.append(svg("polyline", { class: `line line-${name}`, points: points.join(" ") }));
      // A line needs two days. One day is only a dot, and a matching S&P 500 value
      // would sit under the strategy dot, so the S&P 500 mark is a ring around it.
      root.append(
        svg("circle", {
          class: `dot-${name}`,
          cx: x(records.length - 1),
          cy: y(records[records.length - 1][key]),
          r: name === "benchmark" ? 6 : 3.5,
        })
      );
    }

    const marker = svg("g", { visibility: "hidden" });
    const crosshair = svg("line", { class: "crosshair", y1: top, y2: bottom });
    const dots = series.map(({ name }) => svg("circle", { class: `dot-${name}`, r: 4.5 }));
    marker.append(crosshair, ...dots);
    root.append(marker);

    const tooltip = element("div", "tooltip");
    tooltip.hidden = true;
    tooltip.setAttribute("aria-hidden", "true");
    host.append(root, tooltip);

    layout = { root, marker, crosshair, dots, tooltip, x, y, left, right, width, index: 0 };
    select(records.length - 1, false);
    attachEvents();
  }

  function select(index, visible = true) {
    const { root, marker, crosshair, dots, tooltip, x, y, width } = layout;
    const record = records[index];
    const lines = series.map(({ key, label: name }) => `${name}: ${formatValue(record[key])}`);
    layout.index = index;
    root.setAttribute("aria-valuenow", index + 1);
    root.setAttribute("aria-valuetext", [formatDate(record.date), ...lines].join(", "));
    if (!visible) return;

    crosshair.setAttribute("x1", x(index));
    crosshair.setAttribute("x2", x(index));
    dots.forEach((dot, position) => {
      dot.setAttribute("cx", x(index));
      dot.setAttribute("cy", y(record[series[position].key]));
    });
    marker.setAttribute("visibility", "visible");

    tooltip.replaceChildren(
      ...[formatDate(record.date), ...lines].map((line) => element("div", "", line))
    );
    tooltip.hidden = false;
    const room = width - tooltip.offsetWidth;
    const beside =
      x(index) > width / 2 ? x(index) - tooltip.offsetWidth - 12 : x(index) + 12;
    tooltip.style.left = `${Math.max(0, Math.min(room, beside))}px`;
  }

  function hide() {
    layout.marker.setAttribute("visibility", "hidden");
    layout.tooltip.hidden = true;
  }

  function attachEvents() {
    const { root } = layout;

    const followPointer = (event) => {
      const { left, right } = layout;
      const offset = event.clientX - root.getBoundingClientRect().left;
      const share = Math.max(0, Math.min(1, (offset - left) / (right - left)));
      select(Math.round(share * (records.length - 1)));
    };

    root.addEventListener("pointermove", followPointer);
    root.addEventListener("pointerdown", followPointer);
    root.addEventListener("pointerleave", hide);
    root.addEventListener("focus", () => {
      if (root.matches(":focus-visible")) select(layout.index);
    });
    root.addEventListener("blur", hide);
    root.addEventListener("keydown", (event) => {
      const last = records.length - 1;
      const targets = {
        ArrowLeft: layout.index - 1,
        ArrowDown: layout.index - 1,
        ArrowRight: layout.index + 1,
        ArrowUp: layout.index + 1,
        PageDown: layout.index - 20,
        PageUp: layout.index + 20,
        Home: 0,
        End: last,
      };
      if (event.key === "Escape") {
        hide();
      } else if (event.key in targets) {
        event.preventDefault();
        select(Math.max(0, Math.min(last, targets[event.key])));
      }
    });
  }

  let drawnWidth = host.clientWidth;
  new ResizeObserver(() => {
    if (host.clientWidth === drawnWidth) return;
    drawnWidth = host.clientWidth;
    draw();
  }).observe(host);

  return {
    update(nextRecords, nextEmptyText) {
      records = nextRecords;
      emptyText = nextEmptyText;
      draw();
    },
  };
}

const equitySeries = [
  { key: "strategy_equity", label: "Strategy", name: "strategy" },
  { key: "benchmark_equity", label: "S&P 500", name: "benchmark" },
];

const equityChart = createChart($("equity-chart"), {
  label: "Strategy and S&P 500 equity",
  series: equitySeries,
  domain(records) {
    const values = records.flatMap((record) => [record.strategy_equity, record.benchmark_equity]);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const padding = (max - min) * 0.08 || Math.abs(max) * 0.01 || 1;
    return [min - padding, max + padding];
  },
  tickCount: 5,
  formatTick: (value) => formatMoney(value, 0),
  formatValue: (value) => formatMoney(value),
});

const drawdownChart = createChart($("drawdown-chart"), {
  label: "Strategy drawdown from its peak",
  series: [{ key: "drawdown", label: "Drawdown", name: "drawdown" }],
  domain: (records) => [0, Math.max(1, ...records.map((record) => record.drawdown)) * 1.08],
  inverted: true,
  area: true,
  tickCount: 3,
  formatTick: (value) => `${Number(value.toFixed(2))}%`,
  formatValue: (value) => `${value.toFixed(2)}%`,
});

/* Rendering */

function renderPercent(id, value, unit = "%") {
  const shown = value === null ? 0 : value;
  setText(id, formatSigned(shown, unit), toneOf(shown));
}

function describeStatus(data) {
  if (data.status === "pending") return { state: "pending", text: "Not started" };
  if (isStale(data)) return { state: "stale", text: "Active, but the snapshot is out of date" };
  if (data.mode === "historical_backtest") return { state: "active", text: "Backtest results loaded" };
  return {
    state: "active",
    text: data.trade_count === 0 ? "Active, no fills yet" : "Active",
  };
}

function setStatus({ state: name, text }) {
  $("run-status").dataset.state = name;
  $("run-status").textContent = text;
}

function showNotices(notices) {
  $("notices").replaceChildren(
    ...notices.map(({ text, error }) => {
      const node = element("p", error ? "notice notice-error" : "notice", text);
      if (error) node.setAttribute("role", "alert");
      return node;
    })
  );
}

function renderEquityChart() {
  const { data, range } = state;
  const records = data ? filterByRange(data.equity, range) : [];
  for (const button of document.querySelectorAll("[data-range]")) {
    button.setAttribute("aria-pressed", String(button.dataset.range === range));
    button.disabled = records.length === 0;
  }
  $("range-label").textContent = records.length
    ? `Showing ${formatDate(records[0].date)} to ${formatDate(records[records.length - 1].date)}.`
    : "";
  equityChart.update(records, emptyMessage("The equity chart"));
}

function emptyMessage(subject) {
  if (!state.data) return "Unavailable";
  return state.data.status === "pending"
    ? `${subject} will appear after Day 1.`
    : `${subject} will appear after the first daily record.`;
}

function fillKey(fill) {
  return `${fill.date}|${fill.symbol || ""}|${fill.side}|${fill.shares}|${fill.fill_price}`;
}

function shownTrades() {
  const saved = state.savedTrades.length ? state.savedTrades : state.data?.trades || [];
  const live = state.mode === "crypto_paper" ? liveAccount?.fills : null;
  if (!Array.isArray(live)) return saved;
  const seen = new Set(saved.map(fillKey));
  return saved.concat(live.filter((fill) => fill && !seen.has(fillKey(fill))));
}

function renderFills() {
  const { sort, showAll } = state;
  const fills = shownTrades();

  for (const button of document.querySelectorAll("[data-sort]")) {
    const heading = button.closest("th");
    if (button.dataset.sort !== sort.key) heading.removeAttribute("aria-sort");
    else heading.setAttribute("aria-sort", sort.direction > 0 ? "ascending" : "descending");
  }

  const sorted = [...fills].sort((a, b) => {
    const [first, second] = [a[sort.key], b[sort.key]];
    return (first < second ? -1 : first > second ? 1 : 0) * sort.direction;
  });
  const visible = showAll ? sorted : sorted.slice(0, ROWS_SHOWN);

  $("show-all").hidden = fills.length <= ROWS_SHOWN;
  $("show-all").textContent = showAll ? `Show first ${ROWS_SHOWN}` : `Show all ${fills.length}`;

  if (visible.length === 0) {
    const cell = element("td", "table-empty", fillsMessage());
    cell.colSpan = 5;
    const row = element("tr");
    row.append(cell);
    $("fills-body").replaceChildren(row);
    return;
  }

  $("fills-body").replaceChildren(
    ...visible.map((fill) => {
      const row = element("tr");
      row.append(
        element("td", "", formatDate(fill.date)),
        element("td", "", fill.side === "buy" ? "Buy" : "Sell"),
        element("td", "", fill.symbol || (state.mode === "crypto_paper" ? "BTC" : "SPY")),
        element("td", "num", fill.shares.toLocaleString("en-US", { maximumFractionDigits: 8 })),
        element("td", "num", formatMoney(fill.fill_price))
      );
      return row;
    })
  );
}

function fillsMessage() {
  if (!state.data) return "Unavailable";
  if (state.data.status === "pending") {
    return state.data.mode === "crypto_paper"
      ? "0 fills. The Bitcoin run has not started yet."
      : "0 fills. Day 1 starts Wednesday, Dec 30, 2026.";
  }
  return state.data.trade_count === 0
    ? "The run is active, but no simulated orders have filled yet."
    : "Fill details are not included in this snapshot.";
}

// SPY returns are measured from the $10,000 start. Bitcoin uses the crypto account's opening value.
const STARTING_CASH = 10000;

function startingCash(data = state.data) {
  if (!data || data.mode !== "crypto_paper") return STARTING_CASH;
  const last = data.equity[data.equity.length - 1];
  if (!last || data.strategy_return_pct === null) return STARTING_CASH;
  const factor = 1 + data.strategy_return_pct / 100;
  return factor > 0 ? last.strategy_equity / factor : STARTING_CASH;
}

function profitLoss(equity) {
  return equity - startingCash();
}

function renderProfitLoss(id, equity) {
  const pnl = equity === null ? 0 : profitLoss(equity);
  setText(id, formatSignedMoney(pnl), toneOf(pnl));
}

function renderMetrics(data) {
  const pending = data.status === "pending";
  const waiting = "Run not started";
  const last = data.equity[data.equity.length - 1];

  renderPercent("m-strategy", data.strategy_return_pct);
  setText("m-strategy-note", pending ? waiting : "Simulated, full run");
  renderProfitLoss("m-strategy-pnl", last ? last.strategy_equity : null);
  renderPercent("m-benchmark", data.benchmark_return_pct);
  setText(
    "m-benchmark-note",
    pending ? waiting : data.mode === "crypto_paper" ? "Bitcoin buy and hold, full run" : "S&P 500 buy and hold, full run"
  );
  renderProfitLoss("m-benchmark-pnl", last ? last.benchmark_equity : null);

  setText("m-drawdown", `${(data.max_drawdown_pct ?? 0).toFixed(2)}%`);
  setText("m-drawdown-note", pending ? waiting : "Largest fall from a peak");
  setText("m-fills", data.trade_count.toLocaleString("en-US"));
  setText(
    "m-fills-note",
    pending ? waiting : data.trade_count === 0 ? "Run is active" : "Simulated orders filled"
  );
}

function renderDetails(data) {
  const last = data.equity[data.equity.length - 1];
  const optional = (id, value) =>
    value === null ? setText(id, "N/A", "unavailable") : setText(id, value);

  setText("o-mode", MODE_LABELS[data.mode]);
  optional("o-start", data.start_date && formatDate(data.start_date));
  optional("o-end", last ? formatDate(last.date) : null);
  setText("o-version", data.strategy_version);
  setText(
    "o-status",
    isDemo(data)
      ? "Demo data"
      : data.status === "pending"
        ? "Not started"
        : isStale(data)
          ? "Out of date"
          : data.mode === "historical_backtest"
            ? "Simulated history"
            : "Paper snapshot"
  );

  const hasBoth = data.strategy_return_pct !== null && data.benchmark_return_pct !== null;
  renderPercent(
    "r-excess",
    hasBoth ? data.strategy_return_pct - data.benchmark_return_pct : null,
    " pp"
  );
  if (last) {
    setText("r-strategy-pnl", formatSignedMoney(profitLoss(last.strategy_equity)), toneOf(profitLoss(last.strategy_equity)));
    setText("r-benchmark-pnl", formatSignedMoney(profitLoss(last.benchmark_equity)), toneOf(profitLoss(last.benchmark_equity)));
  } else {
    setText("r-strategy-pnl", formatSignedMoney(0));
    setText("r-benchmark-pnl", formatSignedMoney(0));
  }
  optional("r-equity", last ? formatMoney(last.strategy_equity) : formatMoney(0));
}

function moneyResult(pnl) {
  const rounded = Number(pnl.toFixed(2));
  if (rounded > 0) return `made ${formatMoney(rounded)}`;
  if (rounded < 0) return `lost ${formatMoney(Math.abs(rounded))}`;
  return "broke even";
}

/** List every day the bot has a result or a decision for, oldest first. */
function buildDays(data, decisions) {
  const values = new Map(data.equity.map((record) => [record.date, record.strategy_equity]));
  const choices = new Map(decisions.map((decision) => [decision.session, decision]));
  const dates = [...new Set([...values.keys(), ...choices.keys()])].sort();
  let previous = startingCash(data);
  return dates.map((date) => {
    const equity = values.get(date) ?? null;
    const change = equity === null ? null : equity - previous;
    if (equity !== null) previous = equity;
    return { date, equity, change, decision: choices.get(date) ?? null };
  });
}

const formatShares = (count, symbol = "SPY") =>
  state.mode === "crypto_paper"
    ? `${count.toLocaleString("en-US", { maximumFractionDigits: 8 })} BTC`
    : `${count.toLocaleString("en-US")} ${symbol} ${count === 1 ? "share" : "shares"}`;

function holdingText(spyShares, ssoShares = 0) {
  const parts = [];
  if (spyShares > 0) parts.push(formatShares(spyShares, "SPY"));
  if (ssoShares > 0) parts.push(formatShares(ssoShares, "SSO"));
  return parts.length ? `Holding ${parts.join(" and ")}.` : "Holding cash only.";
}

function heldByFund(trades, day) {
  const held = { SPY: 0, SSO: 0 };
  for (const trade of trades) {
    if (trade.date > day) continue;
    const symbol = trade.symbol || "SPY";
    if (!(symbol in held)) continue;
    held[symbol] += trade.side === "buy" ? trade.shares : -trade.shares;
  }
  return held;
}

/** Describe in plain words what the bot checked and did on one day. */
function describeDay(day, trades) {
  const { decision } = day;
  const lines = [];
  const fills = trades.filter((trade) => trade.date === day.date);

  const dayTest = decision?.reason === "day_test";
  if (dayTest) {
    lines.push("One-day test: the normal rule was paused so the bot could buy SPY and hold it until just before the market close.");
    if (!fills.some((fill) => fill.side === "buy")) lines.push("The buy order has not filled yet.");
  } else if (decision) {
    const crypto = state.mode === "crypto_paper";
    const aggressive = crypto && state.data?.strategy_version === "aggressive";
    lines.push(
      crypto
        ? aggressive
          ? `Checked Bitcoin's completed 5-minute closes through ${formatDate(decision.signal_date)}.`
          : `Checked Bitcoin's completed daily closes through ${formatDate(decision.signal_date)}.`
        : `Checked SPY's closing prices through ${formatDate(decision.signal_date)}.`
    );
    const monthly = !crypto && state.data?.strategy_version === "ket15" && day.date >= "2027-01-02";
    if (decision.reason === "stale_data") {
      lines.push("The price data was out of date, so it did not trade.");
    } else if (decision.target === null) {
      lines.push("There was not enough price history to decide, so it did not trade.");
    } else {
      lines.push(
        crypto
          ? aggressive
            ? decision.target
              ? "The latest 5-minute close is above the close from 15 minutes earlier, so the plan is to hold Bitcoin."
              : "The latest 5-minute close is not above the close from 15 minutes earlier, so the plan is to hold cash."
            : decision.target
              ? "The latest daily close is above the close from 30 days earlier, so the plan is to hold Bitcoin."
              : "The latest daily close is not above the close from 30 days earlier, so the plan is to hold cash."
          : monthly
            ? decision.target
              ? "SPY is above its close from 12 months earlier, so the plan is to hold half SPY and half SSO."
              : "SPY is not above its close from 12 months earlier, so the plan is to hold cash."
            : decision.target
              ? "Trend is up: the 20-day average is above the 50-day average, so the plan is to hold SPY."
              : "Trend is not up: the 20-day average is not above the 50-day average, so the plan is to hold cash."
      );
      if (decision.action === "no_trade") {
        const reasons = {
          target_unchanged: "Already in the right position, so no trade was needed.",
          pending_order: "An earlier order was still open, so it did not place another.",
          insufficient_cash: crypto
            ? "There was not enough cash to buy Bitcoin, so it did not trade."
            : "There was not enough cash to buy one share, so it did not trade.",
        };
        lines.push(reasons[decision.reason] ?? "It did not trade.");
      } else if (decision.action === "rebalance" && fills.length === 0) {
        lines.push("Placed practice orders to move toward the monthly mix. No fill is recorded yet.");
      } else if (decision.action !== "rebalance" && !fills.some((fill) => fill.side === decision.action)) {
        lines.push(
          crypto && decision.action === "buy"
            ? `Placed a practice order to buy Bitcoin with ${formatMoney(decision.notional || 0)}. No fill is recorded yet.`
            : `Placed a practice order to ${decision.action} ${formatShares(decision.shares)}. No fill is recorded yet.`
        );
      }
    }
  }
  for (const fill of fills) {
    lines.push(
      state.mode === "crypto_paper"
        ? `${fill.side === "buy" ? "Bought" : "Sold"} ${formatShares(fill.shares)} at ${formatMoney(fill.fill_price)}.`
        : `${fill.side === "buy" ? "Bought" : "Sold"} ${formatShares(fill.shares, fill.symbol || "SPY")} at ${formatMoney(fill.fill_price)} each.`
    );
  }
  if (!decision) lines.push("The bot's decision record is not available for this day.");

  if (state.mode === "crypto_paper") {
    const held = trades
      .filter((trade) => trade.date <= day.date)
      .reduce((total, trade) => total + (trade.side === "buy" ? trade.shares : -trade.shares), 0);
    lines.push(held > 0 ? `Holding ${formatShares(held)}.` : "Holding cash only.");
  } else {
    const held = heldByFund(trades, day.date);
    lines.push(holdingText(held.SPY, held.SSO));
  }
  if (dayTest && held > 0) {
    lines.push("It will sell about 2 minutes before the close. While this page is open, the account value follows the paper account.");
  }
  return lines;
}

function hideDays() {
  state.days = [];
  $("day-result").hidden = true;
  $("day-live").hidden = true;
  $("day-live").textContent = "";
}

function renderDay() {
  const day = state.days[state.dayIndex];
  const isLatest = state.dayIndex === state.days.length - 1;
  $("day-title").textContent = `Day ${state.dayIndex + 1} of ${state.days.length} · ${weekdayDate.format(parseDate(day.date))}`;
  $("day-previous").disabled = state.dayIndex === 0;
  $("day-next").disabled = isLatest;

  if (day.equity === null) {
    setText("day-money", "No account value was recorded.", "unavailable");
    $("day-total").textContent = "";
    renderBotPnl(null);
  } else {
    setText("day-money", `The bot ${moneyResult(day.change)} this day.`, toneOf(day.change));
    $("day-total").textContent = `Total since the start: ${formatSignedMoney(profitLoss(day.equity))}. Account value: ${formatMoney(day.equity)}.`;
    renderBotPnl(day.equity);
  }
  $("day-log").replaceChildren(
    ...describeDay(day, shownTrades()).map((line) => element("li", "", line))
  );
  $("day-checked").textContent =
    isLatest && state.data.updated_at
      ? `Bot last checked in: ${localTime.format(new Date(state.data.updated_at))} (your time).`
      : "";
  applyLiveAccount();
}

function renderWaitingDay() {
  state.days = [];
  state.dayIndex = 0;
  $("day-result").hidden = false;
  $("day-live").hidden = true;
  $("day-live").textContent = "";
  const crypto = state.mode === "crypto_paper";
  $("day-title").textContent = crypto
    ? "Waiting for Day 1"
    : "Waiting for Day 1 · Wed, Dec 30, 2026";
  $("day-previous").disabled = true;
  $("day-next").disabled = true;
  setText("day-money", "$0.00");
  $("day-total").textContent = "Total since the start: $0.00. Account value: $0.00.";
  $("day-log").replaceChildren(
    element(
      "li",
      "",
      crypto
        ? "The Bitcoin run starts after the new paper account and its keys are in place."
        : "The real countdown starts Wednesday, Dec 30, 2026."
    ),
    element("li", "", "No trades yet.")
  );
  $("day-checked").textContent = "";
}

function renderDayResult(data) {
  if (data.mode !== "forward_paper" && data.mode !== "crypto_paper") {
    hideDays();
    return;
  }
  if (data.status !== "active") {
    renderWaitingDay();
    return;
  }
  state.days = buildDays(data, state.decisions);
  if (state.days.length === 0) {
    renderWaitingDay();
    return;
  }
  state.dayIndex = state.days.length - 1;
  $("day-result").hidden = false;
  renderDay();
}

function moveDay(step) {
  state.dayIndex = Math.min(state.days.length - 1, Math.max(0, state.dayIndex + step));
  renderDay();
}

function renderData(data) {
  const notices = [];
  if (isDemo(data)) {
    notices.push({
      text: "Demo data. These figures come from made-up prices and only show how the dashboard works. They are not strategy results.",
    });
  }
  if (isStale(data)) {
    notices.push({
      text:
        data.mode === "crypto_paper"
          ? `The latest Bitcoin result here is from ${formatDate(data.equity[data.equity.length - 1].date)}. This run is meant to update every day, so newer results may be missing.`
          : `The latest result here is from ${formatDate(data.equity[data.equity.length - 1].date)}. Forward results are meant to update weekly, so newer results may be missing.`,
    });
  }
  if (data.mode === "forward_paper" && data.status === "pending") {
    notices.push({
      text: "The forward paper run has not started. Results will appear here after its first market session.",
    });
  }
  if (data.mode === "crypto_paper" && data.status === "pending") {
    notices.push({
      text: "The Bitcoin paper run has not started. Results will appear here after the crypto account keys are set and the first daily session runs.",
    });
  }
  showNotices(notices);
  setStatus(describeStatus(data));
  $("updated").textContent = data.updated_at
    ? `Updated ${formatTimestamp(data.updated_at)}`
    : "No snapshot yet";
  renderDayResult(data);
  renderMetrics(data);
  renderDetails(data);
  renderEquityChart();
  drawdownChart.update(drawdownSeries(data.equity), emptyMessage("Drawdown"));
  renderFills();
}

const VALUE_IDS = [
  "m-strategy", "m-benchmark", "m-drawdown", "m-fills",
  "o-start", "o-end", "o-version", "o-status",
  "r-strategy-pnl", "r-benchmark-pnl", "r-excess", "r-equity",
];
const NOTE_IDS = [
  "m-strategy-note", "m-benchmark-note", "m-drawdown-note", "m-fills-note",
  "m-strategy-pnl", "m-benchmark-pnl",
];

function renderPlaceholder(text) {
  for (const id of VALUE_IDS) setText(id, text, "unavailable");
  for (const id of NOTE_IDS) setText(id, "");
  setText("o-mode", MODE_LABELS[state.mode]);
  hideDays();
}

function applyCopy(mode) {
  const crypto = mode === "crypto_paper";
  document.body.classList.toggle("crypto", crypto);
  $("crypto-rules").hidden = !crypto;
  if (!crypto) $("bot-pnl").hidden = true;
  document.title = crypto ? "Kestrel crypto ventures" : "Kestrel research dashboard";
  const forward = mode === "forward_paper";
  $("intro").textContent = crypto
    ? "This run follows Bitcoin only. It holds Bitcoin when the latest completed daily close is above the close from 30 days earlier, and otherwise holds cash. It checks through the day, but it does not trade on a few minutes of noise. It uses almost all of the paper cash, with no leverage. Every figure is simulated. Profit or loss is measured from the crypto account's starting value, and the comparison is buying and holding Bitcoin over the same period."
    : forward
      ? "Forward paper checks SPY once a month. If SPY is above its close from 12 months earlier, the bot holds half SPY and half SSO, about 1.5 times the S&P 500. Otherwise it holds cash. Every figure is simulated. Profit or loss is measured from $10,000, and the comparison is buying and holding SPY over the same period."
      : "This historical test follows one fund only: SPY, which tracks the S&P 500. It holds SPY when the 20-day average is above the 50-day average, and otherwise holds cash. Every figure is simulated. Profit or loss is measured from $10,000, and the comparison is buying and holding SPY over the same period.";
  $("market-title").textContent = crypto ? "Bitcoin now" : "S&P 500 now";
  $("benchmark-title").textContent = crypto ? "Bitcoin return" : "S&P 500 return";
  $("benchmark-legend").textContent = crypto ? "Bitcoin (buy and hold)" : "S&P 500 (buy and hold SPY)";
  $("benchmark-pnl-label").textContent = crypto ? "Bitcoin P&L" : "S&P 500 P&L";
  $("chart-note").textContent = crypto
    ? "The date range changes this chart only. All other figures cover the full run. Bitcoin buy and hold is the gray dashed line. With only one day, it is the ring around the mint strategy dot."
    : "The date range changes this chart only. All other figures cover the full run. The S&P 500 is the gray dashed line. With only one day, it is the ring around the blue strategy dot.";
  $("risk-note").textContent = crypto
    ? "P&L is the profit or loss from the crypto account's starting value at the latest record. Excess return is the strategy return minus the Bitcoin buy-and-hold return, in percentage points (pp)."
    : "P&L is the profit or loss from $10,000 at the latest record. Excess return is the strategy return minus the S&P 500 return, in percentage points (pp).";
  $("shares-heading").textContent = crypto ? "Quantity" : "Shares";
  $("method-strategy").textContent = crypto
    ? "Hold Bitcoin when its latest completed daily close is above the close from 30 days earlier. Otherwise hold cash. The bot can check through the day, and it trades only when that daily rule changes. Buys use 98% of available cash. Bitcoin is fractional, and the run uses no leverage or shorts."
    : forward
      ? "Once a month, if SPY's adjusted close is above the adjusted close from 252 sessions earlier, hold half the account in SPY and half in SSO. Otherwise hold cash. Whole shares only. The account does not borrow. SSO is a 2x daily S&P 500 fund, so the mix is about 1.5x exposure."
      : "Hold SPY, an S&P 500 fund, when its average close over the last 20 trading days is above its average over the last 50. Otherwise hold cash. It buys whole shares only, with no leverage or shorting.";
  $("method-forward-title").textContent = crypto ? "Crypto ventures" : "Forward paper";
  $("method-forward").textContent = crypto
    ? "Sends practice orders to a separate Alpaca paper account when the daily Bitcoin rule changes, and reports that account's value and fills. The Bitcoin comparison starts with the same amount and holds Bitcoin from the first session."
    : "Sends practice orders to an Alpaca paper account on open market days, and reports that account's value and fills. The S&P 500 comparison starts with the same amount, buys SPY at the last close before the run began, then holds it.";
  $("method-limitations").textContent = crypto
    ? "Every result is simulated, and no real money is traded. Bitcoin can fall sharply, and this rule can be fully invested during those falls. Past results do not predict future ones, and a $5,000 week is not something the historical record supports."
    : "Every result is simulated, and no real money is traded. The backtest leaves out fees, slippage, dividends and interest for both the strategy and the S&P 500 comparison, so real results would differ. Past results do not predict future ones.";
  equitySeries[1].label = crypto ? "Bitcoin" : "S&P 500";
}

async function showMode(mode) {
  const request = (state.request += 1);
  state.mode = mode;
  state.data = null;
  stopCryptoRefresh();
  state.range = "all";
  state.showAll = false;
  applyCopy(mode);

  for (const button of document.querySelectorAll("[data-mode]")) {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
  }
  $("results").setAttribute("aria-busy", "true");
  if (mode === "forward_paper" || mode === "crypto_paper") {
    startMarket();
    startLiveAccount();
  } else {
    stopMarket();
    stopLiveAccount();
    stopCryptoRefresh();
  }
  $("updated").textContent = "Loading";
  setStatus({ state: "loading", text: `Loading ${MODE_LABELS[mode].toLowerCase()} results` });
  showNotices([]);
  renderPlaceholder("Loading");

  try {
    const [data, decisions] = await Promise.all([loadResults(mode), loadDecisions(mode)]);
    if (request !== state.request) return;
    if (mode === "crypto_paper") await loadCryptoRule();
    state.data = data;
    state.savedTrades = Array.isArray(data.trades) ? data.trades : [];
    state.decisions = decisions;
    renderData(data);
    applyLiveAccount();
    if (mode === "crypto_paper") renderCryptoRule();
    startCryptoRefresh();
  } catch (error) {
    if (request !== state.request) return;
    state.data = null;
    $("updated").textContent = "Update time unavailable";
    setStatus({ state: "error", text: "Results could not be loaded" });
    showNotices([{ text: error.message, error: true }]);
    renderPlaceholder("Unavailable");
    renderEquityChart();
    drawdownChart.update([], "Unavailable");
    renderFills();
  }
  $("results").setAttribute("aria-busy", "false");
}

/* Live market quote for Forward paper and Crypto ventures. This is market data, not a bot result. */

const SP500_REFRESH_MS = 60000;
const CRYPTO_REFRESH_MS = 1000;
let liveBtcPrice = null;
let sp500Timer = 0;

function stopMarket() {
  clearInterval(sp500Timer);
  sp500Timer = 0;
  $("market").hidden = true;
}

function stopSp500() {
  stopMarket();
}

const marketTime = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  hour: "numeric",
  minute: "2-digit",
});
const cryptoTime = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
});

function drawSp500Chart(points, previousClose, rising) {
  const host = $("sp500-chart");
  host.replaceChildren();
  if (points.length < 2) {
    host.append(
      element(
        "p",
        "chart-empty",
        state.mode === "crypto_paper"
          ? "Today's Bitcoin chart will appear when prices are available."
          : "Today's S&P 500 chart will appear when prices are available."
      )
    );
    return;
  }
  const width = host.clientWidth || 600;
  const height = host.clientHeight || 220;
  const prices = points.map((point) => point.price);
  const low = Math.min(previousClose, ...prices);
  const high = Math.max(previousClose, ...prices);
  const pad = (high - low) * 0.12 || 1;
  const min = low - pad;
  const max = high + pad;
  const ticks = niceTicks(min, max, 4);
  const tickLabels = ticks.map((tick) => tick.toLocaleString("en-US", { maximumFractionDigits: 0 }));
  const left = Math.max(...tickLabels.map((text) => text.length)) * 7 + 12;
  const right = width - 12;
  const top = 12;
  const bottom = height - 28;
  const x = (index) => left + (index / (points.length - 1)) * (right - left);
  const y = (price) => top + (1 - (price - min) / (max - min)) * (bottom - top);
  const line = points.map((point, index) => `${x(index).toFixed(1)},${y(point.price).toFixed(1)}`);
  const tone = rising ? "up" : "down";
  const root = svg("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": state.mode === "crypto_paper" ? "Bitcoin prices today" : "S&P 500 prices today",
  });

  ticks.forEach((tick, index) => {
    root.append(
      svg("line", { class: "gridline", x1: left, x2: right, y1: y(tick), y2: y(tick) }),
      svg("text", { x: left - 8, y: y(tick) + 4, "text-anchor": "end" }, tickLabels[index])
    );
  });

  const slots = Math.min(points.length, Math.max(2, Math.floor((right - left) / 90)));
  for (let slot = 0; slot < slots; slot += 1) {
    const index = Math.round((slot / (slots - 1)) * (points.length - 1));
    const anchor = slot === 0 ? "start" : slot === slots - 1 ? "end" : "middle";
    root.append(
      svg(
        "text",
        { x: x(index), y: height - 8, "text-anchor": anchor },
        (state.mode === "crypto_paper" ? cryptoTime : marketTime).format(new Date(points[index].time))
      )
    );
  }

  root.append(
    svg("line", {
      class: "sp500-prev",
      x1: left,
      x2: right,
      y1: y(previousClose),
      y2: y(previousClose),
    }),
    svg("polygon", {
      class: `area-sp500 ${tone}`,
      points: `${x(0).toFixed(1)},${bottom} ${line.join(" ")} ${x(points.length - 1).toFixed(1)},${bottom}`,
    }),
    svg("polyline", { class: `line-sp500 ${tone}`, points: line.join(" ") })
  );
  host.append(root);
}

function renderSp500(quote) {
  const rising = quote.change > 0;
  const falling = quote.change < 0;
  setText("sp500-price", quote.price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  const change = `${formatSigned(quote.change, "")} today (${formatSigned(quote.change_pct, "%")})`;
  setText("sp500-change", change, rising ? "positive" : falling ? "negative" : "");
  $("sp500-status").textContent = `Updated ${formatTimestamp(quote.as_of)}`;
  $("sp500-note").textContent =
    `Previous close ${quote.previous_close.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}. ` +
    (state.mode === "crypto_paper"
      ? "This is the live Bitcoin price, not the bot's result. The price and chart refresh about every 2 seconds."
      : "This is the live S&P 500 index, not the bot's result. The bot trades SPY, which tracks this index. The chart refreshes about once a minute.");
  drawSp500Chart(quote.points || [], quote.previous_close, rising);
}

async function loadMarket() {
  const crypto = state.mode === "crypto_paper";
  if (state.mode !== "forward_paper" && !crypto) return;
  $("market").hidden = false;
  try {
    const response = await fetch(crypto ? "api/btc" : "api/sp500", { cache: "no-store" });
    const quote = await response.json();
    if (!response.ok) throw new Error(quote.error || "The market quote could not be loaded.");
    if (state.mode !== "forward_paper" && state.mode !== "crypto_paper") return;
    renderSp500(quote);
    if (crypto && quote.price > 0) {
      liveBtcPrice = quote.price;
      applyLiveAccount();
    }
  } catch {
    if (state.mode !== "forward_paper" && state.mode !== "crypto_paper") return;
    setText("sp500-price", "Unavailable", "unavailable");
    setText("sp500-change", "");
    $("sp500-status").textContent = "Quote unavailable";
    $("sp500-note").textContent = crypto
      ? "The live Bitcoin quote could not be loaded. The bot results below are unchanged."
      : "The live S&P 500 quote could not be loaded. The bot results below are unchanged.";
    $("sp500-chart").replaceChildren(
      element(
        "p",
        "chart-empty",
        crypto ? "Today's Bitcoin chart is unavailable." : "Today's S&P 500 chart is unavailable."
      )
    );
  }
}

function startMarket() {
  stopMarket();
  if (state.mode !== "forward_paper" && state.mode !== "crypto_paper") return;
  loadMarket();
  sp500Timer = setInterval(loadMarket, state.mode === "crypto_paper" ? CRYPTO_REFRESH_MS : SP500_REFRESH_MS);
}

/* Live paper-account value, Forward paper only. Display only; the saved record is unchanged. */

const ACCOUNT_REFRESH_MS = 2000;
const CRYPTO_ACCOUNT_REFRESH_MS = 1000;
let accountTimer = 0;
let liveAccount = null;

function liveMarkedEquity() {
  if (!liveAccount) return null;
  if (
    state.mode === "crypto_paper" &&
    liveBtcPrice > 0 &&
    Number.isFinite(liveAccount.cash) &&
    Number.isFinite(liveAccount.shares)
  ) {
    return Math.round((liveAccount.cash + liveAccount.shares * liveBtcPrice) * 100) / 100;
  }
  return liveAccount.equity;
}
let liveAccountFailed = false;
let liveFillStamp = "";

function stopLiveAccount() {
  clearInterval(accountTimer);
  accountTimer = 0;
  liveAccount = null;
  liveAccountFailed = false;
  liveFillStamp = "";
  $("day-live").hidden = true;
  $("day-live").textContent = "";
}

function viewingLatestDay() {
  return state.days.length > 0 && state.dayIndex === state.days.length - 1;
}

function applyLiveAccount() {
  const liveLine = $("day-live");
  if ((state.mode !== "forward_paper" && state.mode !== "crypto_paper") || !state.data || state.data.status !== "active") {
    liveLine.hidden = true;
    return;
  }
  if (!liveAccount) {
    if (liveAccountFailed && viewingLatestDay()) {
      liveLine.hidden = false;
      liveLine.textContent = "The live paper account value is unavailable. The saved result is unchanged.";
    } else {
      liveLine.hidden = true;
    }
    return;
  }

  const equity = liveMarkedEquity();
  const pnl = profitLoss(equity);
  const pct = (equity / startingCash() - 1) * 100;
  renderPercent("m-strategy", pct);
  renderProfitLoss("m-strategy-pnl", equity);
  setText("r-strategy-pnl", formatSignedMoney(pnl), toneOf(pnl));
  setText("r-equity", formatMoney(equity));
  renderBotPnl(equity);
  if (state.mode === "crypto_paper" && liveAccount.as_of) {
    $("updated").textContent = `Updated ${formatTimestamp(liveAccount.as_of)}`;
  }
  const fills = shownTrades();
  const stamp = fills.map(fillKey).join(";");
  if (stamp !== liveFillStamp) {
    liveFillStamp = stamp;
    setText("m-fills", fills.length.toLocaleString("en-US"));
    renderFills();
    if (viewingLatestDay() && state.days.length) renderDay();
  }
  if (state.data.benchmark_return_pct !== null) {
    renderPercent("r-excess", pct - state.data.benchmark_return_pct, " pp");
  }

  if (!viewingLatestDay()) {
    liveLine.hidden = true;
    return;
  }

  const prior = state.dayIndex === 0 ? startingCash() : state.days[state.dayIndex - 1].equity ?? startingCash();
  const change = equity - prior;
  setText("day-money", `The bot ${moneyResult(change)} this day.`, toneOf(change));
  $("day-total").textContent =
    `Total since the start: ${formatSignedMoney(pnl)}. Account value: ${formatMoney(equity)}.`;

  const holding = [...$("day-log").children].find((item) => item.textContent.startsWith("Holding "));
  if (holding) {
    holding.textContent = state.mode === "crypto_paper"
      ? (liveAccount.shares > 0 ? `Holding ${formatShares(liveAccount.shares)}.` : "Holding cash only.")
      : holdingText(liveAccount.shares, liveAccount.sso_shares || 0);
  }

  liveLine.hidden = false;
  const mark = state.mode === "crypto_paper" && liveBtcPrice > 0 ? liveBtcPrice : liveAccount.price;
  const held = state.mode === "crypto_paper"
    ? (liveAccount.shares > 0
      ? `Holding ${formatShares(liveAccount.shares)}${mark ? ` at ${formatMoney(mark)}` : ""}.`
      : "Holding cash only.")
    : holdingText(liveAccount.shares, liveAccount.sso_shares || 0);
  liveLine.textContent =
    `Live paper account: ${formatMoney(equity)}. ${held} Updated ${localTime.format(new Date(liveAccount.as_of))} (your time).`;
}

async function loadLiveAccount() {
  const crypto = state.mode === "crypto_paper";
  if ((state.mode !== "forward_paper" && !crypto) || document.hidden) return;
  try {
    const response = await fetch(crypto ? "api/crypto-account" : "api/account", { cache: "no-store" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "The paper account could not be loaded.");
    if (state.mode !== "forward_paper" && state.mode !== "crypto_paper") return;
    if (!(payload.equity > 0) || !Number.isFinite(payload.shares) || (!crypto && payload.sso_shares != null && !Number.isFinite(payload.sso_shares))) {
      throw new Error("The paper account value could not be read.");
    }
    if (crypto && !Array.isArray(payload.fills) && Array.isArray(liveAccount?.fills)) {
      payload.fills = liveAccount.fills;
    }
    liveAccount = payload;
    liveAccountFailed = false;
    applyLiveAccount();
  } catch {
    if (state.mode !== "forward_paper" && state.mode !== "crypto_paper") return;
    if (!liveAccount) liveAccountFailed = true;
    applyLiveAccount();
  }
}

function startLiveAccount() {
  stopLiveAccount();
  if (state.mode !== "forward_paper" && state.mode !== "crypto_paper") return;
  loadLiveAccount();
  accountTimer = setInterval(
    loadLiveAccount,
    state.mode === "crypto_paper" ? CRYPTO_ACCOUNT_REFRESH_MS : ACCOUNT_REFRESH_MS
  );
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && (state.mode === "forward_paper" || state.mode === "crypto_paper")) loadLiveAccount();
  if (!document.hidden && state.mode === "crypto_paper") refreshCryptoResults();
});

const CRYPTO_RESULTS_MS = 5000;
let cryptoResultsTimer = 0;

function stopCryptoRefresh() {
  clearInterval(cryptoResultsTimer);
  cryptoResultsTimer = 0;
}

function startCryptoRefresh() {
  stopCryptoRefresh();
  if (state.mode !== "crypto_paper") return;
  cryptoResultsTimer = setInterval(refreshCryptoResults, CRYPTO_RESULTS_MS);
}

async function refreshCryptoResults() {
  if (state.mode !== "crypto_paper" || document.hidden || !state.data) return;
  const request = state.request;
  try {
    const [data, decisions] = await Promise.all([loadResults("crypto_paper"), loadDecisions("crypto_paper"), loadCryptoRule()]);
    if (request !== state.request || state.mode !== "crypto_paper") return;
    renderCryptoRule();
    const sameSnapshot = data.updated_at === state.data.updated_at && data.strategy_version === state.data.strategy_version;
    const sameDecisions = JSON.stringify(decisions) === JSON.stringify(state.decisions);
    if (sameSnapshot && sameDecisions) return;
    state.data = data;
    state.savedTrades = Array.isArray(data.trades) ? data.trades : [];
    state.decisions = decisions;
    liveFillStamp = "";
    renderData(data);
    applyLiveAccount();
  } catch {
    // Keep the last good result if a refresh fails.
  }
}

const CRYPTO_RULE_KEY = "kestrelCryptoRule";

function rememberedCryptoRule() {
  try {
    const raw = localStorage.getItem(CRYPTO_RULE_KEY);
    const saved = raw ? JSON.parse(raw) : null;
    if (saved && (saved.mode === "btc3" || saved.mode === "aggressive")) return saved;
  } catch {
    // Ignore a blocked or damaged saved rule.
  }
  return null;
}

function rememberCryptoRule(mode, updatedAt) {
  try {
    localStorage.setItem(CRYPTO_RULE_KEY, JSON.stringify({ mode, updated_at: updatedAt || null }));
  } catch {
    // The page can still use the rule returned by the server.
  }
}

async function loadCryptoRule() {
  const remembered = rememberedCryptoRule();
  if (remembered) state.cryptoRule = remembered.mode;
  try {
    const response = await fetch(`api/crypto-mode?ts=${Date.now()}`, { cache: "no-store" });
    const payload = await response.json();
    if (response.ok && (payload.mode === "btc3" || payload.mode === "aggressive")) {
      const remoteTime = Date.parse(payload.updated_at || "") || 0;
      const localTime = Date.parse(remembered?.updated_at || "") || 0;
      if (remembered && remoteTime < localTime && payload.mode !== remembered.mode) return;
      if (state.cryptoRulePending && payload.mode !== state.cryptoRulePending) return;
      state.cryptoRulePending = null;
      state.cryptoRule = payload.mode;
      rememberCryptoRule(payload.mode, payload.updated_at);
    }
  } catch {
    // Keep the saved rule if the switch cannot be read.
  }
}

function renderBotPnl(equity) {
  const botPnl = $("bot-pnl");
  if (state.mode !== "crypto_paper" || !Number.isFinite(equity)) {
    botPnl.hidden = true;
    return;
  }
  const pnl = profitLoss(equity);
  botPnl.hidden = false;
  setText("bot-pnl", `Bot gain or loss: ${formatSignedMoney(pnl)}.`, toneOf(pnl));
}

function renderCryptoRule() {
  const aggressive = state.cryptoRule === "aggressive";
  for (const button of document.querySelectorAll("[data-rule]")) {
    button.setAttribute("aria-pressed", String(button.dataset.rule === state.cryptoRule));
  }
  if (state.cryptoRulePending) {
    $("crypto-rule-note").textContent = "The bot is checking the new rule now.";
  } else {
    $("crypto-rule-note").textContent = aggressive
      ? "The aggressive 5-minute rule is on. Every 5-minute check buys or sells."
      : "The 30-day rule is on. Each check uses the latest completed daily close.";
  }
  if (state.mode !== "crypto_paper") return;
  $("intro").textContent = aggressive
    ? "This run follows Bitcoin only. The aggressive rule holds Bitcoin when the latest completed 5-minute close is above the close from 15 minutes earlier, and otherwise sells to cash. Every 5-minute check buys or sells. It uses almost all of the paper cash, with no leverage. Every figure is simulated. Profit or loss is measured from the crypto account's starting value."
    : "This run follows Bitcoin only. It holds Bitcoin when the latest completed daily close is above the close from 30 days earlier, and otherwise holds cash. It checks through the day, but it does not trade on a few minutes of noise. It uses almost all of the paper cash, with no leverage. Every figure is simulated. Profit or loss is measured from the crypto account's starting value, and the comparison is buying and holding Bitcoin over the same period.";
  $("method-strategy").textContent = aggressive
    ? "Every 5 minutes, hold Bitcoin when its latest completed 5-minute close is above the close from 15 minutes earlier. Otherwise hold cash. Every check buys or sells. If the account is already in that position, it sells and buys again, or buys and sells again, so the interval still trades. Buys use 98% of available cash. Bitcoin is fractional, and the run uses no leverage or shorts."
    : "Hold Bitcoin when its latest completed daily close is above the close from 30 days earlier. Otherwise hold cash. The bot can check through the day, and it trades only when that daily rule changes. Buys use 98% of available cash. Bitcoin is fractional, and the run uses no leverage or shorts.";
  $("method-forward").textContent = aggressive
    ? "Sends practice orders to a separate Alpaca paper account when the 5-minute Bitcoin rule says the position should change, and reports that account's value and fills. The Bitcoin comparison starts with the same amount and holds Bitcoin from the first session."
    : "Sends practice orders to a separate Alpaca paper account when the daily Bitcoin rule changes, and reports that account's value and fills. The Bitcoin comparison starts with the same amount and holds Bitcoin from the first session.";
}

async function chooseCryptoRule(mode) {
  if (state.mode !== "crypto_paper" || (mode !== "btc3" && mode !== "aggressive") || mode === state.cryptoRule) return;
  const label = mode === "aggressive" ? "aggressive 5-minute rule" : "30-day rule";
  if (!confirm(`Switch the paper bot to the ${label}?`)) return;
  $("crypto-rule-note").textContent = "Switching the rule…";
  try {
    const response = await fetch("api/crypto-mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "The rule could not be changed.");
    rememberCryptoRule(mode, payload.updated_at);
    state.cryptoRulePending = mode;
    state.cryptoRule = mode;
    renderCryptoRule();
    $("crypto-rule-note").textContent = "The bot is checking the new rule now.";
  } catch (error) {
    renderCryptoRule();
    $("crypto-rule-note").textContent = error.message;
  }
}

/* Page setup */

const params = new URLSearchParams(location.search);
for (const button of document.querySelectorAll("[data-mode]")) {
  button.addEventListener("click", () => {
    const url = new URL(location.href);
    url.searchParams.set("mode", button.dataset.mode);
    history.replaceState(null, "", url);
    showMode(button.dataset.mode);
  });
}

for (const button of document.querySelectorAll("[data-range]")) {
  button.addEventListener("click", () => {
    state.range = button.dataset.range;
    renderEquityChart();
  });
}

for (const button of document.querySelectorAll("[data-sort]")) {
  button.addEventListener("click", () => {
    const key = button.dataset.sort;
    const direction = state.sort.key === key ? -state.sort.direction : key === "date" ? -1 : 1;
    state.sort = { key, direction };
    renderFills();
  });
}

$("day-previous").addEventListener("click", () => moveDay(-1));
$("day-next").addEventListener("click", () => moveDay(1));

  $("show-all").addEventListener("click", () => {
  state.showAll = !state.showAll;
  renderFills();
});

for (const button of document.querySelectorAll("[data-rule]")) {
  button.addEventListener("click", () => chooseCryptoRule(button.dataset.rule));
}

const navLinks = [...document.querySelectorAll(".rail a")];
const navSections = navLinks.map((link) => document.querySelector(link.hash));
let ignoreScrollUntil = 0;

function setActiveLink(active) {
  for (const link of navLinks) {
    if (link === active) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
}

for (const link of navLinks) {
  link.addEventListener("click", () => {
    setActiveLink(link);
    // Keep the clicked item active while the page scrolls to it.
    ignoreScrollUntil = Date.now() + 1000;
  });
}

addEventListener(
  "scroll",
  () => {
    if (Date.now() < ignoreScrollUntil) return;
    const atEnd = innerHeight + scrollY >= document.documentElement.scrollHeight - 2;
    const line = innerHeight * 0.4;
    const current = navSections.findLastIndex(
      (section) => section.getBoundingClientRect().top <= line
    );
    setActiveLink(navLinks[atEnd ? navLinks.length - 1 : Math.max(0, current)]);
  },
  { passive: true }
);

const requestedMode = params.get("mode");
showMode(Object.hasOwn(DATA_FILES, requestedMode ?? "") ? requestedMode : "forward_paper");
