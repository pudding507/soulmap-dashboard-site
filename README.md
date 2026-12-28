# SoulMap 线上看板

每日自动刷新的静态看板。直连 MySQL 抓数，渲染成单文件 HTML，发布到 Cloudflare Pages。

## 仓库结构

```
fetch_sql.py                 # 抓数:直连 MySQL 跑卡的 SQL → raw_metrics.json
                             #   (SQL 原文仍从 Metabase API 读,Metabase 只当存储)
fetch_metabase.py            # 旧路径:走 Metabase API 抓数。保留未删,退回去时用
render_dashboard.py          # 渲染:raw_metrics.json → site/index.html(内嵌 Chart.js)
scheduled_refresh.sh         # 定时入口:抓数 → 渲染 → push → Lark 播报
com.soulmap.dashboard.refresh.plist   # launchd 调度(一天 5 轮)
push_card.py                 # 本地 SQL ↔ Metabase 卡片(--diff / --push)
cards_map.json               # 卡名 → key / card_id,由 tools/refresh_cards_map.py 生成
site/index.html              # ★ 输出网页 —— Cloudflare Pages 部署这个目录
.github/workflows/daily.yml  # 兜底:新加坡 07:30,主机超过 8 小时没跑成才接手
```

## 现在跑在哪

**2026-11-19 起跑在公司内部一台常开的机器上（launchd 定时），不再靠 GitHub Actions。**

一天 5 轮，新加坡时间 **05:15 / 09:15 / 13:15 / 17:15 / 23:15**，其中 05:15 是全量轮
（跑全部 84 张卡，约 47 分钟），其余四轮跳过 12 张每日一次的慢卡，约 18 分钟。
每轮发布成功会往 Lark 播报一条。

🛑 **凭据在那台机器的 `~/.soulmap_env`，不在本仓库，也不在 Actions secrets 里。**
本仓库是公开的，任何凭据、内网地址、业务数据都不要提交进来。

Cloudflare Pages 监听本仓库 GitHub 端的 `main`，push 上去自动部署 `site/` 目录。

## 本地跑

```bash
source ~/.soulmap_env
python3 fetch_sql.py --workers 6 --raw raw_metrics.json --out result.json
python3 render_dashboard.py --raw raw_metrics.json --out site/index.html
```

## 加卡 / 改图

🛑 **动手之前先读 [`DASHBOARD_RULES.md`](DASHBOARD_RULES.md)** —— 写卡的规矩和踩过的陷阱都在那里。
里面的东西几乎都有一个共同点:**出错的时候不报错**,卡照常显示,只是数字错了或者卡悄悄不见了。

一张卡要在**五个**地方登记，漏一处就静默消失：

| | 在哪 |
|---|---|
| ① | Metabase 建卡，挂到看板 24（常规）或 25（能量定价实验） |
| ①b | 本地 `soulmap_dashboard/Metabase/<卡名>.sql` —— 唯一的变更历史 |
| ①c | `cards_map.json` —— 跑 `tools/refresh_cards_map.py` 生成，不要手写 |
| ② | `fetch_metabase.py` 的 `KEY_OVERRIDE` |
| ③ | `render_dashboard.py` 的 `SECTIONS` |

各处的 key 必须逐字相同。不一致不会报错，那张卡就是不出现。

> 接手运维、排障、改刷新时间的步骤在内部文档库的「数据看板维护手册」里，不在本仓库。
