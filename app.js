"use strict";

const $ = (selector) => document.querySelector(selector);
const number = (value) => value == null ? "—" : new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 1}).format(value);
const percent = (value) => value == null ? "—" : `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
const day = 86_400_000;
const dateValue = (value) => Date.parse(value + "T00:00:00Z");
const singaporeDate = () => new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Singapore"}).format(new Date());
const opened = new Set();
const canvas = $("#chart");
const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Singapore", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const timeLabel = (value) => clock.format(new Date(value));
let liveIndex, liveRadar, demo, indexRequest, radarRequest;
let indexError = "", radarError = "";
let data;
let view = "live";
let range = 30;
let timeline = false;
let hoveredDay = null;
let selectionId = 0;

function node(tag, value = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
}

function sourceLink(label, url) {
  const link = node("a", label + " ↗");
  const parsed = new URL(url, location.href);
  if (parsed.protocol === "https:") link.href = parsed.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function selected(button, active) {
  button.classList.toggle("selected", active);
  button.setAttribute("aria-pressed", String(active));
}

function pillState(status) {
  if (status === "高危预警" || status === "高度贪婪") return "hot";
  if (status === "拥挤观察" || status === "贪婪") return "warm";
  return status === "样本积累中" || status === "数据不足" ? "" : "valid";
}

function monthsBefore(timestamp, months) {
  const date = new Date(timestamp);
  const targetMonth = date.getUTCMonth() - months;
  const lastDay = new Date(Date.UTC(date.getUTCFullYear(), targetMonth + 1, 0)).getUTCDate();
  return Date.UTC(date.getUTCFullYear(), targetMonth, Math.min(date.getUTCDate(), lastDay));
}

function renderComparison(index) {
  const end = index ? dateValue(index.asof) : null;
  const targets = end == null ? [] : [
    end - day, end - 7 * day, monthsBefore(end, 1), monthsBefore(end, 12),
  ];
  const rows = [...(index?.history ?? [])].reverse();
  for (const [position, key] of ["prev", "week", "month", "year"].entries()) {
    const target = targets[position];
    const reading = rows.find(([date]) => dateValue(date) <= target &&
      (key === "prev" || dateValue(date) >= target - 3 * day));
    $(`#score-${key}`).textContent = number(reading?.[1]);
    $(`#date-${key}`).textContent = reading?.[0] ?? "";
  }
  $("#intensity-score").textContent = number(index?.factors?.intensity);
  $("#breadth-score").textContent = number(index?.factors?.breadth);
}

function showTimeline(active) {
  timeline = active;
  hoveredDay = null;
  selected($("#overview-button"), !active);
  selected($("#timeline-button"), active);
  $("#overview-panel").hidden = active;
  $("#timeline-panel").hidden = !active;
  if (active) renderChart();
}

function render() {
  const {score, asof, coverage, topics} = data;
  const isDemo = view === "demo";
  const alertCount = topics.filter((topic) => topic.risk === "高危预警").length;
  const stale = dateValue(singaporeDate()) - dateValue(asof) > 2 * day;
  const status = score == null ? "样本积累中"
    : score >= 80 ? "高度贪婪" : score >= 65 ? "贪婪" : score >= 35 ? "温和" : "低追涨";
  $("#asof").textContent = isDemo ? `模拟日期 · ${asof}`
    : `采样截止 ${asof} · API ${timeLabel(data.fetchedAt)}（UTC+8）`;
  const notice = $("#notice");
  const feed = data.upstream?.social;
  const notices = [];
  if (isDemo) notices.push("演示数据 · 分数、样本和历史曲线均来自模拟观测。");
  else {
    if (stale) notices.push("采样截止日距今超过两天。");
    if (feed === "unconfigured") notices.push("正式社媒样本源待接入。");
    if (feed === "error") notices.push("正式社媒样本源抓取或校验失败。");
    if (!data.upstream.marketCount) notices.push("日线行情源暂不可用。");
  }
  notice.hidden = !notices.length;
  notice.textContent = notices.join(" ");

  $("#score").textContent = number(score);
  $("#index-state").textContent = status;
  $("#index-state").className = ["index-state", pillState(status)].join(" ");
  $("#gauge").style.setProperty("--sweep", `${(score ?? 0) * 1.8}deg`);
  renderComparison(data);
  $("#score-note").textContent = score == null
    ? `${coverage.platforms}/3 个平台可评分。${coverage.xiaohongshu ? "等待第二个平台完成采样。" : "等待小红书达到评分门槛。"}`
    : `${coverage.platforms} 个平台可评分 · 固定篮子 ${coverage.scored}/${coverage.core} 个方向有读数 · ${alertCount} 个高危预警。`;

  const marketFilter = $("#market-filter");
  const oldMarket = marketFilter.value;
  marketFilter.replaceChildren(new Option("全部市场", ""),
    ...[...new Set(topics.map((topic) => topic.group))].map((group) => new Option(group)));
  marketFilter.value = [...marketFilter.options].some((option) => option.value === oldMarket) ? oldMarket : "";
  $("#direction-summary").textContent = alertCount
    ? `${alertCount} 个方向触发高危预警。展开查看代表标的、各平台计数和原帖。`
    : topics.some((topic) => topic.social) ? "当前可评分方向未触发高危预警。" : "等待跨平台样本。展开可查看代表标的与量价。";

  renderDirections();
  renderRadar();
  renderLeads();
  renderSources();
  renderValidation();
  if (timeline) renderChart();
}

