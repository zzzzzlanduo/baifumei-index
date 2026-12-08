# 白富美指数

白富美指数观察中文社媒上的散户追涨。它看两件事：**整体追涨有多普遍，以及买入表达集中在哪些方向。** 当跨平台买入表达达到预警阈值，代表标的的量价也出现过热，页面会提示优先核对该方向。

「白富美」是对赶到热门行情的追涨者的戏称。指数以公开投资帖里的行为为观测对象，按主题、平台和采样日统计。

## 页面提供什么

| 模块 | 可以看到什么 |
| --- | --- |
| 主指数 | 0–100 分的总体读数，以及上次有效读数和一周、一个月、一年前的观测。时间线可切换 30 天、90 天和一个日历年。 |
| 方向监测 | 各方向的追涨分、量价热度和预警状态。展开可查看代表标的、各平台的买卖表达计数、历史读数和样本原帖。 |
| 社媒雷达 | 热榜中的投资话题与原始链接，用于发现新方向。页面标明抓取时间、平台状态和行情时间。 |
| 历史复盘 | 按信号状态查看样本数、信号发生后的 20 个交易日收益中位数，以及区间内最差收盘收益的中位数。 |

**数据接入情况。** 项目默认从 NewsNow 请求微博和知乎热榜，从 Yahoo Finance 请求代表标的行情。小红书热榜需要提供该来源的兼容实例。正式指数另需接入带作者匿名标识和买卖标签的公开帖样本源。主指数在小红书和至少一个其他平台满足采样与历史门槛后发布。样本不足时，实际观测会显示当前覆盖情况。随附的「演示」可用于预览完整界面，读数来自合成样本。

## 编制方法

采样以新加坡时间（UTC+8）为准。正式指数按最近七个已完成的自然日计算。各平台独立计算历史分位，再在满足门槛的平台间等权合成。

| 项目 | 口径 |
| --- | --- |
| 样本门槛 | 单个平台最近七天至少有五个有效采样日，最新有效日距观测截止日最多两天。有效日须至少有 40 条去重后的合格记录。同一采样序列的过去 12 个互不重叠的七日窗口中，至少有八个有效历史窗口。 |
| 方向追涨分 | 每个参与评分的平台须有至少八位独立作者讨论该方向，且至少两个平台达标。关注占比、净买入表达、买入自述分别占 40%、45%、15%。关注占比为该方向记录数除以该平台合格记录总数。净买入使用买入表达数减卖出表达数，买入自述使用 `bought` 记录数，两者各除以该方向记录数加 10。三项均转为各自的历史分位后合成。 |
| 主指数 | **70% 追涨强度 + 30% 追涨广度。** 强度覆盖全部合格投资帖，以净买入分位和买入自述分位按 70% 和 30% 合成。某平台净买入为零或为负时，该平台强度至多为 50。广度是固定篮子里追涨分达到 75 的方向比例，市场间等权，市场内方向等权。 |
| 量价热度 | 将代表标的的 20 日收益、距 50 日均线的距离、5 日与 20 日平均成交量之比转为历史分位，权重为 40%、35%、25%。基准使用 60–252 个既往因子值。行情因子取观测截止日之前的复权收盘与成交量。 |
| 高危预警 | 方向追涨分至少 80，净买入分位至少 75，买入表达占买卖表达至少 60%，且至少两个平台各有三位作者表达买入。代表标的还须同时满足量价热度至少 75、20 日收益为正。追涨分达到 75 且其余条件尚未集齐时，标为「拥挤观察」。 |
| 新方向 | 社媒雷达从当前热榜识别投资相关主题。正式样本中，未列入配置的主题若在至少两个有效平台上各有三位独立作者讨论，会进入候选列表。 |
| 历史复盘 | 从信号日后的首个可用交易日收盘起算，观察随后 20 个交易日收益和区间最低收盘收益。同一代表标的的复盘窗口互不重叠。 |

方向及其代表标的定义在 [`data/config.json`](data/config.json)。平台的搜索入口、排序方式或查询词发生变化时，用新的 `series` 重新积累基线，以便区分不同口径的数据。热榜用于发现题材，正式追涨分使用标准化帖文样本。买入成交采用发帖者自述。

## 本地运行

在项目根目录执行以下命令。Python 版本需为 3.9 或以上。

```bash
python3 -B scripts/serve.py
```

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。没有正式样本源时，也可以点击「演示」查看概览、时间线、方向详情和复盘。

页面打开后分别请求 `/api/radar` 和 `/api/index`。保持页面打开时，热榜每 60 秒检查一次更新，报价与指数每 120 秒检查一次更新。超过两小时的热榜会标为过期。报价显示行情源报告的时间，正式指数使用已完成的采样日。

## 部署到 GitHub Pages

GitHub Pages 托管静态界面，Render 上的 Python 服务负责抓取和计算。

