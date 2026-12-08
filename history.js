(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);
  const number = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 1});
  const percent = new Intl.NumberFormat("zh-CN", {
    style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero",
  });
  const canvas = $("#attention-chart");
  let report, pending;

  function renderRows(selector, rows) {
    $(selector).replaceChildren(...rows.map((values) => {
      const row = document.createElement("tr");
      for (const value of values) {
        const field = document.createElement("td");
        field.textContent = value;
        row.append(field);
      }
      return row;
    }));
  }

  function draw() {
    const {width, height} = canvas.getBoundingClientRect();
    if (!report || width < 50 || height < 55) return;
    const scale = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);
    const left = 35, right = width - 12, top = 14, bottom = height - 23;
    const x = (i) => left + i / Math.max(1, report.days.length - 1) * (right - left);
    const y = (score) => bottom - score / 100 * (bottom - top);
    ctx.strokeStyle = "#d8d8d8";
    ctx.fillStyle = "#666";
    ctx.font = "11px sans-serif";
    for (const tick of [0, 25, 50, 75, 100]) {
      const pos = y(tick);
      ctx.beginPath();
      ctx.moveTo(left, pos);
      ctx.lineTo(right, pos);
      ctx.stroke();
      ctx.fillText(String(tick), 2, pos + 4);
    }
    ctx.fillText(report.start, left, height - 3);
    ctx.textAlign = "right";
    ctx.fillText(report.end, right, height - 3);
    ctx.strokeStyle = "#0071e3";
    ctx.fillStyle = "#0071e3";
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    let connected = false;
    report.days.forEach((row, i) => {
      if (row.score == null) {
        connected = false;
        return;
      }
      if (connected) ctx.lineTo(x(i), y(row.score));
      else ctx.moveTo(x(i), y(row.score));
      connected = true;
    });
    ctx.stroke();
    report.days.forEach((row, i) => {
      if (row.score == null) return;
      if (report.days[i - 1]?.score != null || report.days[i + 1]?.score != null) return;
      ctx.fillRect(x(i) - 1.5, y(row.score) - 1.5, 3, 3);
    });
  }

  function updateTopics() {
    const selected = report.days.find((row) => row.date === $("#attention-date").value);
    if (!selected) return;
    const rows = [...report.topics].sort((a, b) => selected.directions[b.id] - selected.directions[a.id]);
    renderRows("#topic-attention", rows.map(({id, name, symbol}) => [
      name, number.format(selected.directions[id]), symbol,
    ]));
  }

  function updateReview() {
    const rows = report.backtest.filter((event) => event.topic === $("#backtest-topic").value);
    $("#backtest-table").hidden = !rows.length;
    $("#backtest-status").hidden = !!rows.length;
    $("#backtest-status").textContent = report.marketSymbols.length
      ? "这个信号暂时没有足够的后续行情可复盘。"
      : "本轮没有取得可用的历史行情，关注度读数可以查看。";
    renderRows("#backtest-data", rows.map((row) => [
      row.symbol, row.state, row.count, percent.format(row.return20 / 100), percent.format(row.worst20 / 100),
    ]));
  }

  async function load() {
    const status = $("#report-status");
    status.textContent = "正在读取微博和知乎的历史归档结果。";
    try {
      const response = await fetch("./data/attention.json", {cache: "no-cache"});
      if (response.status === 404) {
        status.textContent = "历史报告尚未发布。回填任务成功后，这里会显示两平台的真实读数。";
        return;
      }
      if (!response.ok) throw new Error(String(response.status));
      const result = await response.json();
      const available = result.days.filter((row) => row.score != null);
      if (!available.length) {
        status.textContent = "两平台历史覆盖暂未满足计算门槛。";
        return;
      }
      report = result;
      const newest = available.at(-1);
      $("#latest-score").textContent = number.format(newest.score);
      $("#latest-date").textContent = newest.date;
      $("#period").textContent = `${report.start} 至 ${report.end} · ${report.scoredDays}/${report.days.length} 天可评分`;
      const zhihuBoard = report.archiveDiagnostics?.zhihuSelected === "questions" ? "知乎热门话题" : "知乎热搜";
    $("#coverage").textContent = `有效榜单 · 微博 ${report.coverage.weibo.inWindow} 天 · ${zhihuBoard} ${report.coverage.zhihu.inWindow} 天`;
      $("#attention-date").replaceChildren(...[...available].reverse().map(({date}) => new Option(date, date)));
      $("#backtest-topic").replaceChildren(new Option("总体关注度", "overall"),
        ...report.topics.map(({id, name}) => new Option(name, id)));
      $("#report").hidden = false;
      status.hidden = true;
      updateTopics();
      updateReview();
      draw();
    } catch (error) {
      status.textContent = "历史数据暂时无法读取。";
    }
  }

  $("#attention-date").addEventListener("change", updateTopics);
  $("#backtest-topic").addEventListener("change", updateReview);
  new ResizeObserver(draw).observe(canvas);
  window.BFMHistory = {
    show() {
      if (report) {
        draw();
      } else if (!pending) {
        pending = load().finally(() => { pending = undefined; });
      }
    },
  };
})();