function metricCell(value) {
  return node("td", number(value), "metric");
}

function detail(topic) {
  const content = node("td");
  content.colSpan = 5;
  content.append(node("h3", "社媒追涨"));
  const social = topic.social;
  const market = topic.market;
  if (social) {
    content.append(node("p", `关注占比分位 ${number(social.attention)} · 净买入分位 ${number(social.netBuy)} · 买入自述分位 ${number(social.execution)} · 买入表达占买卖表达 ${number(social.buyShare)}%`));
    if (view === "live" && social.evidence.length) {
      const evidence = node("ul");
      const labels = {buy: "买入意向", bought: "买入自述", sell: "卖出意向", sold: "卖出自述"};
      for (const row of social.evidence) {
        const item = node("li", `${row.day} · ${labels[row.intent]} · ${row.summary} `);
        item.append(sourceLink(data.platforms[row.platform].name, row.url));
        evidence.append(item);
      }
      content.append(node("h3", "原帖抽样"), evidence);
    }
  } else {
    content.append(node("p", "暂无达到样本门槛的跨平台读数。"));
  }
  const counts = social?.platforms ?? topic.recent;
  if (counts.length) {
    const list = node("ul");
    for (const row of counts) {
      const baseline = row.baseline ? ` · ${row.baseline} 个基准周` : "";
      list.append(node("li", `${data.platforms[row.platform].name} · ${row.authors} 位作者 · ${row.buy} 条买入表达（其中 ${row.bought} 条称已买入）· ${row.sell} 条卖出表达${baseline}`));
    }
    content.append(list);
  }
  if (topic.history.length) {
    const trend = node("details", "", "topic-history");
    trend.append(node("summary", "近 30 天方向读数"));
    const start = dateValue(data.asof) - 29 * day;
    const values = node("div", "", "history-values");
    for (const [date, score, status] of topic.history.slice().reverse()) {
      if (dateValue(date) >= start) values.append(node("p", `${date}　${number(score)} 分　${status}`));
    }
    if (!values.childElementCount) values.append(node("p", "近 30 天暂无可比读数。"));
    trend.append(values);
    content.append(trend);
  }
  content.append(node("h3", "代表标的与量价"));
  const instrument = node("p");
  if (view === "live") {
    instrument.append(sourceLink(topic.label, "https://finance.yahoo.com/quote/" + encodeURIComponent(topic.symbol) + "/history/"));
  } else {
    instrument.textContent = topic.label;
  }
  instrument.append(market ? ` · ${market.date} 收盘 · 20 日 ${percent(market.return20)} · 距 50 日均线 ${percent(market.ma50)} · 量比 ${market.volumeRatio.toFixed(2)} 倍`
    : " · 暂无足够的复权收盘与成交量历史。");
  content.append(instrument);
  if (topic.quote) {
    content.append(node("p", `最新报价 ${quoteLabel(topic.quote)} · ${timeLabel(topic.quote.time)}（UTC+8）`));
  }

  return content;
}