1. **上传项目。** 创建 `baifumei-index` 仓库，将本目录的内容推送到 `main`。仓库根目录包含 `index.html`、`render.yaml` 和隐藏目录下的 `.github/workflows/pages.yml`。
2. **部署采集服务。** 在 Render 的「新建 → Blueprint」中连接该仓库的 `main` 分支。部署完成后复制分配的 HTTPS 地址。访问其 `/healthz` 检查服务是否启动，再看 `/api/radar` 中各平台的 `sources` 和 `/api/index` 中的 `upstream`。 [Render 控制台](https://dashboard.render.com/) · [Blueprint 文档](https://render.com/docs/infrastructure-as-code)
3. **配置页面。** 在 GitHub 仓库的「设置 → Secrets and variables → Actions → Variables」创建仓库变量 `BFM_API_BASE`，值填第 2 步的 HTTPS 地址，末尾省略 `/api`。在「设置 → Pages」把发布来源选为 `GitHub Actions`。 [仓库变量说明](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-variables) · [Pages 发布说明](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)
4. **发布。** 在「Actions → Deploy BFM to GitHub Pages」手动运行工作流，选择 `main`。成功后打开部署记录中的网址。默认地址为 `https://<GitHub 用户名>.github.io/baifumei-index/`。

<details>
<summary>首次通过终端上传</summary>

在项目根目录执行以下命令，把 `YOUR-USERNAME` 换成实际的 GitHub 用户名。以下命令适用于本地尚未初始化、远程为空的仓库。

```bash
git init -b main
git add .
git commit -m "初始化白富美指数"
git remote add origin https://github.com/YOUR-USERNAME/baifumei-index.git
git push -u origin main
```

</details>

Render 的构建命令、启动命令和健康检查路径写在 [`render.yaml`](render.yaml)。免费服务空闲时会休眠，首次访问可能需要等它启动。 [Render 免费服务说明](https://render.com/docs/free)

| Render 环境变量 | 用途 |
| --- | --- |
| `BFM_SOCIAL_FEED_URL` | 正式样本源的 HTTPS 地址。返回 JSON 数组，包含评分和历史对比所需的日批次。网址及采集凭据留在服务端。 |
| `BFM_NEWSNOW_URL` | 可选。NewsNow 兼容实例的地址，默认使用公共实例。 |
| `BFM_XIAOHONGSHU_SOURCE` | 可选。兼容实例所提供的小红书热榜来源编号，与 `BFM_NEWSNOW_URL` 配套。 |
| `BFM_ALLOWED_ORIGIN` | 可选。允许浏览器读取 API 的站点来源，如 `https://<GitHub 用户名>.github.io`。只填来源，省略仓库路径。 |

## 接入正式样本

采集服务每天按固定入口、查询词、排序方式与采样时点记录公开投资帖。正式接口返回批次数组，下面展示其中一个批次的结构。例子只演示字段格式。

```json
{
  "platform": "xiaohongshu",
  "day": "2026-12-08",
  "series": "broad-investing-v1",
  "complete": true,
  "items": [
    {
      "author": "sample-opaque-id",
      "topic": "gold",
      "intent": "bought",
      "url": "https://www.xiaohongshu.com/explore/example",
      "summary": "自述加仓黄金 ETF",
      "duplicate": "sample-original-content-id"
    }
  ]
}
```

- **批次。** `platform` 支持 `xiaohongshu`、`weibo` 和 `zhihu`。同一平台和日期最多一条完整批次。未完成的采样用 `complete: false`。建议保留至少 450 天的日批次，以便复算近一年的读数。
- **作者和去重。** `author` 用平台内稳定的匿名键。同一平台每个主题在七日窗口内按作者去重，跨平台转载可用相同的 `duplicate` 标记。对外证据只展示汇总计数、原帖链接及简短摘要。
- **方向。** `topic` 填配置中的方向编号、归并后的候选词，或留空以归入其他投资讨论。同义词应归入同一方向。
- **买卖表达。** `buy`、`bought` 分别表示买入意向和买入自述，`sell`、`sold` 分别表示卖出意向和卖出自述。`neutral` 为中性投资讨论。`news`、`ad`、`ignore` 用于标记资讯转述、广告及其他应排除的内容，例如消费晒单。

可把批次数组的每个对象保存为一行 JSON，在本地复算或生成演示。

```bash
python3 -B scripts/update.py --observations /path/to/private_batches.jsonl --fetch-quotes --out /tmp/baifumei-review.json
python3 -B scripts/demo.py
```

`--asof YYYY-MM-DD` 指定观测截止日，默认使用 UTC+8 的昨天。也可用 `--quotes` 提供本地日线文件。其格式为按证券代码索引的 `[日期, 复权收盘价, 成交量]` 数组。

## 参考资料

- 热榜接口和跨平台主题发现。 [NewsNow](https://github.com/newsnext/newsnow) · [TrendRadar](https://github.com/sansan0/TrendRadar)
- 微博和知乎热搜的历史归档。 [微博热搜](https://github.com/justjavac/weibo-trending-hot-search) · [知乎热搜](https://github.com/justjavac/zhihu-trending-top-search)
- 多因子情绪指标与历史读数呈现。 [Alternative.me 恐贪指数](https://alternative.me/crypto/fear-and-greed-index/) · [恐贪历史快照](https://github.com/JakeLaoyu/fear-greed-index)
- 散户讨论、入场表达与市场证据的观察框架。 [RoughSoul 散户情绪](https://roughsoul.space/retail-sentiment/)