function renderDirections() {
  const group = $("#market-filter").value;
  const query = $("#search").value.trim().toLocaleLowerCase();
  const leads = new Map(data.leads.map((lead, index) => [lead.topic, index]));
  const order = {"高危预警": 0, "拥挤观察": 1, "常规观察": 2, "数据不足": 3};
  const topics = data.topics.filter((topic) =>
    (!group || topic.group === group) &&
    [topic.name, topic.symbol, topic.label, topic.group].some((word) => word.toLocaleLowerCase().includes(query)));
  topics.sort((a, b) => order[a.risk] - order[b.risk] ||
    (b.social?.score ?? -1) - (a.social?.score ?? -1) ||
    (leads.get(a.id) ?? data.leads.length) - (leads.get(b.id) ?? data.leads.length) ||
    (b.market?.score ?? -1) - (a.market?.score ?? -1));
  const rows = document.createDocumentFragment();
  for (const topic of topics) {
    const row = node("tr");
    const name = node("td", "", "topic-cell");
    name.append(node("strong", topic.name), node("small", `${topic.group} · ${topic.symbol}`));
    const status = node("td");
    status.append(node("span", topic.risk, "pill " + pillState(topic.risk)));
    const action = node("td");
    const toggle = node("button", "", "row-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-label", `查看${topic.name}明细`);
    toggle.setAttribute("aria-controls", "topic-" + topic.id);
    action.append(toggle);
    row.append(name, metricCell(topic.social?.score), metricCell(topic.market?.score), status, action);
    const expanded = node("tr", "", "row-detail");
    expanded.id = "topic-" + topic.id;
    expanded.append(detail(topic));
    function setOpen(active) {
      expanded.hidden = !active;
      toggle.textContent = active ? "收起" : "详情";
      toggle.setAttribute("aria-expanded", String(active));
    }
    toggle.addEventListener("click", () => {
      const active = !opened.has(topic.id);
      if (active) opened.add(topic.id);
      else opened.delete(topic.id);
      setOpen(active);
    });
    setOpen(opened.has(topic.id));
    rows.append(row, expanded);
  }
  $("#directions-body").replaceChildren(rows);
  $("#empty-directions").hidden = topics.length > 0;
}

function renderRadar() {
  const panel = $("#radar");
  panel.hidden = view === "demo";
  if (panel.hidden) return;
  const radar = liveRadar;
  const groups = new Map();
  for (const row of radar?.items ?? []) {
    if (!groups.has(row.topic)) groups.set(row.topic, []);
    groups.get(row.topic).push(row);
  }
  const topics = [...groups].sort((a, b) => {
    const platforms = (rows) => new Set(rows.map((item) => item.platform)).size;
    return platforms(b[1]) - platforms(a[1]) || b[1].length - a[1].length;
  });
  $("#radar-list").replaceChildren(...topics.map(([name, rows]) => {
    const article = node("article", "", "lead");
    const platformNames = [...new Set(rows.map((item) => radar.platforms[item.platform].name))];
    article.append(node("p", platformNames.join(" · ") + " · " + rows.length + " 条线索", "label"), node("h3", name));
    const links = node("ul", "", "radar-links");
    for (const row of rows.slice(0, 4)) {
      const entry = node("li");
      entry.append(sourceLink(`${row.date.slice(5)} · ${row.title}`, row.url));
      links.append(entry);
    }
    article.append(links);
    return article;
  }));
  const coverage = Object.values(radar?.sources ?? {}).filter((source) => source.status === "ok").length;
  $("#radar-note").textContent = radarError || (radar
    ? topics.length ? "最新热榜的投资讨论。正式预警使用独立发帖者的买卖表达与量价数据。"
      : coverage ? "本轮可用热榜中暂无匹配的投资话题。" : "本轮没有可用热榜。"
    : "正在抓取当前热榜。");
  const labels = {ok: "已抓取", error: "抓取失败", stale: "热榜过期", unconfigured: "自动热榜待接入"};
  const status = Object.entries(radar?.sources ?? {}).map(([id, source]) =>
    `${radar.platforms[id].name} ${labels[source.status]}${source.updatedAt ? ` ${timeLabel(source.updatedAt)}` : ""}${source.status === "ok" ? `（${source.hits} 条）` : ""}`);
  $("#radar-status").textContent = radar ? `抓取 ${timeLabel(radar.fetchedAt)}（UTC+8） · ${status.join(" · ")}` : "";
}

function quoteLabel(quote) {
  return `${new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 6}).format(quote.price)} ${quote.currency ?? ""}`.trim();
}

function renderLeads() {
  const available = data.topics.filter((topic) => topic.quote)
    .sort((a, b) => (b.market?.score ?? -1) - (a.market?.score ?? -1));
  $("#leads-note").textContent = view === "demo" ? "切换至实际观测查看最新报价。"
    : available.length ? "代表标的最新可用报价，按量价热度排序。时刻为行情源报告时间。"
      : "本轮未取得可显示的代表标的报价。";
  $("#lead-list").replaceChildren(...available.slice(0, 6).map((topic) => {
    const article = node("article", "", "lead");
    article.append(node("p", topic.label, "label"),
      node("h3", quoteLabel(topic.quote)), node("p", `${timeLabel(topic.quote.time)}（UTC+8）`),
      sourceLink("行情来源", "https://finance.yahoo.com/quote/" + encodeURIComponent(topic.symbol) + "/"));
    return article;
  }));
  const candidates = data.candidates.map((item) =>
    `${item.name}（${item.platforms.map((key) => data.platforms[key].name).join("、")}）`);
  $("#candidates").textContent = candidates.length ? candidates.join(" · ") : "暂无达到跨平台样本门槛的新方向。";
}

function renderSources() {
  $("#sources-list").replaceChildren(...Object.entries(data.platforms).map(([id, platform]) => {
    const item = node("article", "", "source-card");
    const stats = data.sources[id];
    item.append(node("h3", platform.name));
    item.append(node("p", stats.latest
      ? `最近 ${stats.latest} · ${stats.days}/7 个有效日 · ${stats.authors} 位作者 · ${stats.baseline}/12 个基准周`
      : "尚无可用的完整采样批次。"));
    if (view === "live") item.append(sourceLink("打开平台", platform.url));
    return item;
  }));
}

function renderValidation() {
  const table = $("#validation tbody");
  table.replaceChildren(...data.validation.map((item) => {
    const row = node("tr");
    for (const value of [item.state, item.count, percent(item.return20), percent(item.worst20)]) {
      row.append(node("td", value));
    }
    return row;
  }));
  $("#validation table").hidden = data.validation.length === 0;
  $("#validation-empty").hidden = data.validation.length > 0;
}

function chartPoints() {
  const end = dateValue(data.asof);
  const start = range === "year" ? monthsBefore(end, 12) : end - (range - 1) * day;
  return {start, end, rows: data.history.filter(([date]) => dateValue(date) >= start)};
}

function renderChart() {
  if (!data) return;
  const {start, end, rows} = chartPoints();
  const empty = rows.length === 0;
  canvas.hidden = empty;
  $("#chart-empty").hidden = !empty;
  $("#history-details").hidden = empty;
  $("#history-values").replaceChildren(...rows.slice().reverse().map(([date, value]) => node("div", `${date}　${number(value)}`)));
  if (!empty) drawChart(start, end, rows);
}

function drawChart(start, end, rows) {
  const {width, height} = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  const left = 31, right = width - 9, top = 7, bottom = height - 23;
  const x = (time) => left + (time - start) / (end - start) * (right - left);
  const y = (score) => bottom - score / 100 * (bottom - top);
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillStyle = "#e8f2fd";
  ctx.fillRect(left, top, right - left, y(75) - top);
  ctx.lineWidth = 1;
  for (const tick of [0, 25, 50, 75, 100]) {
    ctx.strokeStyle = "#d8d8d8";
    ctx.beginPath();
    ctx.moveTo(left, y(tick));
    ctx.lineTo(right, y(tick));
    ctx.stroke();
    ctx.fillStyle = "#666666";
    ctx.fillText(String(tick), 0, y(tick) + (tick === 100 ? 5 : 3));
  }
  for (const [ratio, align] of [[0, "left"], [.5, "center"], [1, "right"]]) {
    const time = start + ratio * (end - start);
    ctx.textAlign = align;
    ctx.fillText(new Date(time).toISOString().slice(5, 10), x(time), height - 4);
  }
  ctx.textAlign = "left";
  ctx.strokeStyle = "#0071e3";
  ctx.fillStyle = "#0071e3";
  ctx.lineWidth = 2;
  let previous = -Infinity;
  ctx.beginPath();
  for (const [date, value] of rows) {
    const time = dateValue(date);
    if (time - previous > day) ctx.moveTo(x(time), y(value));
    else ctx.lineTo(x(time), y(value));
    previous = time;
  }
  ctx.stroke();
  for (const [date, value] of rows) {
    ctx.beginPath();
    ctx.arc(x(dateValue(date)), y(value), 2, 0, Math.PI * 2);
    ctx.fill();
  }
  if (hoveredDay != null) {
    const time = start + hoveredDay * (end - start);
    const closest = rows.reduce((a, b) => Math.abs(dateValue(a[0]) - time) <= Math.abs(dateValue(b[0]) - time) ? a : b);
    ctx.fillStyle = "#101010";
    ctx.fillRect(Math.min(Math.max(x(dateValue(closest[0])) - 65, 0), width - 128), 5, 128, 24);
    ctx.fillStyle = "#fff";
    ctx.fillText(`${closest[0]}  ${number(closest[1])}`, Math.min(Math.max(x(dateValue(closest[0])) - 57, 8), width - 120), 21);
  }
  const [lastDate, lastValue] = rows[rows.length - 1];
  const period = range === "year" ? "一年" : `${range} 天`;
  canvas.setAttribute("aria-label", `过去 ${period}主指数走势。最近读数 ${lastDate}，${number(lastValue)} 分。`);
}

function renderUnavailable() {
  $("#asof").textContent = indexError ? "实际观测暂不可用" : "正在请求采集服务";
  $("#index-state").textContent = indexError ? "暂不可用" : "抓取中";
  $("#index-state").className = "index-state";
  $("#score").textContent = "—";
  $("#gauge").style.setProperty("--sweep", "0deg");
  renderComparison(null);
  $("#score-note").textContent = indexError || "等待采集 API 返回。";
  $("#notice").hidden = true;
  canvas.hidden = true;
  $("#chart-empty").hidden = false;
  $("#history-details").hidden = true;
  $("#history-values").replaceChildren();
  $("#directions-body").replaceChildren();
  $("#empty-directions").hidden = true;
  $("#direction-summary").textContent = indexError ? "采集服务恢复后显示方向读数。" : "正在请求方向数据。";
  $("#leads-note").textContent = indexError ? "行情读取暂不可用。" : "正在请求行情。";
  $("#lead-list").replaceChildren();
  $("#candidates").textContent = "等待正式社媒样本。";
  $("#sources-list").replaceChildren();
  $("#validation tbody").replaceChildren();
  $("#validation table").hidden = true;
  $("#validation-empty").hidden = false;
  renderRadar();
}

const base = document.querySelector('meta[name="bfm-api-base"]').content.trim();
const unavailable = location.protocol === "file:"
  ? "请通过 BFM 采集服务打开页面。"
  : !base && location.hostname.endsWith(".github.io")
    ? "此站点尚未配置采集 API。"
    : "采集 API 连接失败，稍后将自动重试。";

async function requestLive(path) {
  if (location.protocol === "file:" || (!base && location.hostname.endsWith(".github.io"))) {
    throw new Error(unavailable);
  }
  const response = await fetch(new URL(`${base.replace(/\/$/, "")}/api/${path}`, location.href), {
    cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(90_000),
  });
  if (!response.ok) throw new Error(`API ${response.status}`);
  return response.json();
}

function refreshIndex() {
  if (view !== "live" || indexRequest) return indexRequest;
  indexError = "";
  indexRequest = requestLive("index").then((value) => {
    if (!Array.isArray(value.topics) || !value.fetchedAt || !value.upstream) throw new Error("Invalid index");
    liveIndex = value;
  }).catch(() => {
    liveIndex = undefined;
    indexError = unavailable;
  }).finally(() => {
    indexRequest = undefined;
    if (view === "live") {
      data = liveIndex;
      if (data) render();
      else renderUnavailable();
    }
  });
  return indexRequest;
}

function refreshRadar() {
  if (view !== "live" || radarRequest) return radarRequest;
  radarError = "";
  radarRequest = requestLive("radar").then((value) => {
    if (!Array.isArray(value.items) || !value.fetchedAt || !value.sources || !value.platforms) throw new Error("Invalid radar");
    liveRadar = value;
  }).catch(() => {
    liveRadar = undefined;
    radarError = unavailable;
  }).finally(() => {
    radarRequest = undefined;
    if (view === "live") renderRadar();
  });
  return radarRequest;
}

async function refreshLive() {
  const button = $("#refresh-live");
  button.disabled = true;
  try {
    await Promise.all([refreshIndex(), refreshRadar()]);
  } finally {
    button.disabled = false;
  }
}

function loadDemo() {
  const cached = window.BFM_SNAPSHOTS?.demo;
  if (cached) return Promise.resolve(cached);
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "./data/demo.js";
    script.onload = () => {
      script.remove();
      const value = window.BFM_SNAPSHOTS?.demo;
      if (value) resolve(value);
      else reject(new Error("Missing demonstration"));
    };
    script.onerror = () => {
      script.remove();
      reject(new Error("Could not load demonstration"));
    };
    document.head.append(script);
  });
}

async function changeView(next) {
  const selection = ++selectionId;
  if (next === "demo") {
    try {
      demo ??= await loadDemo();
    } catch (error) {
      if (selection === selectionId) {
        $("#notice").hidden = false;
        $("#notice").textContent = "演示数据加载失败。";
      }
      return;
    }
  }
  if (selection !== selectionId) return;
  view = next;
  data = next === "demo" ? demo : liveIndex;
  opened.clear();
  hoveredDay = null;
  selected($("#live-button"), next === "live");
  selected($("#demo-button"), next === "demo");
  $("#refresh-live").hidden = next === "demo";
  if (data) render();
  else renderUnavailable();
  if (next === "live") await refreshLive();
}

$("#live-button").addEventListener("click", () => changeView("live"));
$("#demo-button").addEventListener("click", () => changeView("demo"));
$("#refresh-live").addEventListener("click", refreshLive);
$("#overview-button").addEventListener("click", () => showTimeline(false));
$("#timeline-button").addEventListener("click", () => showTimeline(true));
if (location.protocol !== "file:" && (base || !location.hostname.endsWith(".github.io"))) {
  setInterval(() => { if (!document.hidden) refreshRadar(); }, 60_000);
  setInterval(() => { if (!document.hidden) refreshIndex(); }, 120_000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && view === "live") refreshLive();
  });
}
$("#search").addEventListener("input", () => { if (data) renderDirections(); });
$("#market-filter").addEventListener("change", () => { if (data) renderDirections(); });
$("#ranges").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-range]");
  if (!button) return;
  range = button.dataset.range === "year" ? "year" : Number(button.dataset.range);
  hoveredDay = null;
  $("#ranges").querySelectorAll("button").forEach((item) => selected(item, item === button));
  renderChart();
});
canvas.addEventListener("pointermove", (event) => {
  if (!data || !timeline || canvas.hidden) return;
  const {start, end, rows} = chartPoints();
  hoveredDay = (event.offsetX - 31) / Math.max(1, canvas.clientWidth - 40);
  drawChart(start, end, rows);
});
canvas.addEventListener("pointerleave", () => {
  if (!data || !timeline || canvas.hidden) return;
  hoveredDay = null;
  const {start, end, rows} = chartPoints();
  drawChart(start, end, rows);
});
new ResizeObserver(() => {
  if (!data || !timeline || canvas.hidden) return;
  const {start, end, rows} = chartPoints();
  drawChart(start, end, rows);
}).observe(canvas);
changeView("live");
