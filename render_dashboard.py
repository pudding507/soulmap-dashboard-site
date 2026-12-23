#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SoulMap 线上看板 · 趋势优先渲染器 v2(内嵌 Chart.js + 维度切换)

读 raw_metrics.json → 单文件 self-contained HTML:
  · 折线趋势为主,卡片可切维度(如 DAU:总体 / 按新老 / 按来源)
  · 激活漏斗 / 种子星漏斗 → 4 版本周分组柱
  · 内嵌 Chart.js(lib/chart.umd.min.js,离线)· 柔和统一配色 · 明暗双主题
聚合在 Python 做好(每卡每维度预算成 {series:[[date,y]]}),JS 只负责画 + 切换。

用法: python3 render_dashboard.py [--raw raw_metrics.json] [--out soulmap-online.html]
加卡只需在 SECTIONS 里加一行。
"""
from __future__ import annotations
import argparse, json, re
from collections import OrderedDict, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import i18n          # 中英切换:文案拆分 + 切换按钮的样式与脚本

HERE = Path(__file__).resolve().parent
WEEK_ORDER = ["6/27-7/3", "7/4-10", "7/11-17", "7/18起"]

# 顶部数据可靠性横幅(置空字符串即隐藏;以后有新事件改这里)
BANNER = ""

# ---------- 切点总表(机器可读)----------
# 2026-10-28 新建。对应 186 §四 我答应维护的那张表 —— 台账 §2.0 现在是人读的 markdown,
# 这里是给代码读的那一份。**两边都要加,别只加一处。**
#   用途:页头「今天变化最大的 5 个数」判断某一行的比较窗口是不是跨了切点。
#   🛑 跨切点的行**打 ⚠ 标,不剔除** —— 剔掉就看不见切点当天的真实跳变,
#      而那一跳往往正是当天最该看的数。
# ---------- 页头 Movers 判断「这个窗口跨没跨切点」用的表 ----------
# 🔴 2026-11-19:本块已**全部迁到 Lark**。两张表:
#    ·「数据表」(tblCTnXxwQXeNztM)勾了「读数切点」的行 —— 11-10 起的新切点
#    ·「soulmap详细记录」(tbl9hlxK0yTwurec)—— 11-10 之前的历史切点,一天一行
#    fetch_changes.py 两张都拉,_load_changes() 合并。**不要再往这里写条目。**
CUTOVERS = {}

# ---------- 页头「最近改了什么」(changelog) ----------
# 🔴 2026-11-19:本块已**全部迁到 Lark**「change log soulmap+invader+city」表。
#    加一条改动 = 在那张表加一行(中文写「事项」、英文写「事项(EN)」,
#    影响读数的勾「读数切点」),fetch_changes.py 拉成 changes.json,
#    _load_changes() 读进来。**不要再往这里写条目**,两边都有会重复显示。
#    兜底:changes.json 随仓库提交,Lark 拉不到时沿用上一次的内容。
# 🛑 条目是**直接拼进 HTML** 的,Lark 里可以写 <b>/<code>,
#    不要写 **粗体** 和 `反引号` —— 那两种会原样显示成字面字符。
# 格式:(时刻, 团队, 改了什么, 状态, 是不是读数切点)
CHANGELOG = []

# 🔴 2026-11-12:页头只列最近一段时间(天数见下面的 CHANGELOG_DAYS)。
#    为什么动态过滤而不是手工删:这张表每周都有人往里加,靠手删迟早忘,
#    旧条目会一直挂在对外页面上。没有日期的条目(如「待定」)一律保留 ——
#    它说的是「还没生效」,和时间窗无关。
CHANGELOG_DAYS = 30      # 2026-12-21:14 → 30 天;条目多了,列表限高约 10 条、上下滑动(.chg-list)


CHANGES_JSON = HERE / "changes.json"


def _load_changes():
    """优先用 Lark 变更登记表拉下来的数据(fetch_changes.py 产出),拉不到就用下面的常量。

    🛑 常量 CUTOVERS / CHANGELOG 现在是**兜底**,不是主来源。
       新切点登记在 Lark 表里,不要再往常量里加 —— 两边都有会重复显示。
       常量留着是为了 Lark 不可用时页头仍有内容,以及保留 2026-11-19 之前的历史。
    """
    try:
        import json
        d = json.loads(CHANGES_JSON.read_text(encoding="utf-8"))
        items = [i for i in d.get("items", []) if i.get("on_board")]
        if not items:
            return None, None
        cutovers = {}
        # 历史切点(11-10 之前,「soulmap详细记录」表)先铺底,同日被新表覆盖
        import i18n as _i18n
        for date, h in (d.get("history") or {}).items():
            cutovers[date] = h["what"]
            if h.get("what_en"):
                _i18n.CUTOVERS_EN.setdefault(h["what"], h["what_en"])
        for i in items:
            if not i.get("is_cutover"):
                continue
            # 同一天多条切点合并成一行,页头的 Movers 按日期 key 查
            # 🛑 只取「事项」一句,不拼备注 —— 页头只回答「这天改了什么」,
            #    细节留在 Lark 表里,拼进来会把一行撑成一段。
            cutovers[i["date"]] = (cutovers.get(i["date"], "") + " / " + i["what"]).strip(" /")
        # 🛑 备注列有两种写法:回填的是「服务端 · 已生效」,手写的是一整段说明。
        #    只有恰好「团队 · 状态」两段、且第一段是已知团队名时才拆,否则团队留空、状态按生效时间判。
        TEAMS = {"服务端", "客户端", "算法", "投放", "数据", "市场", "运营", "产品"}
        changelog = []
        for i in items:
            parts = [x.strip() for x in (i.get("note") or "").split(" · ")]
            team = parts[0] if len(parts) == 2 and parts[0] in TEAMS else ""
            status = parts[1] if len(parts) == 2 and parts[0] in TEAMS else "已生效"
            changelog.append((i["mmdd_hhmm"], team or i.get("type", ""),
                              i["what"], status, bool(i.get("is_cutover"))))
        # 英文也从 Lark 来(「事项(EN)」列),回填 i18n 的两张表 ——
        # 🛑 i18n 里那两个常量同样冻结在 2026-11-19,新条目的英文只写 Lark。
        import i18n as _i18n
        for i in items:
            if i.get("what_en"):
                _i18n.CHANGELOG_EN.setdefault(i["what"], i["what_en"])
        for date, zh in cutovers.items():
            en = " / ".join(x["what_en"] or x["what"] for x in items
                            if x.get("is_cutover") and x["date"] == date)
            if en:
                _i18n.CUTOVERS_EN.setdefault(zh, en)
        return cutovers, changelog
    except Exception:
        return None, None


_lark_cut, _lark_log = _load_changes()
if _lark_cut:
    CUTOVERS = _lark_cut
if _lark_log:
    CHANGELOG = _lark_log


def _changelog_recent(items, days=CHANGELOG_DAYS, today=None):
    """按条目开头的 MM-DD 过滤到最近 days 天。表里不写年份,跨年时按「离今天最近」解释。"""
    import re as _re
    from datetime import date as _date
    today = today or _date.today()
    out = []
    for item in items:
        matched = _re.match(r"(\d{2})-(\d{2})", item[0])
        if not matched:                       # 「待定」这类,保留
            out.append(item); continue
        try:
            when = _date(today.year, int(matched.group(1)), int(matched.group(2)))
        except ValueError:                    # 日期写错了不要吞掉,照原样留着
            out.append(item); continue
        if (when - today).days > 180:         # 12-31 在 1 月初看,是去年的
            when = _date(today.year - 1, when.month, when.day)
        if -2 <= (today - when).days <= days:
            out.append(item)
    return out


# 🛑 这一行会渲染到对外页面上,**不写人名、内部文件名和目录路径**。
CHANGELOG_SRC = "客户端 / 服务端 / 算法 / 投放 四端每周提交的改动清单"

# ---------- 页头「今天变化最大的 5 个数」的门槛 ----------
# 出处:埋点需求 §10 最后一行「Chris 每天在看板顶部给一张『今天变化最大的 5 个数』」。
#
# 🔴 2026-11-19:门槛和压制规则搬到 config/movers.json,改阈值不用再动代码。
#    下面这些是**兜底默认值** —— 配置文件缺了或写坏了就用它们,渲染不中断。
MOVERS_MIN_N = 30     # 两天的值都要到这个数才进榜,见 _movers() 的口径 ②
MOVERS_TOP   = 5      # Michael 要的是「5 个数」
MOVERS_SKIP_KIND = ("table", "funnel")
MOVERS_SKIP_AGG  = ("avg", "median")
MOVERS_MAX_PER_CUTOVER = 2    # 同一个切点最多占几行
MOVERS_REPEAT_DAYS     = 3    # 同一张卡连续上榜几天之后让位

CONFIG_JSON  = HERE / "config" / "movers.json"
HISTORY_JSON = HERE / "anomaly_history.json"


def _load_movers_config():
    """读 config/movers.json。读不到就用上面的默认值 —— 配置坏了不该让整个看板发不出去。"""
    cfg = dict(top=MOVERS_TOP, min_numerator=MOVERS_MIN_N,
               skip_kind=list(MOVERS_SKIP_KIND), skip_agg=list(MOVERS_SKIP_AGG),
               only_complete_days=True,
               suppress=dict(max_per_cutover=MOVERS_MAX_PER_CUTOVER,
                             repeat_days=MOVERS_REPEAT_DAYS))
    try:
        raw = json.loads(CONFIG_JSON.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return cfg
    except Exception as e:
        print(f"⚠️ config/movers.json 读不了({type(e).__name__}),用默认门槛")
        return cfg
    for k in ("top", "min_numerator", "skip_kind", "skip_agg", "only_complete_days"):
        if k in raw:
            cfg[k] = raw[k]
    if isinstance(raw.get("suppress"), dict):
        cfg["suppress"].update(raw["suppress"])
    return cfg


MOVERS_CFG = _load_movers_config()


def _load_history():
    """{日期: [卡 key, ...]} —— 哪天榜上有谁。读不到当空的,压制规则自动失效,不影响出页面。"""
    try:
        return json.loads(HISTORY_JSON.read_text(encoding="utf-8")).get("runs", {})
    except Exception:
        return {}


def _save_history(runs, run_date, keys):
    """只留最近 30 天 —— 这个文件随仓库提交,不让它无限长。"""
    runs = dict(runs)
    runs[run_date] = keys
    for d in sorted(runs)[:-30]:
        runs.pop(d, None)
    HISTORY_JSON.write_text(json.dumps({"runs": runs}, ensure_ascii=False, indent=1),
                            encoding="utf-8")

# ---------- 聚合 ----------
def _num(x):
    # Metabase query/json 把大数返回成带千分位逗号的字符串("3,065"),必须先去逗号再转
    try: return float(str(x).replace(",", "").strip())
    except (TypeError, ValueError): return 0.0

def _nd(d):
    """把各种日期格式统一成 ISO(YYYY-MM-DD),保证按时间正确排序 + 干净标签。
    Metabase JSON 可能返回 'Jun 30, 2026' / '2026-06-30' / '2026-06-30T…' 等。"""
    s = str(d).strip()
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        return s[:10]
    s2 = s.split("T")[0].strip()
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%Y/%m/%d", "%d %b %Y"):
        try: return datetime.strptime(s2, fmt).strftime("%Y-%m-%d")
        except ValueError: pass
    return s2

def _dc(rows):
    """识别日期列:优先 date,否则第一个以 date 开头的列(date_msg/date_session/date_turn/date_first_chat…)。"""
    if not rows: return "date"
    r0 = rows[0]
    if "date" in r0: return "date"
    for k in r0:
        if str(k).startswith("date"): return k
    return "date"

def _rollup(acc, cap, other="其他"):
    """把尾部序列并进「其他」,而不是丢掉。

    必须在聚合层(acc)做,不能在算完之后做:
       rate 卡的正确归并是「分子和 ÷ 分母和」,把各自的率相加是错的。
       acc 的值是 [分子/总量, 分母/条数] 这种可加的对,所以直接相加即可。
    排名沿用 _cap 的口径(按末值),保持既有卡的命名序列不变;
    唯一的行为变化是:原先被静默丢掉的序列,现在汇总成一条「其他」。
    """
    if not cap: return acc
    last = {}
    for (s, d), v in acc.items():
        if s not in last or d > last[s][0]: last[s] = (d, v[0])
    keep = {s for s, _ in sorted(last.items(), key=lambda kv: kv[1][1], reverse=True)[:cap]}
    if len(last) <= cap: return acc
    merged = defaultdict(lambda: [0.0, 0.0])
    for (s, d), v in acc.items():
        key = (s if s in keep else other, d)
        m = merged[key]; m[0] += v[0]; m[1] += v[1]
    return merged

def _median(xs):
    """中位数。偶数个取中间两个的平均,空列表返回 0。"""
    if not xs: return 0.0
    s = sorted(xs); n = len(s); m = n // 2
    return s[m] if n % 2 else (s[m - 1] + s[m]) / 2.0


def _agg_median(rows, val, dc="date"):
    """逐行数据按天取中位数,**同时**给出均值。

    🛑 两条线必须并排看:均值被少数极长的会话/消息拉高,中位数不会 ——
       只给一个数读不出分布有多偏。这也是项目口径「均值要给中位数」的落点。
    🛑 只支持 by=None(整体一条线)。要分组中位数得先在 SQL 里按组算,
       因为中位数不可加,没法像 sum/count 那样在 _rollup 里并序列。
    """
    buckets = defaultdict(list)
    for r in rows:
        d = r.get(dc)
        if d is None: continue
        buckets[_nd(d)].append(_num(r.get(val)))
    out = defaultdict(list)
    for d, xs in buckets.items():
        out["中位数 Median"].append((d, round(_median(xs), 3)))
        out["均值 Avg"].append((d, round(sum(xs) / len(xs), 3) if xs else 0.0))
    for s in out: out[s].sort()
    return out


def _agg(rows, val, by=None, how="sum", dc="date", cap=None):
    if how == "median":
        return _agg_median(rows, val, dc=dc)
    acc = defaultdict(lambda: [0.0, 0])
    for r in rows:
        d = r.get(dc)
        if d is None: continue
        s = (str(by(r)) if callable(by) else str(r.get(by))) if by else "Overall"
        a = acc[(s, _nd(d))]; a[0] += _num(r.get(val)); a[1] += 1
    acc = _rollup(acc, cap)
    out = defaultdict(list)
    for (s, d), (t, c) in acc.items():
        out[s].append((d, round(t / c, 3) if (how == "avg" and c) else round(t, 3)))
    for s in out: out[s].sort()
    return out

def _rate(rows, num, den, by=None, dc="date", cap=None):
    acc = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        d = r.get(dc)
        if d is None: continue
        s = (str(by(r)) if callable(by) else str(r.get(by))) if by else "Overall"
        a = acc[(s, _nd(d))]; a[0] += _num(r.get(num)); a[1] += _num(r.get(den))
    acc = _rollup(acc, cap)
    out = defaultdict(list)
    for (s, d), (n, dd) in acc.items():
        out[s].append((d, round(n / dd, 4) if dd else 0.0))
    for s in out: out[s].sort()
    return out

def _cap(ser, n=6):
    """序列过多只留末值最大的 n 个。"""
    items = sorted(ser.items(), key=lambda kv: kv[1][-1][1] if kv[1] else 0, reverse=True)
    return OrderedDict(items[:n])

def _ord(ser, order):
    """按 order 固定序列顺序,其余接后面。"""
    od = OrderedDict((k, ser[k]) for k in order if k in ser)
    for k in ser:
        if k not in od: od[k] = ser[k]
    return od

# 2026-12-03:去掉 source 前缀。adgroup 换服务端后是完整组名(SM_TB_purchase_Female_IN_
#   CH01_Lucien_20261102),名字里已含来源/人群/市场,再叠 source 图例会长到放不下。
#   此前取的是 `_` 末段(显示成 20261102),短是短,但不同广告组被并成一桶 —— 见 SQL 头部。
_ADG = lambda r: r.get('adgroup')                          # 完整广告组名
# 2026-09-29:素材名本身已含来源信息(SoulMap_CH01_… / SoulMap_MV1_… / SoulMap_SM_TA_…),
#   不再叠 source,否则图例会长到放不下。取不到素材的落 others,与自然量混在一起 —— 见 SQL 头部。
_CRE = lambda r: r.get('creative')

# 四张留存卡共用的维度配置(SQL 输出 dimension 列的取值 → 选项卡标签/顺序)
# 🔴 2026-12-14:`adgroup` 维度改名 `advertised_host`,口径同时改了。
#   原先这四张卡的 SQL 取 `params.type` 的 `_` 末段,末段几乎都是投放日期 ——
#   近 30 天 69 个真实广告组被并成 27 格,`20261102` 那格混着多个角色,读不出任何东西。
#   2026-12-03 改「日活跃用户数 / 新用户数」时(见下面 _ADG 那段注释)漏了这四张。
#   改名而不是沿用 `adgroup`,是因为那两张卡的 `adgroup` 是**完整广告组名**,
#   这四张现在是**角色**,同名会变成同名不同义。
RETENTION_DIMS = dict(
    # 🔴 2026-11-12 加 app_line(D-563):只有「有效留存 D1」那张 SQL 出这个维度,
    #    D1/D3/D7 是设备级、不出 ⇒ long_dim 分支按 `[k for k in order if k in buckets]` 取维度,
    #    没有数据的维度自动跳过,这三张不受影响。
    # 🔴 2026-12-18 加 placement / adgroup / creative:三张设备留存卡同日换服务端源,
    #    归因维度与「新用户数」卡对齐(标签也照它的叫法)。账号口径那张不出这三个维度,
    #    按上面的规则自动跳过。
    dimorder=["overall", "app_line", "source", "placement", "adgroup", "creative",
              "advertised_host", "country", "input_path", "first_day_depth"],
    dimlabels={"overall": "Overall", "app_line": "by business line", "source": "by source",
               "placement": "by placement", "adgroup": "by adgroup", "creative": "by creative",
               "advertised_host": "by source×ad host",
               "country": "by country", "input_path": "by input path",
               "first_day_depth": "by day-0 turns"},
    slorder={"input_path": ["text", "voice", "unknown"],
             "first_day_depth": ["0-4", "5-9", "10+"]},
    min_vol=30,   # 累计新用户不足 30 的维度取值不画(小样本率没有参考价值)
)

# 广告组首日对照卡的维度配置(SQL 的 dimension 列 → 指标选项卡;dimension_value = 各广告组线)
# 每日角色 CTR 的维度配置(SQL 的 dimension 列 → 选项卡;dimension_value = 各角色线)
CHAR_DAILY_CTR_DIMS = dict(
    dimorder=["overall", "character"],
    dimlabels={"overall": "Overall", "character": "by character"},
    # 按点击数排线,不按曝光:目录按字母序展示,曝光被顶得人人相近
    # (实测累计曝光 top5 全是 A 开头、都是 ~1960),按曝光取 top10 等于按首字母取。
    volcol={"character": "numerator"},
    min_vol={"character": 20},   # 累计点击不足 20 的角色不画(个位数点击的 CTR 是噪音)
    cap=10,
)

# 角色卡漏斗分场景的维度配置(SQL 的 dimension 列 → 指标选项卡;dimension_value = 各 tile 线)
_TILE_METRICS = ["tap_rate", "chat_rate", "deep_rate"]
TILE_DIMS = dict(
    dimorder=_TILE_METRICS,
    dimlabels={"tap_rate": "Tap rate", "chat_rate": "Tap → chat", "deep_rate": "Impression → deep"},
    # 按选项卡分设:tap/deep 的分母是曝光(累计 470~17379),chat 的分母是点击(19~682),量级差 25 倍
    min_vol={"tap_rate": 200, "deep_rate": 200, "chat_rate": 50},
    cap=13,        # tile 共 13 类,全画
)

# 点击位次分布的维度配置(SQL 的 dimension 列 = 子 tab → 选项卡;dimension_value = 位次档 = 线)
# 本卡只用 card_tap,分子分母同盘,与曝光无关 —— 不要给它加回 CTR 语义,原因见 SQL 头部。
_POSITION_BUCKETS = ["位0-4", "位5-9", "位10-29", "位30-59", "位60+"]
_POSITION_TABS = ["foryou", "all", "new_this_week", "try_different", "(pre-2.8.0)"]
POSITION_DIMS = dict(
    dimorder=_POSITION_TABS,
    dimlabels={"foryou": "For you", "all": "All", "new_this_week": "New this week",
               "try_different": "Try something", "(pre-2.8.0)": "2.8.0 之前"},
    slorder={k: _POSITION_BUCKETS for k in _POSITION_TABS},   # 固定档位顺序,别按量排
    min_vol=30,    # 当天该 tab 总点击不足 30 不画(占比在小分母上跳得没有意义)
    cap=5,         # 五档全画
)

# 用户偏好分布的维度配置(SQL 的 dimension 列 → 选项卡;dimension_value = 各取值线)
# theme 选项卡是多选(每人 1~4 个),各线之和约 219% —— 不是构成比,不可堆叠。
#    gender_preference / theme_count 是单选,各线之和 = 100%,可读构成。
_PREF_THEMES = ["romance","friendship","relationship_issues","drama","adventure",
                "fantasy","life_advice","venting","cheer_up","career_school"]
PREFERENCE_DIMS = dict(
    dimorder=["theme", "gender_preference", "theme_count"],
    dimlabels={"theme": "by theme (multi-select)", "gender_preference": "by who to meet",
               "theme_count": "by how many themes"},
    slorder={"theme": _PREF_THEMES,
             "gender_preference": ["female", "male", "mixed", "none", "unknown"],
             "theme_count": ["1个", "2个", "3个", "4个", "0个"]},
    cap=10,        # theme 共 10 项,全画
)

# ---------- 注册表 ----------
# line 卡: dims = [(key,label,by_col)]; by_col=None 即总体
# rate 卡: 加 rate=(num,den); long_dim: SQL 自带 dimension/dimension_value 列; funnel: 无参
SECTIONS = [
 # 2026-12-07 新建(Metabase 卡 486)。W52 定稿的北极星:净利润 = 到手收入 − 服务成本 − 广告费。
 #   截至前一天；广告按 campaign_name 分 A/B/未分摊，使用固定汇率 0.77，覆盖不足时净利润留空。
 ("⓪ 净利润 · Net Profit", [
   ("energy_net_profit_weekly", "净利润 A-B 周表 · Net Profit A-B Weekly", "table",
       dict(top=40,
            cols=[("date", "周起始 Week Start", "text"),
                  ("through_date", "统计截至 Through Date", "text"),
                  ("line_type", "线 Type", "text"),
                  ("takehome_usd", "到手 Takehome $", "d2"),
                  ("serving_cost_usd", "服务成本 Cost $", "d2"),
                  ("margin_usd", "毛利 Margin $", "d2"),
                  ("ad_spend_sgd", "广告费 Ad Spend S$", "d2"),
                  ("ad_report_days", "广告已报天数 Ad Days Reported", "int"),
                  ("expected_ad_days", "广告应报天数 Ad Days Expected", "int"),
                  ("fx_sgd_usd", "汇率 FX", "d4"),
                  ("net_profit_usd", "净利润 Net $", "d2")],
            bar=["takehome_usd", "margin_usd"],
            note='只统计到新加坡时间昨天。收入按用户聊过的角色类型归类，成本按每次调用归类。广告沿用账户报表日，按广告系列名称拆 A、B 和未分摊。已报天数以入库记录计，历史日期仍可回补。按 1 新元折 0.77 美元。广告覆盖不足时，净利润留空。 ｜ Figures run through yesterday in Singapore. Revenue follows the character types users chatted with and cost follows each call. Ads use account report dates and campaign names to assign A, B or unallocated spend. Reported ad dates may be backfilled. Ad spend is converted at 0.77 USD per SGD. Net profit is blank when ad coverage is incomplete.')),
 ]),


 # ╔══════════════════════════════════════════════════════════════════════════╗
 # ║ 2026-10-19 新增六章,全部来自 Metabase 看板 24(experiment)                ║
 # ╚══════════════════════════════════════════════════════════════════════════╝
 # 起因:Pages 看板原来只抓看板 18(Report raw),而 10-15 玩法改成 0.99 直购之后,
 #   新玩法的卡(0.99/付费墙实验/额度墙/邀请/语音)全部建在看板 24,线上一张都看不到。
 #   fetch_metabase.py 已改成同时抓 18+24,重叠的 15 张按 card_id 去重。
 #
 # 🛑 这六章的卡全部用 table —— 不是偷懒,是跟着看板 24 的设计走:
 #    那边每张卡的卡头都写了「展示形式:表格」,理由是比率画成折线会把分母的变化藏起来
 #    (撞墙人数、分臂人数每天都在动)。这里画成折线等于把那层保护拆掉。
 #
 # 🛑 看板 24 的百分比列一律是 `ROUND(100.0 * ... , 1)`,也就是 0~100 的数;
 #    而本文件的 pct0/pct1 格式化器吃的是 0~1(见 APP_JS 的 fmtV)。
 #    所以这些列一律用 `d1`、把 % 写进列名 —— 同 capability 卡的 delivery_rate_before_0819。
 #    ⚠️ 写成 pct1 的话会显示成 7540%,而且不会报错。


 # 2026-10-21 第三次调整:按 Michael 10-21 看板反馈第七条「瘦身」,
 #   把 23 张卡移进新建的「⑬ 附录」—— **不是删卡,只是挪到后面**。
 #   他的判据是「不服务『聊深、回来、不退订』这三件事」,具体四类:
 #     · 日活 / DAU新老占比 / 新用户数 —— Bible 写明注册数、日活不作成功指标(被买量主导)
 #     · 装机口径的 D1/D3/D7 —— 和「有效留存 D1」并存会有两个 D1,后者才是北极星口径
 #     · 导航与发现页 —— 做界面时有用,不服务上面三件事
 #     · 均值类(轮数/时长/消息长度/人均消息/AI首条时延)—— 均值被长尾带偏,和「人·天≥10条」对不上
 #   另外两张按他的意见也挪了:投入用户数(purpose 来自旧版 onboarding 表单)、
 #   深度新用户数(还在用「≥5 轮」,其余卡已改成按句数)。
 # 🛑 发现页只留两张在前面:角色表现榜 + 角色 QCD与回访 —— 他把后者列进「最有用」前三。
 #   原「⑥ 发现与导航」因此改名为「⑥ 角色」。

 # 2026-10-21 第四次调整:把 5 张从附录拿回前面。
 #   原因:Michael 反馈第七条点名的四类里,有两类的理由只对部分卡成立 ——
 #   · **日活 / DAU新老占比 / 新用户数**:Bible 说它们不作**成功指标**是对的,
 #     但它们是**分母**。10-21 查有效 D1 下滑,正是靠「注册账号从 240 涨到 436」
 #     才定位到是分母在动;他自己也用新用户数做过分析。**不当 KPI ≠ 不用看。**
 #   · **留存 D3 / D7**:「和有效留存 D1 并存会有两个 D1」只对 **D1** 成立 ——
 #     有效留存卡**没有 D3、D7**,移走就没有任何三日/七日留存了。
 #   ⇒ 附录只留 18 张,全部是「实在没用」的:渲染失败 1 张(角色卡漏斗分场景 error:'0')、
 #     字段已废 1 张(投入用户数的 purpose 来自旧版 onboarding 表单)、
 #     口径不一致 1 张(深度新用户仍用「≥5 轮」)、均值类 5 张、导航 3 张、发现页 7 张。
 ("① 增长 · Growth", [
   ("growth_dau", "日活跃用户数 · DAU", "line", dict(
            note='当天冷启动过 App 的设备,只在后台切回前台的不算。服务端启动上报,数据当天就有。国家'
                 '是 ISO 两字母码。｜ Devices that cold-started the a'
                 'pp that day; server-side, so it lands the sa'
                 'me day.',val="value", cap=12,
       rollup={"country": 20},
       # 2026-12-03 加 by creative:与「新用户数」同源同键,素材来自服务端 app_launch。
       dims=[("overall","Overall",None),("user_type","by user type","user_type"),
             ("source","by source","source"),("adgroup","by adgroup",_ADG),
             ("creative","by creative",_CRE),("country","by country","country")])),
   ("growth_new_user", "新用户数 · New Users", "line", dict(
            note='当天第一次启动 App 的设备。服务端启动上报,数据当天就有。分母是设备不是账号,不要和'
                 '注册数相除。国家是 ISO 两字母码。｜ Devices whose first lau'
                 'nch was that day; the denominator is devices'
                 ', not accounts.',val="value", cap=12,
       rollup={"country": 20},
       # 2026-09-09 加 by placement:source 是平台归并(Meta 三版位合成 Facebook),placement 是
       #   pf 原值。实测三个版位的地区结构差别大(Facebook Installs 英语一线 9.0% vs
       #   Off-Facebook 3.5%),合并会抹掉。两个切页都留:汇报看 source,投放看 placement。
       # 2026-09-29 加 by creative:埋点侧没有素材字段(attribution_received 只有 pf/pm/type,
       #   且 pm 装的是 campaign 名 —— TypeB 测试下三条素材的 pm 完全相同),素材只有服务端有。
       #   🛑 2026-12-03 查实:这个切页配上之后,线上 SQL 一直没有 creative 列,
       #      **三个多月来一直取不到数**。本次整卡换服务端源,这一列才真正有了。
       dims=[("overall","Overall",None),("source","by source","source"),
             ("placement","by placement","placement"),
             ("adgroup","by adgroup",_ADG),("creative","by creative",_CRE),
             ("country","by country","country")])),
   ("snapshot_country_depth", "各国新用户与聊天深度 · New Users & Depth by Country", "table",
       # 2026-11-20 加 date(一行 = 注册日 × 国家),窗口同时补了 30 天下界。
       #   🛑 保留国家的门槛改成「该国 30 天合计 ≥5 人」,不是「当天 ≥5」——
       #     按天用原门槛的话除了印度美国其余国家全被滤掉,这张卡的横向比就没了。
       #   🛑 三个深度比率在分子 <10 时给 NULL(读不出就别给数)。
       dict(top=60,
            cols=[("date","注册日 Install Date","text"),
                  ("country","国家 Country","text"),
                  ("new_users","新用户 New Users","int"),
                  ("engaged_gt3",">3句 >3 msgs","int"),
                  ("engaged_gt3_pct",">3句 %","d1"),
                  ("engaged_ge10","≥10句 ≥10 msgs","int"),
                  ("engaged_ge10_pct","≥10句 %","d1"),
                  ("deep_ge20","≥20句 ≥20 msgs","int"),
                  ("deep_ge20_pct","≥20句 %","d1"),
                  ("returned_denom","回访分母 Denom","int"),
                  ("returned","回访 Returned","int"),
                  ("returned_pct","回访率 %","d1")],
            bar=["new_users","engaged_ge10_pct"],
            note='一行是某一天某个国家的新用户,按首日句数分三档,分母是该国该天的新用户。空着的百分比是分子不到十人读不出,不是没有数据。右边回访那组另有分母,它要装机满两天才判定,所以最近两天天然是零,不是回访掉了。｜ One row per install date per country; blank percentages mean the numerator is under ten.')),
   ("channel_start_success", "渠道启动成功率 · Channel Start Success", "table",
       # 2026-10-27 新建(Metabase 卡 443)。本周最大的问题,此前看板上一张卡都看不到,
       #   10-19 起全靠人工取数(跨团队 174/175/188/206)。
       # 🛑 渠道取 firebase_campaign.source(SDK 原生事件);**不能取 attribution_received** ——
       #   那是 JS 发的,而要查的恰恰是 JS 没跑起来的设备,用它取渠道等于先把要查的人删掉。
       dict(top=60,
            cols=[("install_date","装机日 Install Date","text"),
                  ("channel","渠道 Channel","text"),
                  ("installs","装机设备 Installs","int"),
                  ("opened","正常启动 Opened","int"),
                  ("open_pct","正常启动率 %","d1"),
                  ("has_account","建了号 Account","int"),
                  ("account_pct","建号率 %","d1"),
                  ("attributed","有归因 Attributed","int"),
                  ("attributed_pct","有归因率 %","d1")],
            bar=["installs","open_pct"],
            note='分母是装机设备,正常启动指发出过 app_open。无来源记录那一格不是某个渠道,是拿不到归因事件的设备,不要并进其它渠道读。每天装机不足十台的渠道不出行。｜ Installed but never booted the JS layer.')),
   ("growth_version_adoption", "版本覆盖率 · Version Adoption", "rate",
         dict(rate=("devices","daily_active_devices"), fmt="pct0", cap=9,
              note="当天活跃设备按 App 版本拆分,设备一天内跨版本时归入较高版本。｜ Daily active devices by app version; a device spanning versions in one day counts to the higher one.",
              dims=[("app_version","","app_version")])),
 ]),
 ("② 广告投放 · Ad Acquisition", [
   ("growth_meta_ad_cost_daily", "Meta 广告花费 · Meta Ad Spend", "table",
        dict(top=40,
             cols=[("date","报表日期 Report Date","text"),
                   ("ad_name","广告名称 Ad Name","text"),
                   ("ad_id","广告编号 Ad ID","text"),
                   ("account_id","广告账户编号 Ad Account ID","text"),
                   ("platform","平台 Platform","text"),
                   ("currency","币种 Currency","text"),
                   ("spend","广告花费 Ad Spend","d2"),
                   ("impressions","曝光 Impressions","int"),
                   ("clicks","点击 Clicks","int"),
                   ("meta_installs","广告安装 Meta Installs","int"),
                   ("cost_per_install","单次安装成本 Cost per Install","d2"),
                   ("in_progress","当日进行中 In Progress","text")],
             note="近 30 天按 Meta 广告报表日、账户、广告编号、平台和币种拆分。广告同名时按编号区分，可展开查看全部明细。● 表示新加坡当天。安装成本等于花费除以 Meta 报表安装数，安装数为零时留空。数据自 2026-12-02 开始，当前覆盖 SoulMap Android，金额按账户原币种展示。 ｜ Last 30 days by Meta account report date, account, ad ID, platform, and currency. Use ad IDs to distinguish ads with identical names. Expand the table for all rows. ● marks the current Singapore date. Cost per install uses Meta-reported installs and is blank when installs are zero. Data starts on Dec 2, 2026, currently covers SoulMap Android, and is shown in the account currency.")),
   ("渠道分开漏斗", "渠道分开漏斗 · Funnel by Channel", "table",
       # 2026-12-11 新建(Metabase 卡 489)。W52-2g「渠道分开的 CPI / 安装 / 付费」。
       #   既有的两张素材漏斗卡都写死 network IN (三个 Meta),12-04 起 network 有了
       #   非 Meta 取值(落地页、自有内容号、Voluum),那两张一个都看不到。本卡不限 network。
       #   🛑 key 用的是中文卡名,和 cards_map.json 里逐字相同 —— 那张表的 key 取自卡名原文。
       dict(top=40,
            cols=[("date","日期 Date","text"),
                  ("channel","渠道 Channel","text"),
                  ("placement","版位 Placement","text"),
                  ("row_scope","行类型 Row Scope","text"),
                  ("installs","装机 Installs","int"),
                  ("reached_first_message","发过消息 Any Msg","int"),
                  ("first_message_rate","装机→发消息","pct1"),
                  ("reached_20msg","累计 20 句 20+ Msgs","int"),
                  ("msg20_rate","装机→20句","pct1"),
                  ("paying_users","付费人数 Payers","int"),
                  ("revenue_usd","收入 Revenue $","d2"),
                  ("spend_currency","币种 Currency","text"),
                  ("spend","花费 Spend","d2"),
                  ("meta_installs","Meta 报装机 Meta Installs","int"),
                  ("cost_per_install","单装成本 CPI","d2")],
            note='一行是一天一个渠道。渠道合计行和版位明细行并存,把两种行相加会重复计算。装机按后端首次启动去重,同一个人只算一个渠道。花费和单装成本只有 Meta 有来源,其他渠道留空不是零;Meta 花费最早到 2026 年 12 月 2 日,更早的日期同样留空。Meta 报装机是投放后台自己报的数,和左边的装机列口径不同,两者不应相减。')),
     ("growth_adgroup_d0_comparison", "广告组首日对照 · Ad-Group D0 Comparison", "table",
         dict(top=40,          # 不填 sort = 保持 SQL 的 ORDER BY date DESC, new_users DESC
              cols=[("date","日期 Date","text"),
                    ("adgroup","广告组 Ad Group","text"),
                    ("adgroup_id","广告组ID Ad Group ID","text"),
                    ("new_users","新用户 New Users","int"),
                    ("first_message","首条消息 First Msg","int"),
                    ("first_message_rate","首条率 Rate","pct0"),
                    ("turns_5plus","5+轮 5+ Turns","int"),
                    ("turns_5plus_rate","5+轮率 Rate","pct0"),
                    ("turns_10plus","10+轮 10+ Turns","int"),
                    ("turns_10plus_rate","10+轮率 Rate","pct0"),
                    ("retained_d1","D1 回访 D1","int"),
                    ("retention_d1_rate","D1 留存率 Rate","pct0"),
                    ("currency","币种 Currency","text"),
                    ("spend","广告花费 Ad Spend","d2"),
                    ("impressions","曝光 Impressions","int"),
                    ("clicks","点击 Clicks","int"),
                    ("meta_installs","广告安装 Meta Installs","int"),
                    ("cost_per_install","单次安装成本 Cost per Install","d2")],
              optional_cols=("currency","spend","impressions","clicks","meta_installs","cost_per_install"),
              bar=["new_users","first_message_rate"],
              note='一行是装机日乘广告组,设备级。广告组认 ID 不认名字,有同名不同 ID 的组,只按名字'
                   '分组会把它们并成一行。取不到账号的设备记未达,不从分母剔除。次日留存那一列最后一天必然为'
                   ' 0。左侧装机日用新加坡时区,Meta 日期用账户报表时区。单次安装成本只用 Meta '
                   '安装数,当日数据可能回补。｜ Day-0 comparison by ad theme.'
                   ' Meta metrics match on ad group ID and the s'
                   'ame date label. The cohort uses Singapore da'
                   'tes, and Meta uses account report dates. Mis'
                   'sing, ambiguous, or mixed-currency matches a'
                   're blank. Cost per install uses only Meta-re'
                   'ported installs. Current-day Meta figures ma'
                   'y change.')),
   ("growth_meta_daily_qcd_by_creative", "装机日素材漏斗 · Meta Funnel by Install Date", "table",
       # 2026-09-14 随 SQL 改版:列结构与 growth_meta_funnel_by_creative 对齐,只是多一个 date 维度。
       #   两张卡变成「明细 / 汇总」的关系:本卡按装机日拆,那张按素材汇总,口径完全一致。
       #   唯一例外是本卡有 HAVING installs >= 10,所以按 date 求和会略小于汇总表。
       dict(top=30,          # 不填 sort = 保持 SQL 的 ORDER BY date DESC, installs DESC
            cols=[("date","装机日 Install Date","text"),
                  ("creative","素材 Creative","text"),
                  ("ad_id","广告编号 Ad ID","text"),
                  ("installs","装机 Installs","int"),
                  ("reached_first_message","发过消息 Any Msg","int"),
                  ("first_message_rate","装机→发消息","pct0"),
                  ("reached_qcd","达成 QCD (6句)","int"),
                  ("qcd_rate","装机→QCD","pct1"),
                  ("reached_20msg","累计 20 句","int"),
                  ("msg20_rate","装机→20句","pct1"),
                  ("purchase_started_users","发起购买 Started","int"),
                  ("energy_buyers","买过能量 Energy Buyers","int"),
                  ("energy_revenue_usd","能量实收 USD","d2"),
                  ("paid_users","付费 Paid","int"),
                  ("retained_d1_rate","D1 回访率","pct1"),
                  ("retained_d7_window_rate","D7窗 回访率 (5\u20139d)","pct1"),
                  ("currency","币种 Currency","text"),
                  ("spend","广告花费 Ad Spend","d2"),
                  ("impressions","曝光 Impressions","int"),
                  ("clicks","点击 Clicks","int"),
                  ("meta_installs","广告安装 Meta Installs","int"),
                  ("cost_per_install","单次安装成本 Cost per Install","d2")],
            optional_cols=("ad_id","currency","spend","impressions","clicks","meta_installs","cost_per_install"),
            bar=["installs","qcd_rate"],
            note='按装机日和素材展示账号级漏斗,保留装机至少 10 的素材日。按天拆分母更小,读比率前先看'
                 '装机列。发起购买走埋点,滞后 1~2 天。左侧装机日用新加坡时区,Meta 日期用账户报'
                 '表时区。缺记录或币种不唯一时留空。单次安装成本只用 Meta 安装数,当日数据可能回补。'
                 '｜ Account-level funnel by creative and insta'
                 'll date, with at least 10 installs per row. '
                 'Started is telemetry, lagged 1–2 days. Meta '
                 'metrics match on the ad ID in the creative l'
                 'abel and the same date label. The cohort use'
                 's Singapore dates, and Meta uses account rep'
                 'ort dates. Missing, ambiguous, or mixed-curr'
                 'ency matches are blank. Cost per install use'
                 's only Meta-reported installs. Current-day M'
                 'eta figures may change.')),
   ("growth_meta_funnel_by_creative", "素材汇总漏斗 · Meta Funnel by Creative", "table",
       # 漏斗四级:装机 → 发消息 → QCD(6句) → 累计20句,「20 句」是全历史累计口径。
       # 变现三级「点击试用 → 试用生效 → 最终付费」必须分开:产品是点 7 天试用、到期才扣费、
       #   期间可随时取消。三列量级都是个位数,只标人数不配率,不用于素材间比较。
       # 🛑 D1 / D7 是比率,分母是装机。装机量小的素材噪声极大(实测有素材 installs=14、
       #   D1=7 → 50%),读比率前先看装机列。
       dict(top=15, sort="installs",
            cols=[("creative","素材 Creative","text"),
                  ("installs","装机 Installs","int"),
                  ("reached_first_message","发过消息 Any Msg","int"),
                  ("first_message_rate","装机→发消息","pct0"),
                  ("reached_qcd","达成 QCD (6句)","int"),
                  ("qcd_rate","装机→QCD","pct1"),
                  ("reached_20msg","累计 20 句","int"),
                  ("msg20_rate","装机→20句","pct1"),
                  ("purchase_started_users","发起购买 Started","int"),
                  ("energy_buyers","买过能量 Energy Buyers","int"),
                  ("energy_revenue_usd","能量实收 USD","d2"),
                  ("paid_users","付费 Paid","int"),
                  ("retained_d1_rate","D1 回访率","pct1"),
                  ("retained_d7_window_rate","D7窗 回访率 (5\u20139d)","pct1"),
                  ("first_install_date","首个装机日 First Install","text"),
                  ("last_install_date","末个装机日 Last Install","text")],
            bar=["installs","qcd_rate"],
            note='四级漏斗:装机 → 发消息 → QCD → 累计 20 句。QCD 是单日最多发够 6 '
                 '句,20 句是全时段累计,两者不是包含关系,少数行会倒挂。四个比率都对装机算,不要逐级相'
                 '除。变现那三级跨数据源,不可相减。发起购买走埋点,滞后 1~2 天,最近两天偏低是数据未'
                 '到。｜ Four-level funnel by creative. QCD is a '
                 'single-day peak and 20 messages is a lifetim'
                 'e total, so they do not nest; all four rates'
                 ' are over installs. Monetisation columns mix'
                 ' sources.')),
   ("growth_type_a_ad_d0_talk", "A 类广告首日开口 · Type A Ads Day-0 Talk", "table",
        dict(top=40,
             cols=[("date","装机日 Install Date","text"),
                   ("acquisition_channel","投放渠道 Acquisition Channel","text"),
                   ("adgroup","广告组 Ad Group","text"),
                   ("adgroup_id","广告组ID Ad Group ID","text"),
                   ("new_users","新设备 New Devices","int"),
                   ("linked_account_devices","关联到账号的设备 Account-Linked Devices","int"),
                   ("first_message","向任一官方角色开口 Spoke to Any Official Host","int"),
                   ("first_message_rate","开口率 Talk Rate","pct1"),
                   ("talked_to_ad_host","向广告角色开口 Spoke to Ad Host","int"),
                   ("talked_to_ad_host_rate","向广告角色开口率 Ad Host Talk Rate","pct1")],
             optional_cols=("acquisition_channel",),
             note="按完整的新加坡装机日、投放渠道和广告组展示 Meta App 及经 /meet 进入 App 的新设备。两种开口率分母均为可归因新设备，含未关联账号的设备。开口按首启后当天发给官方角色的用户消息判断，通过启动记录关联账号。 ｜ By completed Singapore install date, acquisition channel, and ad group for new devices from Meta App ads and the /meet landing page. Both rates use all attributed new devices, including those without a linked account. Talk requires a user message to an official host after first launch on the same date, linked through the account recorded at launch.")),
   ("acceptance_ad_host_landing", "广告用户落地角色 · Ad User Lands on Ad Host", "table",
       # 2026-11-13 新建(Metabase 卡 464)。出处:WW48 定稿 〇.8 待办 1(D-559 / D-560),
       #   验收「落地率 49% → 80%」。
       # 🛑 **分母只算角色系列**。投放的 campaign 有带角色的和不带的两类,不带角色的
       #   没有「广告角色」可落,算进分母永远匹配不上,会把落地率压到 6~13%。
       #   角色命名 2026-10-26 才开始用,之前那几天的角色系列用户数是 0。
       # 🛑 **两个分母差约 10 个点**:landing_rate_of_spoke 只算发过第一条消息的人,
       #   landing_rate_of_all 算全部。定稿那个 49% 没写分母,近三天 of_all 是 49.0 /
       #   50.2 / 51.1,大概率是 of_all,但这是推断、没有出处佐证。
       # 🛑 角色靠在整条 campaign 里全串匹配白名单角色名(2026-12-14 起,此前取第 4 段),
       #   仍是启发式,投放改命名就会静默失准
       #   ⇒ 盯 ad_users,某个角色的量突然掉就要回去核命名。
       # 🛑 **整体数不能代表全部**:Lucien 已到 75%,Sander 只有 29%,差 46 个点。
       dict(top=60,
            cols=[("date","日期 Date","text"),
                  ("advertised_host","广告角色 Ad Host","text"),
                  ("ad_users","广告新用户 Ad Users","int"),
                  ("users_who_spoke","说过话 Spoke","int"),
                  ("landed_on_ad_host","落到广告角色 Landed","int"),
                  ("landing_rate_of_spoke","落地率(说过话的)%","d1"),
                  ("landing_rate_of_all","落地率(全部)%","d1"),
                  ("ad_users_india_android","印度安卓新用户 India Android Users","int"),
                  ("landed_on_ad_host_india_android","印度安卓落地 India Android Landed","int")],
            bar=["ad_users","landing_rate_of_all"],
            note='从角色广告进来的新用户,第一条消息是不是发给了广告里那个角色。两个分母差约十个点,说过话的那个分母小、率高,全部那个分母大、率低,引用时必须说清用的哪个。目标 80 不要只看整体,按角色差很多,最高的已经到 75,最低的还在 29。单日单角色分子常常不到十个,按角色或按周汇总了再读。｜ Do ad-sourced users message the advertised character first.')),
   ("ad_register_to_paywall", "广告注册到撞墙 · Ad — Register to Paywall", "table",
       # 2026-11-02 新建(Metabase 卡 455)。出处:WW47 团队包 T12「广告和 host 的主指标
       #   改成注册 → 撞墙」。依据是 Javier 周计划要点 5:用户一旦走到撞墙,付费率与他在
       #   哪个 host 几乎无关(印度撞墙后 72h 付费 Lucien 5.3% / Yui 6.7% / 其它 B 类 4.7%,p=0.53),
       #   所以广告和 host 的任务就是把人带到撞墙。
       # 🛑 **固定 72 小时窗**,不是「至今有没有撞过墙」—— 第一版没限窗口,排名几乎完全
       #   按素材跑了多久单调排列(停投早的 100%,10-30 才上的 6.7%),已于建卡当天改掉。
       # 🛑 **分「计费体系」出行**:paywall_shown 在 10-29 前后不是同一件事,不能混排。
       # 🔴 2026-12-16 top 40 → 100:SQL 排序是 app_line, billing_era, paywall_rate DESC,
       #   ② 一档就有 66 行,新加的 ③ / ④ 两档排在它后面,top=40 会把它们整个截掉。
       dict(top=100,
            cols=[("app_line","业务线 Line","text"),
                  ("billing_era","计费体系 Billing era","text"),
                  ("ad_host","广告主角 Ad Host","text"),
                  ("geo_country","国家 Country","text"),
                  ("creative","素材 Creative","text"),
                  ("registered","注册·满72h Registered","int"),
                  ("hit_paywall","撞墙·72h内 Hit","int"),
                  ("paywall_rate","撞墙率 % Register→Paywall","d1"),
                  ("last_reg_date","最后注册日 Last Reg","text")],
            bar=["registered","paywall_rate"],
            note='一行 = 计费体系 × 渠道 × 国家 × 素材,只统计注册满 72 小时的人,分母不足 30 整行不出。只在同一个计费体系内横比。撞墙按 paywall_shown 判,不是能量归零。国家取 IP 地理,和账号填的国家差近一倍。｜ Register-to-paywall within a fixed 72h window.')),
   ("attribution_ad_source_coverage", "广告来源覆盖率 · Attribution — Ad Source Coverage", "table",
       # 2026-11-13 新建(Metabase 卡 463)。出处:需求文档 §4.3 / 团队包看板 8。
       # 🛑 **分母必须按 app_line 拆**。CityPLX 在 soulmap_app_launch 里一行都没有,
       #   它走自己的客户端;11-06 那天 CityPLX 注册 2,169 人,不拆业务线算出来就是 4.2%,
       #   正是需求文档里写的「现值 1~4%」—— 那个数量的是「当天有多少 CityPLX 注册」,
       #   不是归因覆盖率。SoulMap 这条线稳定在 74~82%。
       # 🛑 **account_coverage_rate 只有 2026-11-08 以后的注册用户能读**:
       #   soulmap_user_attribution 表 11-10 11:57 才建,往回只回填到 11-08。
       #   11-07 及之前的低值是「这些人根本没进这张表」,不是归因崩了。
       # 🛑 跨 2026-11-02 不可比:attr_backfilled_at 占比从 5% 跳到 23% 再到 97%,
       #   归因基本换了一套来源。backfilled_share 这一列就是给这件事留的证据。
       dict(top=40,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("new_users","新注册 New Users","int"),
                  ("users_with_launch_record","有启动记录 Launch Rows","int"),
                  ("users_with_campaign","有系列 Campaign","int"),
                  ("users_with_adgroup","有广告组 Ad Group","int"),
                  ("users_with_creative","有素材 Creative","int"),
                  ("launch_coverage_rate","设备口径覆盖率 %","d1"),
                  ("backfilled_share","其中事后回填 %","d1"),
                  ("users_in_attribution_table","进归因表 In Table","int"),
                  ("users_with_campaign_on_account","账号有系列 On Account","int"),
                  ("users_with_campaign_id","账号有系列 ID","int"),
                  ("users_with_creative_id","账号有素材 ID","int"),
                  ("account_coverage_rate","账号口径覆盖率 %","d1")],
            bar=["new_users","launch_coverage_rate"],
            note='每天新注册的人里有多少查得到是从哪条广告来的。两个口径对着看:设备口径走启动记录,有完整'
                 '历史;账号口径是正式验收口径,但只有 11-08 以后的注册用户能读,之前的低值是没进那'
                 '张表不是归因失败。分母按业务线拆,CityPLX 不写启动记录,那一行的 0 不是缺口。'
                 '｜ Ad attribution coverage, device vs account'
                 '.')),
   ("attribution_adjust_recon", "Adjust 发送对账 · Attribution Reconciliation", "table",
       # 2026-10-20 新建(Metabase 卡 427)。3.7.2 起同一笔 0.99 最多有三条路到 Meta,
       #   其中两路没有共享 event_id、Meta 去重不了。本卡盯服务端这一路。
       # 🛑 两张表的 event_at 都是 UTC,SQL 里都已 CONVERT_TZ 到 SGT。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("intro_should_send","应发(真实0.99) Should","int"),
                  ("intro_sent","实发 Sent","int"),
                  ("intro_gap","差 Gap","int"),
                  ("energy_should_send","应发(能量) Energy Should","int"),
                  ("energy_sent","实发(能量) Energy Sent","int"),
                  ("energy_gap","差(能量) Energy Gap","int"),
                  ("intro_conversion_sent","0.99转全价 IntroConv","int"),
                  ("trial_start_sent","试用开始 TrialStart","int"),
                  ("trial_conversion_sent","试用转化 TrialConv","int"),
                  ("sent_other_kind","其他类型 Other Kind","int"),
                  ("skipped_no_device_id","跳过·无设备ID Skipped","int"),
                  ("failed","发送失败 Failed","int")],
            bar=["intro_should_send"],
            note='订阅已停售,应发归零,现在要看的是能量这一行。能量回传十二月十五日才接上,那之前的差是没'
                 '接不是漏发,不要跨那一天读趋势。实发只数已发送的,跳过和失败单独成列,逐日差几笔是跨日结'
                 '算。还有第三条路要去 Events Manager 对,这里对平不等于对方侧没有双算。｜'
                 ' Energy sends were wired up on 2026-12-15; a'
                 ' negative gap before that date means not wir'
                 'ed, not failed.')),
   ("ios_install_and_attribution", "iOS 装机与归因 · iOS Installs and Attribution", "table",
       # 2026-12-23 新建(Metabase 卡 493)。iOS 投放监控,不依赖广告归因。
       # 🛑 平台判据:启动记录带 idfv,或 user_stable_device.platform='ios';模拟器(ios-sim)排掉。
       # 🛑 归因四列互斥,相加等于 ios_new_devices —— 读之前可以拿这个自校验。
       # 🔴 attributed_devices 和 ios_spend_sgd 是两个监控点:投起来后仍为 0 不是没量,
       #    前者说明 Adjust 侧归因没接上,后者说明花费同步没带上 iOS。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("ios_new_devices","新设备 New Devices","int"),
                  ("ios_new_accounts","新账号 New Accounts","int"),
                  ("attributed_devices","已归因 Attributed","int"),
                  ("organic_devices","自然量 Organic","int"),
                  ("no_consent_devices","拒绝 ATT No Consent","int"),
                  ("unknown_devices","无归因信息 Unknown","int"),
                  ("chatted_devices","首日开口 Chatted D0","int"),
                  ("paid_devices","累计付费 Paid Ever","int"),
                  ("ios_spend_sgd","iOS 花费 SGD iOS Spend","d2"),
                  ("top_store_country","主要商店国家 Top Store Country","text")],
            bar=["ios_new_devices"],
            note='一行一天,按设备首次启动日算,没有新设备的日子不出行,日期会跳。归因四列互斥,'
                 '相加等于新设备数。开口是首启当天发过消息,付费是这批设备全时段累计买过,'
                 '两列窗口不同,不要相减。已排模拟器和 CityPLX。花费取 Meta 报表里的 iOS 行。｜'
                 ' One row per day by device first-launch date.'
                 ' The four attribution columns are mutually e'
                 'xclusive and sum to new devices.')),
 ]),
 ("③ 激活与留存 · Activation & Retention", [
   ("first_run_funnel", "新手流程漏斗 · First-Run Funnel", "table",
   # 2026-12-17 新建(Metabase 卡 490)。4.0.1 起的新手流程,埋点 `first_run_step`。
   #   队列是近 7 天发过 step=started 的设备 —— 这等于「只看最新版本」:
   #   4.0.0 的新手流程走 `welcome_v4_step`,根本进不了这个队列。
   # 🛑 **不要改成 funnel 类型。** 两条链路级数不等:路由去聊天的那条不经过
   #   第 6~8 级(Feed 出现 / 卡片曝光 / 选角进聊天),funnel 会把「不适用」画成 0,
   #   读起来像在那里全掉了。
   # 2026-12-18 接上后半段五级:能量不足看到付费墙 / 进了充值页 / 拉起支付 / 真实付费 / 复购。
   #   🛑 真实付费与复购只给人数不给比率(三组各 5 / 28 / 5,复购个位数)。
   #   🛑 句数两级(≥6 / ≥20)不在本卡,在「角色类型 A/B 漏斗」—— 那要 join 聊天表,
   #      现有那张卡 219 秒里 174 秒都花在那个 join 上。
   dict(top=60,              # 2026-12-18 接上后半段,19 级 × 3 组 = 54 行,45 不够
        cols=[("level_no","序 No","int"),
              ("level_name","漏斗级 Step","text"),
              ("group_name","分组 Group","text"),
              ("devices","设备 Devices","int"),
              ("base_devices","组分母 Base","int"),
              ("pct_of_group_base","占本组进入数 % of Group Base","pct1")],
        bar=["devices"],
        note='一行是一个漏斗级在一条链路上的设备数,分母是本组进入新手流程的设备,不是上一级。第六到第'
             '八级只对路由去 Feed 那条链路有意义,直接去聊天的不经过,差距不是流失;介绍页跳过也'
             '不是流失。第十一级起不再嵌套,充值页人数可以多于撞墙人数。付费人数太少只给人数不算比率,'
             '收入以服务端为准。')),
   ("activation_funnel_by_adgroup", "激活漏斗分广告组 · Activation Funnel by Ad Group", "funnel",
       # 2026-09-14 随 SQL 改:只统计最新 1 个装机版本(原为最新 2 个)。
       #   note 改为自述式 —— 原文「同激活漏斗」引用的那张卡已下线。
       # 2026-09-15 随 SQL 改:轮数两级+埋点首条 → 累计句数五级,7 级改 9 级(与护栏卡同步)。
       dict(note='八步按来源 × 广告类型分组,只统计最新一个装机版本。第 1 步是埋点设备级,第 2~7 步是服务端全历史累计句数、账号级,第 8 步是买过能量。第 1 步与后面不同源不同窗,只在各自区段内比。第 8 步每组只有个位数,只读人数不算比率。｜ Step 1 telemetry, 2-7 server-side, 8 energy purchase.')),
   ("activation_guardrail_funnel", "护栏漏斗分版本 · Guardrail Funnel by Version", "funnel",
       # 2026-09-07 随 SQL 改:9 级→8 级(删掉「看到角色目录」),版本来源改用顶层 version,
        #   选版本规则改为「人数前 6 + 强制含最新版」——原按版本号取最新 7 个,把人数最多的
        #   2.6.1(5,147 人)排除在外了。
        # 2026-09-15 随 SQL 改:轮数三级 → 累计句数五级,8 级改 9 级。
       #   绝对数会跳一次(≥3 +17.6% / ≥5 +29.5% / ≥10 +50.7%),是口径变化不是数据错。
       dict(gsort="version", note='九步按 App 版本分组。前两步是埋点设备级、近 30 天,第 3~8 步是服务端全历史'
                                  '累计句数、账号级,第 9 步是买过能量。前两步和后面跨源跨窗,所以第 2 到第 3 步也'
                                  '会往上翘;第 3~8 步才严格嵌套。第 9 步每组只有个位数,只读人数不算比率。｜ Ni'
                                  'ne steps by app version; steps 1-2 are telem'
                                  'etry and 3 onward server-side, so step 3 can'
                                  ' exceed step 2.')),
   ("retention_d1_drop_diagnosis", "有效 D1 分来源 · Effective D1 by Source", "table",
       # 2026-10-22 新建(Metabase 卡 432)。对应 Michael 10-21 反馈 P0 第三项。
       # 🛑 分母是「当天注册的账号」(D-151),**不是装机设备** —— 10-17 起有大批设备
       #   拿不到 uid、根本进不了 soul_map.user(见 OPPO/Realme 那条)。
       dict(top=80,
            cols=[("date","日期 Date","text"),("dim","维度 Dim","text"),
                  ("dim_value","维度值 Value","text"),
                  ("new_users","注册账号 New","int"),
                  ("retained_d1","次日发消息 D1","int"),("d1_rate","有效D1 %","pct1"),
                  ("engaged_5plus","首日≥5条 Engaged","int"),("engaged_rate","投入率 %","pct1")],
            bar=["new_users","d1_rate"],
            note='分母是当天注册的账号,分子是次日发过消息的人;投入率那列的门槛是 5 条,和北极星的 3 条不是一回事。切到业务线那组看:CityPLX 的 D1 常年不到 1%,混在 overall 里会把整体压低,读趋势请看 SoulMap 那行。最后一天 D1 必然偏低。｜ Effective D1 by source and business line.')),
   ("retention_d1_effective", "有效留存 D1(账号) · Effective Retention D1", "long_dim",
       # 🛑 2026-10-27 卡头补口径(口径清单 ② / ⑥)。SQL 没动,只写清楚这是哪一套。
       dict(rate=("messaged_users","new_users"), **RETENTION_DIMS,
            note='账号级:次日发过消息的账号 ÷ 当天注册的账号,只算用户自己发言,打开 App 不算。CityPLX 并成一栏,它的 D1 只有 0.2%、却占近 7 天注册的六成,Overall 被它压低约 2 个百分点,读趋势请看 SoulMap 那条。不要和设备级的留存 D1 或 D3/D7 相比。｜ Account-level D1; not comparable with the device-level card.')),
   ("retention_d3", "留存 D3 · Retention D3", "long_dim",
       dict(
            note="第3天开App的设备 ÷ 装机当天的新设备 \uff5c Devices reopening on day 3 \u00f7 new devices that installed that day",rate=("retained_users","new_users"), **RETENTION_DIMS)),
   ("retention_d7", "留存 D7 · Retention D7", "long_dim",
       dict(rate=("retained_users","new_users"), **RETENTION_DIMS,
            note="第7天开App的设备 ÷ 装机当天的新设备;末尾几天观察窗未满 \uff5c Devices reopening on day 7 \u00f7 new devices that installed that day; the trailing days\u2019 window hasn\u2019t closed")),
   ("retention_push_delivery", "推送发送与送达 · Push Send & Delivery", "table",
       # 2026-10-19 换数据源 + 漏斗改表格,**改前改后不可比**。
       #   原卡用客户端埋点做四级漏斗,但实测队列只剩 31~42 台、分子全是个位数。
       #   根因不是埋点漏了,是**推送本身几乎没在发**:服务端近 14 天 2,051 次尝试里
       #   NO_DEVICE_TOKEN 占 64%,根本没发出去。改成服务端口径把这个瓶颈摆出来。
       # 🛑 不给「收到÷发出」:服务端发出与客户端收到会跨日,逐日相除会得出 160% 这种数。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("attempts","尝试 Attempts","int"),
                  ("no_token","没 token No Token","int"),
                  ("no_token_rate","没 token %","pct0"),
                  ("fcm_attempted","实际发出 Sent","int"),
                  ("dedup_skipped","去重跳过 Dedup","int"),
                  ("tokens_accepted","FCM 接受 Accepted","int"),
                  ("tokens_invalid","无效 token Invalid","int"),
                  ("tokens_invalid_rate","无效 %","pct0"),
                  ("client_received","客户端收到 Received","int"),
                  ("client_opened","点开 Opened","int")],
            bar=["attempts","no_token_rate"],
            note='左边七列是服务端口径、数次数,右边两列是客户端口径、设备去重,两边不同源而且发出与收到会跨日,只做量级对照不要相除。最大的瓶颈是没有 token,常年六成以上。10-11 客户端埋点整天空白,那天的 0 是采集缺口不是业务为 0。｜ Left server-side counts, right client-side devices.')),
   ("retention_push_permission_new_device", "新装设备通知授权 · New-Device Push Permission", "table",
       # 2026-12-22 新建(Metabase 卡 492)。软提示和系统弹窗分两层写,不用笼统的「被问到」。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("new_devices","新装设备 New Devices","int"),
                  ("soft_prompt_shown_devices","看到软提示 Saw Soft Prompt","int"),
                  ("soft_prompt_coverage_pct","软提示覆盖率 Soft Prompt Coverage %","d1"),
                  ("soft_prompt_enable_devices","软提示点开启 Tapped Enable","int"),
                  ("soft_prompt_enable_rate_pct","软提示开启率 Enable Rate %","d1"),
                  ("os_dialog_devices","出现系统弹窗 Saw System Dialog","int"),
                  ("os_dialog_coverage_pct","系统弹窗覆盖率 System Dialog Coverage %","d1"),
                  ("os_dialog_granted_devices","系统弹窗同意 Granted","int"),
                  ("os_dialog_grant_rate_pct","系统弹窗同意率 Grant Rate %","d1")],
            bar=["new_devices"],
            note='一行是一天的新装设备,只算这批设备当天发生的事。通知授权分两层,先是 App 自己的软提示,用户在软提示上点开启之后才出现系统弹窗。两个覆盖率的分母都是新装设备,软提示开启率的分母是看到软提示的设备,系统弹窗同意率的分母是出现系统弹窗的设备,四个率不能连乘着读。数据隔天入库,不出当天。｜ New devices on their install day. The in-app soft prompt comes first; the system dialog appears only after tapping Enable.'
            )),
 ]),
 ("④ 对话 · Chat", [
   ("chat_character_type_ab_funnel", "角色类型 A/B 漏斗 · Character Type A/B Funnel", "table",
       # 2026-11-20 加 date(一行 = 一天 × 分组)。同日做了性能改写:112s → 37s。
       # 🔴 三个比率列的分母是**当天**进聊天页的设备,分子是这些人的**全历史**状态 ——
       #   它回答「今天来的人里有多少已经聊到 N 句」,不是「今天来的人发了 N 句」。
       #   逐日比率因此比整段高(B 类 msg20 逐日 0.50 vs 整段 0.364),**两者不可对比**。
       dict(top=60, cols=[("date","日期 Date","text"), ("group_name","分组 Group","text"), ("entered_users","进过聊天页 Entered","int"), ("replied_users","回复 Replied","int"), ("replied_rate","回复率","pct1"), ("msg6_users","累计≥6句","int"), ("msg6_rate","6句率","pct1"), ("msg20_users","累计≥20句","int"), ("msg20_rate","20句率","pct1"), ("ever_subscribed_users","曾开过订阅 Ever Subscribed","int"),
                  ("paid_users","付费 Paid","int"), ("entered_users_india_android","印度安卓进入 India Android Entered","int")], bar=["entered_users","msg20_rate"], note='一行是一天里的一组。A 是真实类、B 是幻想类,按当天进过哪类角色的聊天页分组,同一天每'
                                                                                            '台设备只进一组。三个比率的分母是当天进来的设备,分子是这些人的终身累计状态,读作今天来的'
                                                                                            '人里有多少已经聊到那么多句,不是今天发了那么多句,逐日比率因此比整段高。跨天不要把进过聊'
                                                                                            '天页那一列相加。｜ A = realistic, B = fictional; rate'
                                                                                            's use today as denominator but lifetime stat'
                                                                                            'e as numerator.')),
   ("host_a_latency_and_depth", "A 类角色首字延迟与对话深度 · Type A Latency and Depth", "table",
       # 2026-12-01 建卡(需求方 Hannah);2026-12-02 改服务端口径(需求文档 v3,当天第三版)。
       # 🔴 **数据实时**,不再受埋点 T+1 的影响 —— 这正是换掉埋点那版的理由。
       # 🛑 和「角色类型 A/B 漏斗」**不再分毫不差**:两边判「进过聊天页」的源不同
       #   (漏斗用埋点 chat_entry_shown,本卡用服务端 screen_view)。多数格子差 0~3 台,
       #   但 11-30 的 A_仅真实 差 17%(漏斗 35 / 本卡 29),同日 AB 反而多 2 台
       #   ⇒ 形态像设备被分到了另一组,不是随机误差。拿两张卡对数前先看这个。
       # 🛑 深度各档是**终身累计**,历史行会随时间往上走;只有首字延迟两列是当天的。
       # 🛑 付费那两列和漏斗的「付费 Paid」口径不同,**不要对数**。
       dict(top=62, cols=[("date","日期 Date","text"), ("group_name","分组 Group","text"),
                  ("host_replies","回复数 Replies","int"),
                  ("first_token_p50_seconds","首字中位 TTFT p50 s","d2"),
                  ("entered_users","进过聊天页 Entered","int"),
                  ("avg_a_hosts","平均A角色数 Avg A Hosts","d2"),
                  ("ge1_users","累计≥1句","int"),  ("ge1_rate","1句率","pct1"),
                  ("ge5_users","累计≥5句","int"),  ("ge5_rate","5句率","pct1"),
                  ("ge10_users","累计≥10句","int"),("ge10_rate","10句率","pct1"),
                  ("ge15_users","累计≥15句","int"),("ge15_rate","15句率","pct1"),
                  ("ge20_users","累计≥20句","int"),("ge20_rate","20句率","pct1"),
                  ("ge25_users","累计≥25句","int"),
                  ("ge30_users","累计≥30句","int"),
                  ("ge40_users","累计≥40句","int"),
                  ("wall_users","撞付费墙","int"), ("wall_rate","撞墙率","pct1"),
                  ("paid_users","付费 Paid","int"),("paid_rate","付费率","pct1"),
                  ("retained_d1","次日开口设备 D1 Messaging Devices","int"),
                  ("retention_d1_rate","次日开口率 D1 Messaging Rate","pct1")],
            optional_cols=("retained_d1","retention_d1_rate"),
            bar=["entered_users","first_token_p50_seconds"],
            note='按新加坡日期和设备分组。A_仅真实只打开过 A 类聊天，AB_两类都进过打开过两类聊天。深度是向官方角色发出的终身累计句数；首字延迟、撞墙和付费取当天。次日开口率沿用当天进过聊天页的设备分母；当天关联的任一账号次日发出用户消息即算回访，次日未结束时留空。 ｜ Server-side metrics by Singapore date and device cohort. A-only devices opened only Type A chats and mixed devices opened both types. Depth counts lifetime messages to official hosts. Latency, paywall hits and payments are same-day. D1 uses the original device cohort and counts devices with a user message from any linked cohort-day account on the next calendar day. Unfinished D1 windows are blank.')),
   # —— 参与广度 · Engagement breadth ——
   ("chat_engaged_new_user_rate", "新用户投入率 · Engaged New-User Rate", "rate",
       dict(rate=("engaged_new_users","new_users"),
            note='首日发满 5 条的新用户除以当天注册的账号数。CityPLX 并成一栏,它的投入率低十来'
                 '个点又占了注册的大头,把 Overall 压低约 3 个百分点,读趋势请看 SoulMa'
                 'p 那条。分母是注册账号,不是启动过的设备,两者数值接近但不是同一批人,不要互相相除。国'
                 '家取账号上的常住国,写成两字母码。｜ Day-0 engaged new users ÷'
                 ' accounts created that day.',
            rollup={"country": 20},
            dims=[("overall","Overall",None),
                  ("app_line","按业务线 by Line","app_line"),   # 🔴 2026-11-12 D-563
                  ("country","by country","country")])),
 ]),
 ("⑤ 语音 · Voice", [
   ("snapshot_voice_text_share", "语音与文字使用占比 · Voice vs Text Share", "table",
       dict(top=40,
            cols=[("date","日期 Date","text"),
                  ("country","国家 Country","text"),
                  ("users","用户 Users","int"),
                  ("voice_users","语音用户 Voice Users","int"),
                  ("voice_user_pct","语音用户占比 %","d1"),
                  ("msgs","消息 Msgs","int"),
                  ("voice_msgs","语音消息 Voice Msgs","int"),
                  ("voice_msg_pct","语音消息占比 %","d1")],
            bar=["users","voice_user_pct"],
            note='一行 = 一天 × 一个国家。两个占比的分母不是同一个,一个是人、一个是消息,不要互相换算,也不要画成饼图。｜ One row per day x country; the two shares have different denominators.')),
   ("voice_latency_miss", "等待与漏回 · Latency & Miss Rate (Server)", "table",
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("voice_user_msgs","语音消息 Voice Msgs","int"),
                  ("miss_n","漏回 Missed","int"),
                  ("miss_pct","漏回率 %","d1"),
                  ("pending_n","待回 Pending","int"),
                  ("asr_p50_s","ASR 中位(秒)","d1"),
                  ("first_audio_p50_s","首个音频 中位(秒)","d1"),
                  ("wait_after_asr_p50_s","ASR后等待 中位(秒)","d1"),
                  ("over_10s_n",">10 秒 Over 10s","int"),
                  ("over_10s_pct",">10 秒 %","d1")],
            bar=["voice_user_msgs","miss_pct"],
            note='时延一律给中位数,不给均值,这类分布尾巴很长,均值会被少数极慢的拖走。｜ Latency is reported as median; the distribution has a long tail.')),
   ("voice_playback_reasons", "播放与没出声 · Playback & No-Audio", "table",
       # 2026-11-20 加 date:原来是近 30 天整段合计,看不出语音链路哪天开始出问题。
       #   每天约 9 行(两组各 4~5 个取值),top=90 大致是最近 10 天。
       dict(top=90,
            cols=[("date","日期 Date","text"),
                  ("grp","分组 Group","text"),
                  ("grp_en","Group (EN)","text"),
                  ("item","项 Item","text"),
                  ("item_cn","项(中) Item CN","text"),
                  ("events","次数 Events","int"),
                  ("users","人数 Users","int"),
                  ("pct_within_grp","组内占比 %","d1")],
            bar=["events"],
            note='一行是一天里的一个原因。组内占比的分母是当天本组,两组分母不同,不要跨组相加或相除。这张卡是看哪天开始出问题用的,分母小的那天百分比会跳,先看次数列再读百分比。｜ One row per day per reason; the two groups have different denominators.')),
 ]),
 ("⑥ 角色 · Characters", [
   ("foryou_community_share", "For You 里社区角色占比 · Community Share in For You", "table",
       # 2026-10-27 新建(Metabase 卡 448)。起因:2026-10-26 起服务端把社区角色混进 For You,
       #   而算法的 /ai/catalogue/slate 只从自有角色里选、以后也不会加(Javier 回 483/208)。
       #   不拆出来会把服务端的编排算到算法头上。
       # 🔴 2026-12-03 换成服务端口径(catalogue_host_impression / _tapped),八个列名没动。
       #   实时了,137.9s → 38.9s,窗口 10 天 → 31 天。
       #   🛑 跨 12-03 不可比:社区占比系统性低 0.7~1.3pp、CTR 低 0.05~0.44pp、曝光高 8~16%。
       #   🛑 顺带:2026-11-30 客户端埋点整体重复上报约 40 倍(埋点 622,488 / 服务端 15,445),
       #      换源后本卡不受影响,但别的还在用埋点次数的卡那天仍有尖峰。
       dict(top=31,
            cols=[("date","日期 Date","text"),
                  ("impressions","For You 曝光 Impressions","int"),
                  ("community_impressions","其中社区角色 Community","int"),
                  ("community_pct","社区占比 %","d1"),
                  ("own_taps","自有点击 Own Taps","int"),
                  ("own_ctr_pct","自有 CTR %","d1"),
                  ("community_taps","社区点击 Community Taps","int"),
                  ("community_ctr_pct","社区 CTR %","d1")],
            bar=["impressions","community_pct"],
            note='For You 推荐位里社区角色的占比,社区角色指用户自建的那些,判据是 host 带 user 前缀。数的是曝光和点击次数、没有去重到人。数据走服务端,是实时的。社区曝光占比在 8 到 9 个点上下,但社区的点击率明显低于自有角色,看的时候两条 CTR 要分开读、不要只看占比。｜ Server-side; community = user-created hosts.')),
   ("discover_character_leaderboard", "角色表现榜 · Character Leaderboard", "table",
       dict(top=20, sort="ctr",
            # host_id 排最后:它最长、也最不常看,放前面会把关键列挤出可视区
            cols=[("character","角色 Character","text"),      ("tile","场景 Tile","text"),
                  ("first_seen","首次曝光 First Seen","text"), ("impressions","曝光 Impressions","int"),
                  ("taps","点击 Taps","int"),                 ("ctr","CTR","pct1"),
                  ("chatted","开聊 Chatted","int"),           ("chat_rate","点击→开聊 Tap→Chat","pct0"),
                  ("deep_rate","曝光→深聊 Impr→Deep","pct1"), ("host_key","host_id","text")],
            bar=["ctr","chat_rate","deep_rate"],
            note='近 14 天累计,一行一个角色,只列曝光满 50 的;曝光按用户 × 角色 × 日去重。搜索有意不算,它带意图、与浏览不同质。跨 2026-10-29 不要前后对比,那天 For You 进了白名单、窗口同时由 30 天缩到 14 天。｜ Last 14 days, characters with ≥50 impressions.')),
   ("discover_character_qcd_and_retention", "角色 QCD 与回访 · Character QCD & Return", "table",
       dict(top=20, sort="chatted_users",
            cols=[("character","角色 Character","text"),
                  ("chatted_users","聊过的人 Chatted Users","int"),
                  ("reached_qcd","达成 QCD","int"),
                  ("qcd_rate","开聊→QCD","pct1"),
                  ("retained_d1_app","D1 回 App","int"),
                  ("retained_d1_same_host","D1 回同一角色","int"),
                  ("retained_d7_window_same_host","D7窗 回同一角色","int"),
                  ("first_chat_date","首次对话日 First Chat","text"),
                  ("host_key","host_id","text")],
            bar=["chatted_users","qcd_rate"],
            note='各角色的开聊 → QCD → 回访,近 14 天,只列被 20 人以上聊过的角色。跨 2026-10-29 不要前后对比,那天窗口由 30 天缩到 14 天,上榜角色从 82 个降到 41 个,是窗口短了不是角色变差。D7 只能比角色之间的高低,不能当绝对回访率读。｜ D7 is relative only.')),
 ]),
 ("⑦ 收入 · Revenue", [
   ("revenue_daily_by_type", "每天付费 · Daily Revenue by Type", "table",
       # 2026-11-04 新建(Metabase 卡 457)。与现用的那张付费表逐日逐格对齐过(8 天 × 5 行全一致)。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("energy_pack_usd","能量包 Energy","d1"),
                  ("sub_first_usd","订阅首购 First","d1"),
                  ("sub_renew_usd","订阅续费 Renew","d1"),
                  ("other_usd","其他购买 Other","d1"),
                  ("total_usd","合计 Total","d1"),
                  ("payers","付费人数 Payers","int"),
                  # 2026-12-10 新增:每付费人收入。分子分母都在本卡,口径天然一致。
                  ("arppu_usd","每付费人 ARPPU $","d2"),
                  ("india_usd","印度流水 India $","d2"),
                  ("ad_source_usd","广告来源流水 Ad Source $","d2")],
            bar=["total_usd"],
            note='一行一天,新加坡时区,四类加合计。订阅首购按事件类型判,和每天新首付那张卡不是一个口径,两张的首购数对不上是正常的,不要互相校验。能量版 Plus 算在订阅里。收入是商店流水价,没扣抽成也没扣税。当天那一行没结束,不要和昨天比。ARPPU 是合计除以付费人数,和净利润那张卡的到手口径不同。｜ Daily revenue split four ways. ARPPU is total divided by paying users, at store price.'
            )),
   # 2026-12-10 新建。缺口来自《看板指标缺口核对_2026-12-10》:内网指标站有 new.pay7 和
   #   new.rev_acct7,看板两个都没有,周五 review 每周手工查。本卡一次覆盖两个。
   # 🛑 四行不能相加当「全部」—— 三条非 App 线的分母不是同一批人(见 SQL 口径 ⑦)。
   ("newuser_pay_within_7d", "新用户 7 天内付费 · New-User 7-Day Pay Rate", "table",
       dict(top=40,
            cols=[("date","注册日 Signup Date","text"),
                  ("source_line","来源 Source","text"),
                  ("new_accounts","新账号 New Accounts","int"),
                  ("payers_7d","7 天内付费 Payers","int"),
                  ("pay_rate_7d_pct","付费率 Pay Rate %","d2"),
                  ("revenue_7d_usd","7 天内收入 Revenue $","d2"),
                  ("revenue_per_account_usd","每账号收入 Rev/Account $","d2")],
            bar=["pay_rate_7d_pct"],
            note='一行是一个注册日和一个来源。七天按自然日算,从注册当天零点起到第八天零点为止,和次日留存那几张卡一致。只显示注册满七天的日期,没满七天的队列分子还不全。四个来源分开成行,不要相加当全部:CityPLX 是另一条业务线,落地页用户不占免费额度也没装 App,三者分母不是同一批人。收入是商店流水价,没扣抽成也没扣税。｜ One row per signup day and source. Seven days are counted as calendar days from midnight on the signup day. Only cohorts that have completed seven days are shown. The four sources are separate populations and must not be summed.'
            )),
   # 2026-12-22 新建(Metabase 卡 491)。红线页要按赢家和实验两组看广告新用户的 48 小时付费率、
   #   人均收入和回收,「新用户 7 天内付费」不分广告,且要等七天。
   # 🛑 赢家名单是 SQL 里手写的广告组 ID,新增或更换赢家广告组要改 SQL 的 winner_ad_set。
   # 🛑 花费按「注册日 = 花费日」对齐,单日回收波动大,读的时候看多天合计。
   ("ad_newuser_pay_48h", "广告新用户 48 小时付费 · Ad New-User 48-Hour Pay Rate", "table",
       dict(top=80,
            cols=[("date","注册日 Signup Date","text"),
                  ("ad_class","分组 Group","text"),
                  ("ad_set_name","广告组 Ad Set","text"),
                  ("advertised_host","广告角色 Ad Host","text"),
                  ("ad_users","广告新用户 Ad Users","int"),
                  ("spoke_48h","48 小时开口 Spoke","int"),
                  ("msg20_48h","48 小时到 20 句 Reached 20 Msgs","int"),
                  ("payers_48h","48 小时付费 Payers","int"),
                  ("pay_rate_48h_pct","付费率 Pay Rate %","d2"),
                  ("revenue_48h_usd","48 小时收入 Revenue $","d2"),
                  ("spend_usd","花费 Spend $","d2")],
            bar=["ad_users"],
            note='一行是一个注册日和一个广告组,分母是当天从这个广告组注册的新账号。四十八小时从注册时刻起算,只显示满四十八小时的日期,最新一天比今天早三天。赢家是指定的几个广告组,实验是其余有花费记录的广告组,其他是没有花费记录的来源。花费是注册当天该广告组的花费,收入是商店流水价。付费不到十人的行读不出,不用来排名。｜ One row per signup day and ad set. The 48 hours run from the moment of signup, and only cohorts that have completed 48 hours are shown. Spend is the ad set spend on the signup day converted at a fixed rate; revenue is store list price. Rows with fewer than ten payers are too small to rank.'
            )),
   # 2026-12-23 新建(Metabase 卡 494)。复购链路要按首购日看 72 小时内再买的人数和金额,
   #   「复购与月卡」是不分天的构成表。
   # 🛑 每天首购只有十几人,单日复购率读不出,按周合计读。
   ("revenue_repeat_within_72h", "首购后 72 小时复购 · Repeat Purchase Within 72 Hours", "table",
       dict(top=45,
            cols=[("date","首购日 First Purchase Date","text"),
                  ("first_buyers","首购人数 First Buyers","int"),
                  ("repeat_buyers_72h","72 小时内复购 Repeat Buyers","int"),
                  ("repeat_rate_72h_pct","复购率 Repeat Rate %","d1"),
                  ("repeat_first_order_usd","复购者第一单合计 First Orders $","d2"),
                  ("repeat_second_order_usd","复购者第二单合计 Second Orders $","d2"),
                  ("revenue_72h_usd","72 小时金额 Revenue $","d2"),
                  ("wall_again_buyers","再次看到付费墙 Saw Paywall Again","int"),
                  ("wall_again_repeat_buyers","其中复购 Of Which Repeat","int")],
            bar=["first_buyers"],
            note='一行是一个首购日,分母是当天第一次买能量包的账号,只算能量包,不含订阅和月卡。七十二小时从第一单的时刻起算,只显示满七十二小时的日期。每天首购只有十几人,单日复购率读不出,请把多天的人数加起来再算。第二单对第一单的倍数用两列合计相除。这里是七十二小时口径,不能和七天复购率直接比。｜ One row per first-purchase day; the base is accounts buying their first energy pack that day (energy packs only). The 72 hours run from the first order, and only days past 72 hours are shown. Daily counts are a dozen or so, so add several days before computing a rate. This is a 72-hour window and is not comparable to 7-day repeat rates.'
            )),
   # 2026-12-23 新建(Metabase 卡 495)。补给 12-18 起改成自动到账,要看到账的人有多少回来用、
   #   用的人里多少又把余额用到 0。
   # 🛑 12-18 前后到账的不是同一类人,有消耗占到账的比例跨这一天不可比;归零占比的分母是有消耗的人。
   ("energy_refill_followup_24h", "补给到账后 24 小时 · 24 Hours After Energy Refill", "table",
       dict(top=45,
            cols=[("date","到账日 Refill Date","text"),
                  ("refill_users","到账人数 Refill Users","int"),
                  ("consumed_24h_users","24 小时内有消耗 Consumed","int"),
                  ("hit_zero_24h_users","其中余额到过 0 Hit Zero","int"),
                  ("consumed_24h_pct","有消耗占到账 Consumed %","d1"),
                  ("hit_zero_of_consumed_pct","归零占有消耗 Hit Zero %","d1")],
            bar=["consumed_24h_users"],
            note='一行是一个到账日,每个账号每天算一次,从当天第一次补给到账起算二十四小时,只显示满二十四小时的日期。归零占比的分母是有消耗的人,不是到账的人。十二月十八日起补给改成自动到账,到账人数从每天一百多变成三百多,头两天有六七千,这一天前后到账的不是同一类人,有消耗占到账的比例不能跨这一天比。｜ One row per refill day, one count per account per day, measured over the 24 hours after the first refill. The hit-zero share is out of accounts that consumed, not all refilled accounts. From 12-18 refills arrive automatically, so the refilled population changed and the consumed share is not comparable across that date.'
            )),
   ("revenue_first_time_payers", "每天新首付 · First-Time Payers", "table",
       # 2026-10-21 新建(Metabase 卡 430)。与「每天续费」成对,按 pay_seq 互斥切分。
       # 🛑 **不能按事件名判新首付**:实测 29 次 RENEWAL 其实是免费试用到期的**首次**扣款,
       #   对用户是新首付。按名字归类会少算 29 人、少算 83% 的钱。
       # 🛑 判「真的扣到钱」用 price_usd > 0 —— INITIAL_PURCHASE+TRIAL(415 次)是开免费试用,一分没扣。
       dict(top=60,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("country","国家 Country","text"),
                  ("acquisition","来源 Source","text"),
                  ("first_payers","新首付人数 First Payers","int"),
                  ("intro_099","其中 0.99 Intro","int"),
                  ("trial_to_full","其中 试用转全价 Trial→Full","int"),
                  ("direct_full","其中 直接全价 Direct","int"),
                  ("prepaid_monthly","其中 预付月包 Prepaid","int"),
                  ("revenue_usd","收入 USD","d1"),
                  ("revenue_099_usd","其中 0.99 收入","d1"),
                  ("revenue_full_usd","其中 全价收入","d1"),
                  # 2026-10-29 新增:消耗型购买(3 天通行证 / 能量包)。
                  # 🛑 单位是「笔」不是「人」——一个人可以买很多次,**不要和左边几列相加**。
                  ("pass3day_buys","3天通行证 Pass(笔)","int"),
                  ("energy_pack_buys","能量包 Energy(笔)","int"),
                  ("consumable_usd","消耗型收入 USD","d1")],
            bar=["first_payers","revenue_usd"],
            note='新首付是该用户按时间排序的第 1 笔真实扣款,不看事件名,免费试用到期的首次扣款对用户就是新首付。读人数必须连着收入一起看,三类的单价差 14 倍。和每天续费那张卡互斥,相加等于总收入。通行证与能量包不算订阅首付,单列在右边。｜ First payment by time order, not event type.')),
   ("revenue_renewals", "每天续费 · Renewals", "table",
       # 2026-10-21 新建(Metabase 卡 431)。pay_seq >= 2,与新首付卡互斥。
       # 🛑 当前为空是结论不是故障:全库 105 人付过钱,**没有任何人扣过第二次**。
       #   0.99 最早 10-22 到期,试用转全价那 29 人下个周期也没到。
       dict(top=60,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("country","国家 Country","text"),
                  ("acquisition","来源 Source","text"),
                  ("pay_seq","第几次扣款 Pay #","int"),
                  ("renewals","续费笔数 Renewals","int"),
                  ("revenue_usd","收入 USD","d1"),
                  ("days_since_prev","距上一笔(天) Days","d1")],
            bar=["renewals","revenue_usd"],
            empty_ok=True,          # 见 table 分支:零行要照常出卡,这张卡空着本身就是结论
            note="续费指同一人第 2 笔及以后的扣款,不能按事件名判,试用到期的首次扣款已归到新首付卡。距上一笔那一列能分开两种周期:首购价约 6.8 天,全价是一个月。｜ Renewal = a user's 2nd or later charge.")),
   ("price_by_market", "分市场实收价 · Price by Market", "table",
       # 2026-10-22 新建(Metabase 卡 438)。起因:当天 ABC 三档取消,全球统一
       #   「试用 $0.99 / 月订阅 $9.99」,之前手动改过的地区价格全部清掉。
       dict(top=60,
            cols=[("date","日期 Date","text"),
                  ("country_code","国家 Country","text"),
                  ("period_type","档位 Period","text"),
                  ("currency","币种 Currency","text"),
                  ("price_local","本币价 Local","d1"),
                  ("price_usd","折美元 USD","d1"),
                  ("purchases","笔数 Purchases","int")],
            bar=["purchases"],
            note='只统计月订阅首购,能量包和续费都不在内,所以这张卡为 0 不代表收入停了,只代表这条路没'
                 '人走。商店价格改动有生效延迟,配置改了不等于用户看到的价变了。同一天同一个国家可能有两个'
                 '价,本卡每个价单独一行、不取均值,取均值会算出一个谁都没付过的数。本地价一般含当地税,折'
                 '回美元不等于标价。｜ Actual transacted price by market'
                 '.')),
   ("energy_repeat_and_monthly", "复购与月卡 · Repeat Purchase & Monthly Card", "table",
       # 2026-11-12 新建(Metabase 卡 462)。出处:需求文档 §4.5 / 团队包看板 4。
       # 🛑 一张卡四块,靠 `section` 列分开 —— 三块的量纲不同(人数 / 能量 / 美元),
       #   不要跨块相加,也不要把整表画成一张图。
       # 🛑 ③ 的消耗是**按 lotId 精确归属到月卡那一笔**的(txn.detail 是
       #   [{"lotId":..,"amount":..}] 数组,JSON_TABLE 拆开再 join)。
       #   不这么做会把同期从赠送层/购买层扣的能量算进来,第 0 天会虚高到到账额本身。
       # 🔴 月卡至今只有 6 人 8 笔:两种自动续费拼法 (:monthly / .monthly) 还是 0 行,
       #   商品类型没切。月卡那几块现在只读绝对人数。
       dict(top=40,
            cols=[("section","分块 Section","text"),
                  ("item","项 Item","text"),
                  ("app_line","业务线 Line","text"),
                  ("users","人数 Users","int"),
                  ("pct_of_buyers","占买过的人 %","d1"),
                  ("energy","能量 Energy","int")],
            note='一张卡四块:买过的人里第几次购买各有多少人、买的是能量包还是月卡、月卡到手之后每天花掉多少、到期有没有再买。第 2 次购买率 44.2%、第 3 次 26.7%。月卡到手是一次性 950 不是每天 80,所以第三块看的是花掉的速度,不是每天领了多少。月卡至今只有 6 个人,那几块只读绝对人数不要算比率。｜ Repeat purchase and monthly card; monthly card n=6.'
            )),
   ("churn_winback", "退订与挽回链路 · Churn & Win-back", "table",
       # 2026-10-22 新建(Metabase 卡 441)。整条链都在跑但看板上一张卡都没有;
       #   0.99 首批 10-22 到期,这条链马上从边缘变主战场。
       # 🔴 2026-10-29:两条链各补一个 ⓪ 级,用服务端 `subscription_event_log.cancel_reason`
       #   给出分母。⓪ 和 ① 是**两个数据源**,不是嵌套漏斗 —— 见 note。
       # 🔴 2026-11-20 改成一天一行一级(原来整段合计)。每天每级 15 行上下,
       #   top=75 大致是最近 5 天。**0 行是故意留着的** —— 某一级今天是 0 本身就是信号,
       #   行消失了反而看不出来。
       dict(top=75,
            cols=[("date","日期 Date","text"),
                  ("chain","链路 Chain","text"),
                  ("app_line","业务线 Line","text"),
                  ("step_no","级 Step","int"),
                  ("step","步骤 Name","text"),
                  ("events","次数 Events","int"),
                  ("users","人数 Users","int")],
            bar=["users"],
            note='一行是一天里的一级。两条挽回链:扣款失败走保留期弹窗,主动取消走取消弹窗和问原因。第 0 级来自服务端账本,第 1 级往下是客户端埋点,两者不同源也不嵌套,相除不是覆盖率,第 0 级只给量级参照。相邻级也不要相除。每天每级只有个位数,这张卡是看哪天断的,不要拿它算逐日转化率。显示为零的行是真的零,不是缺数。｜ One row per day per step; zeros are real, not missing.')),
   ('energy_top_spenders', '大客户与取消 · Top Spenders & Cancellations', 'table',
       dict(top=20,
            cols=[('spend_rank', '排名 Rank', 'int'),
                  ('user_id', '用户 User', 'text'),
                  ('country', '国家 Country', 'text'),
                  ('purchases', '成交笔数 Purchases', 'int'),
                  ('takehome_usd', '到手 Takehome $', 'd2'),
                  ('pct_of_all_takehome', '占总收入 %', 'd1'),
                  ('cost_usd', '服务成本 Cost $', 'd2'),
                  ('net_usd', '净额 Net $', 'd2'),
                  ('user_messages', '消息数 Messages', 'int'),
                  ('last_message_date', '最后一次聊 Last Chat', 'text'),
                  ('cancellations', '取消续费 Cancellations', 'int'),
                  ],
            bar=['takehome_usd', 'net_usd'],
            note='一行一个人,近 30 天按到手收入排序,占比的分母是全部到手收入,不是前 20 名的和。净额出现负数不是算错,聊得多的人服务成本会高过他付的钱。取消续费不是退款,关掉自动续费时这一期的钱并没有退回去,真正的退款现在没有数据源。 ｜ One row per person, ranked by takehome over 30 days. Negative net is not an error. Cancellations are not refunds.')),
 ]),
 ("⑧ 能量 · Energy", [
   ("energy_waterfall", "能量系统瀑布表 · Energy Waterfall", "table",
       # 2026-10-27 新建(Metabase 卡 444)。建卡时 soulmap_energy_offer_event 为 0 行。
       # 🔴 2026-10-29:**不再是壳** —— 能量系统 10-28 14:32:20 已上线,本卡出数了。
       #   empty_ok 仍然留着,但理由变了:现在一天只有个位数档位行,
       #   某一天一条都没有是完全可能的,仍不该让卡从看板上消失、也不该算进「缺 N」。
       dict(top=60,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("tier","档位 Tier","text"),
                  ("arm","分组 Arm","text"),
                  ("reached_users","到达人数 Reached","int"),
                  ("energy_users","能量用户 Energy Users","int"),
                  ("reached_pct","占能量用户 % of Energy","d1"),
                  ("accepted_users","接受 Accepted","int"),
                  ("declined_users","看了没点 Declined","int"),
                  ("cancelled_users","付款单取消 Cancelled","int"),
                  ("cancelled_within_3s_users","其中3秒内 <3s","int"),
                  ("accept_pct","接受率 %","d1")],
            bar=["reached_users","accept_pct"],
            empty_ok=True,          # 见 table 分支:能量系统还没上线,零行是预期不是故障
            note='一行 = 日期 × 档位 × 实验分组,到达、接受、拒绝都按人去重。分母是服务端真建了能量账户的人,不是实验分到 energy 臂的人,后者只有六成多真进了系统。看了没点是拒绝,付款单取消是进了商店页又退出来,两件事不能并着读。｜ Energy offer waterfall by tier and arm.')),
   ("energy_daily_in_out", "每天能量进出 · Energy Daily In & Out", "table",
       # 2026-11-04 重做(Metabase 卡 451)。原「能量流水」是日期 × 方向 × 来源,约 10 行/天。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("energy_in","入账 In","int"),
                  ("energy_out","扣费 Out","int"),
                  ("out_chat","聊天 Chat","int"),
                  ("out_voice","语音回复 Voice","int"),
                  ("out_tts","语音消息 TTS","int"),
                  ("out_character","创建角色 Character","int"),
                  ("chat_msgs_equiv","折合聊天条数 Msgs","int"),
                  # 2026-12-16:单价不再只由时间决定,折算列对新规则组偏低,见 SQL 卡头
                  ("chat_txns","聊天笔数 Chat Txns","int"),
                  ("adjust_energy","补偿换算 Adjust","int"),
                  ("spenders","花过能量的人 Spenders","int"),
                  ("energy_users","能量用户 Energy Users","int")],
            bar=["energy_out","spenders"],
            note='一行一天:今天进了多少、花了多少、花在哪。入账与扣费不相减成净额,赠送和购买混在一起,净额读不出意义,余额看能量钱包现状。补偿换算不算收入也不算消耗,已从两边排掉。折合聊天条数按固定单价折算,2026-12-14 起一部分用户按角色类型定价,这一列对他们偏低,读条数请看聊天笔数那一列。｜ Daily energy in/out and what it was spent on.'
            )),
   ("energy_daily_grants", "每天发放能量(按来源) · Energy Daily Grants", "table",
       # 2026-11-04 重做(Metabase 卡 452)。原「钱包三层」是日期 × 层 × 来源 × SKU,14 列。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("g_free_start","新用户起始 Free Start","int"),
                  ("g_first_out","第一次用完加送 First Out","int"),
                  ("g_refill","定时回满 Refill","int"),
                  ("g_push_enable","开推送 Push","int"),
                  ("g_recall","召回 Win-back","int"),
                  # 2026-11-28 从兜底列拆出来的六列,见 SQL 头部同日说明
                  ("g_checkin","签到 Check-in","int"),
                  ("g_ad","看广告 Rewarded Ad","int"),
                  # 2026-12-16:只能用于 Companion/Expert 的那一笔,和上面通用的看广告不是一回事
                  ("g_ce_ad","看广告·限定 Rewarded Ad (CE)","int"),
                  ("g_invite","邀请 Invite","int"),
                  ("g_gift","活动礼包 Campaign Gift","int"),
                  ("g_creator","创作者奖励 Creator Reward","int"),
                  ("g_oldplus","老 Plus 换算 Legacy Plus","int"),
                  ("g_other_bonus","其他来源 Other","int"),
                  ("g_purchase","购买 Purchase","int"),
                  ("g_subscription","订阅额度 Plan","int"),
                  ("g_total","合计发放 Total","int"),
                  ("granted_users","拿到能量的人 Users","int")],
            bar=["g_total","granted_users"],
            note='一行一天,来源做列。其他来源是兜底列,没单独成列的都在里面,所以各列加起来正好等于合计。'
                 '看广告有两列,限定那一列只能用于特定角色,两列不要相加。改价补偿和换单位不算发放,不在本'
                 '卡内。本卡只数发出去多少,不是用户手上还有多少。商品名不带数字,不能从名字推能量数。｜ '
                 'Daily energy grants by source. Other is a ca'
                 'tch-all, so the source columns add up to the'
                 ' total.')),
   ("energy_ad_reward_chain", "激励视频到账链路 · Rewarded Ad Credit Chain", "table",
       # 2026-12-02 新建(Metabase 卡 484)。出处《产品玩法》§15.5,此前看板对这个功能零覆盖。
       # 🔴 建它是因为出过一次**六天的静默故障**:11-18~11-24 安卓客户端完成 684 次/435 人,
       #   服务端回调 0、到账 0(AdMob 后台没存回调地址),而 g_ad 那一列只显示 0,
       #   和「没人看广告」长得一模一样。本卡的「客端未到账率」就是为这件事建的。
       # 🛑 客户端的**次数不可信**:11-30 实测发了 4,960 条(平时 150~270),
       #   按人头拆是 32 的整数倍,是重发 bug ⇒ 客户端侧一律 COUNT(DISTINCT uid),
       #   **不要顺手补一列客户端次数**。
       # 🛑 两半时效差一天:服务端实时、客户端 T+1 ⇒ 最后一天客户端各列必然是 0。
       dict(top=31, cols=[("date","日期 Date","text"),
                  ("srv_callbacks","回调 Callbacks","int"),
                  ("srv_granted","到账 Granted","int"),
                  ("srv_granted_users","到账人数 Granted Users","int"),
                  ("energy_granted","到账能量 Energy","int"),
                  ("hit_daily_cap_users","撞每日上限 Hit Cap","int"),
                  ("srv_duplicate","重复 Duplicate","int"),
                  ("srv_other","其它 Other","int"),
                  ("cli_users","客端看完人数 Client Users","int"),
                  ("cli_credited_users","客端到账 Credited","int"),
                  ("cli_uncredited_users","客端未到账 Uncredited","int"),
                  ("cli_uncredited_rate","未到账率","pct1"),
                  ("cli_failed_users","客端报错 Failed","int"),
                  ("entry_card_users","入口撞墙卡片 Card","int"),
                  ("entry_balance_users","入口钱包页 Balance","int"),
                  ("ios_users","iOS 人数 iOS Users","int")],
            bar=["srv_granted_users","cli_uncredited_rate"],
            note='一行一天。左半走服务端是实时的,右半走埋点晚一天,所以最后一天客端那几列是 0 不是业务'
                 '为 0。最该看的是未到账率,等于当天看完广告但没拿到能量的人占比。客端那几列都是当天去重'
                 '人数,同一个人可能既有到账又有未到账,三列相加会大于看完人数,不要相减。到账能量正常等于'
                 '到账次数。｜ Server side is real-time, client tele'
                 'metry lags a day.')),
   ("energy_wallet_snapshot", "能量钱包现状 · Energy Wallet Snapshot", "table",
       # 2026-11-04 新建(Metabase 卡 460)。原「钱包三层」的存量那一半,一行一个层、没有日期。
       dict(cols=[("app_line","业务线 Line","text"),
                  ("layer","层 Layer","text"),
                  ("lots","笔数 Lots","int"),
                  ("users","拿到的人 Users","int"),
                  ("granted_energy","发放能量 Granted","int"),
                  ("remaining_energy","剩余 Remaining","int"),
                  ("used_energy","已用 Used","int"),
                  ("used_pct","已用占比 Used %","d1"),
                  ("first_purchase_lots","其中首购 First Buy","int"),
                  ("next_expiry","最早到期 Next Expiry","text")],
            bar=["granted_energy","used_pct"],
            note='一行一个钱包层,全时段累计、没有日期,答的是现在用户手上还剩多少。三层的过期规则完全不同,买来的永不过期、订阅额度月底清零、赠送 14 天,剩余绝对不能跨层相加。最早到期只有两个新来源落了值,汇总会小一个量级。｜ Current wallet state by layer; never sum remaining across layers.'
            )),
   ("energy_ladder_progression", "能量档位推进 · Energy Offer Ladder", "table",
       # 2026-11-04 新建(Metabase 卡 458)。出处:产品玩法 §15.4 ②「聊天内阶梯优惠」。
       dict(cols=[("app_line","业务线 Line","text"),
                  ("tier","档位 Tier","text"),
                  ("shows_inline","聊天内曝光 Inline","int"),
                  ("shows_full","充值页曝光 Full","int"),
                  ("reached_users","到达人数 Reached","int"),
                  ("declined_users","看了没点 Declined","int"),
                  ("accepted_users","接受人数 Accepted","int"),
                  ("accept_pct","接受率 %","d1"),
                  ("advanced_users","推进到下一档 Advanced","int"),
                  ("advance_pct","推进率 %","d1")],
            bar=["shows_inline","reached_users"],
            note='全时段累计,一行一个档位,不按天拆,按天拆就看不出推进。分母是这一档有任何记录的人,不是只算曝光,有人只有接受没有曝光,只按曝光做分母会算出超过 100% 的接受率。推进率不是转化率,满 24 小时那条路也会推进。｜ Cumulative ladder L1-L5.'
            )),
   ("paywall_free_quota_line", "免费额度线 · Free Quota Line", "table",
       # 2026-10-22 复活(Metabase 卡 403)。原来窗口是「2026-09-25 起固定」,每天都在长,
       #   必定超 nginx 60 秒代理超时,长期抓不到数;改成近 3 天滚动后 25.8 秒。
       #   🛑 代价:看不到 10-15 / 10-20 这些历史切点。11-16 及以前的历史切点看
       #      _已落地改动台账.md(2026-11-23 起停止维护),之后的翻 Lark 变更表。
       dict(top=40,
            cols=[("date","日期 Date","text"),
                  ("reason","原因 Reason","text"),
                  ("free_total","免费额度 Free Total","int"),
                  ("rows_n","行数 Rows","int"),
                  ("sessions","会话 Sessions","int"),
                  ("total_min","最小 Min","int"),
                  ("total_avg","均值 Avg","d1"),
                  ("total_max","最大 Max","int")],
            note='只回答当前免费额度线是多少、这两三天有没有变,窗口是近 3 天滚动,不看历史。现在只应该'
                 '有一个取值 20,出现 10 就是还有旧分组的残留。空值是正常的,它来自两条不算额度的代'
                 '码路径。配置改了和数据里旧值消失之间差约一天。｜ Everyone is on 20 n'
                 'ow; a 10 means a leftover arm assignment.')),
   ("energy_free_voice_trial", "免费语音体验 · Energy Free Voice Trial", "table",
       # 2026-10-29 新建(Metabase 卡 454)。出处:产品玩法 §15.5 末「免费语音体验单独计数,不用能量」。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("kind","种类 Kind","text"),
                  ("uses","次数 Uses","int"),
                  ("users","人数 Users","int"),
                  ("energy_users","能量用户 Energy Users","int"),
                  ("users_pct","占能量用户 % of Energy","d1"),
                  ("uses_per_user","人均次数 per User","d1"),
                  ("refunded_uses","退回 Refunded","int")],
            bar=["uses","users"],
            note='免费语音体验不消耗能量,单独计数,两类各免费 4 次。不要和每天能量进出里的语音扣费相加,那是免费额度用完之后才开始扣的。人均次数接近 4 说明这批人快用完了。语音回复连续多天退回两到四成,而另一类几乎不退,问题出在语音生成那一路。｜ Free trial does not consume energy.')),
   ('energy_start_arm', '起始能量分臂对照 · Starting Energy Arm Comparison', 'table',
       # 2026-11-28 新建(Metabase 卡 481)。起始能量 A/B 11-25 18:05 开跑,此前看板零覆盖。
       #   只建这一张:上一个实验(能量定价 D-594)建了十张,停掉时七张要一起下线。
       # 🔴 2026-12-04:队列按 12-01 11:37 切两段。那一刻加了第三臂 B2,同时 B 臂停止分配,
       #   三臂的队列窗口完全不同(A 全程 · B 11-25~12-01 · B2 12-01 起)。原来三行并排,
       #   付费率和到手收入是「分组至今」累计 ⇒ A 有 9 天、B2 只有 3 天,B2 必然偏低。
       #   现在 A 臂在两段各算各的分母:前段比 A vs B,后段比 A vs B2。
       dict(top=12,
            cols=[('stage', '队列段 Stage', 'text'),
                  ('arm', '分组 Arm', 'text'),
                  ('surface', '端 Surface', 'text'),
                  ('start_energy', '起始能量 Start Energy', 'int'),
                  ('users', '分组人数 Users', 'int'),
                  ('msg5_rate', '发满5条 Sent 5+', 'pct1'),
                  ('msg10_rate', '发满10条 Sent 10+', 'pct1'),
                  ('msg20_rate', '发满20条 Sent 20+', 'pct1'),
                  ('day1_denominator', '次日分母 D1 Base', 'int'),
                  ('return_d1_rate', '次日回访 D1 Return', 'pct1'),
                  ('payers', '付费人数 Payers', 'int'),
                  ('pay_rate', '付费率 Pay Rate', 'pct1'),
                  ('takehome_usd', '到手 Takehome $', 'd2'),
                  ('takehome_per_user', '人均到手 Per User $', 'd4'),
                  ('numerator_over_denominator', '分子/分母 Numerator', 'text'),
                  ],
            bar=['users', 'msg5_rate'],
            note='实验分两段读。前段是 A 组起始二十能量、B 组十;后段加了 B2 组,起始也是二十但第'
                 '一次用完不再送十,同时 B 组停止分组。所以前段比 A 和 B,后段比 A 和 B2,A'
                 ' 组在两段各算各的分母,不要跨段比,也不要把两段的 A 相加。次日回访另有一个只含已过完'
                 '次日的分母。网页和 App 分开看。｜ Read the two stages sepa'
                 'rately: A vs B in the first, A vs B2 in the '
                 'second. Arm A has its own denominator in eac'
                 'h stage; never add the two A rows together.')),
 ]),
 # 2026-11-20 改名:原「付费墙实验 · Paywall Experiment」。paywall_placement_v1 实验
 #   2026-11-17 14:45:56 结束(所有人统一走 C 臂),分臂卡已全部下线,
 #   本区剩下的两张都不是实验卡 —— 名字再叫「实验」会让人以为还在跑。
 ("⑨ 付费与结账 · Paywall & Checkout", [
   ("paywall_triggers_side_by_side", "五道付费墙对比 · Paywall Triggers Side by Side", "table",
       # 🛑 2026-10-27 改名「四道墙」→「五道墙」。SQL 一行没动 —— 本卡从建卡起就是按 trigger
       #   动态分组、没有白名单,第五道墙 first_message_gate 一出现就自动有行。
       # 🛑 first_message_gate 不是 10-22 才有的:实测全量 344 次 / 126 人,
       #   最早 2026-10-01 01:49、最后 10-25 00:45,10-01~10-09 有过真实量级(单日最高 127 次/44 人),
       #   之后每天只剩 1~5 次。「只有 2 人 6 次」是「10-22 起」的切片,不是全部。
       # 2026-10-20 新建(Metabase 卡 425)。3.7.2 起 wall='chat' 里混了额度硬墙(message_quota)
       #   和软墙(quota_soft_wall),「wall='chat' = 撞上额度被挡住」这个老等式不成立了。
       #   本卡按 trigger 并排拆开,并把成交按 period_type 分成「免费试用 / 0.99」两列。
       # 🛑 occurred_at 是 UTC(实测差 8 小时),SQL 里已 CONVERT_TZ 到 SGT。
       dict(top=40,
            cols=[("date","日期 Date","text"),
                  ("trigger_cn","哪道墙 Trigger","text"),
                  ("shown_users","曝光 Shown","int"),
                  ("tapped_users","点订阅 Tapped","int"),
                  ("tapped_rate","点击率 Tap %","pct1"),
                  ("opened_users","开收银台 Billing","int"),
                  ("succeeded_users","成交 Done","int"),
                  ("succeeded_intro","其中 0.99 Intro","int"),
                  ("succeeded_trial","其中 免费试用 Trial","int"),
                  ("succeeded_rate","成交率 Done %","pct1")],
            bar=["shown_users","tapped_rate"],
            note='一行 = 一天 × 触发位置,只覆盖服务端那一路。现在最大的那道墙不在这张卡里:能量用完卡走另一套事件,要看它请用撞墙与撞墙之后。首条消息墙已经停了。一个用户一天可能撞多道墙,各行不能相加。所有人统一走 C 臂,没有分臂。｜ Server-side paywall only; everyone is on arm C.')),
   ("quota_wall_blocked_next", "撞墙与撞墙之后 · Quota Wall — Blocked & Next", "table",
       dict(top=30,
            cols=[("d","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("wall_kind","墙的种类 Wall Kind","text"),
                  ("blocked_users","撞墙人数 Blocked Users","int"),
                  ("blocked_events","撞墙次数 Events","int"),
                  ("events_per_user","人均次数 per User","d1"),
                  ("saw_paywall_24h","24h内看到付费墙 Saw Paywall","int"),
                  ("saw_paywall_pct","看到墙 %","d1"),
                  ("tapped_sub_24h","24h内点订阅 Tapped","int"),
                  ("tapped_sub_pct","点订阅 %","d1"),
                  ("billing_done_24h","24h内完成扣款 Billing Done","int"),
                  ("bought_energy_24h","24h内买了能量 Bought Energy","int"),
                  # 2026-12-16:这批人按规则不撞墙,不在本卡任何分子里,见 SQL 卡头
                  ("ce_new_cum","新规则组累计 New-rule Cohort","int"),
                  ("note","备注 Note","text")],
            bar=["blocked_users","saw_paywall_pct"],
            # 🔴 2026-11-03:加「能量用完卡」一路,见 SQL 卡头。两种墙绝不能相加。
            note='一行 = 一天 × 墙的种类,旧的免费额度墙和能量用完卡各一行,下游三级都是撞墙后 24 小时内。两行绝不能相加,同一个人在迁移前后可能两边都出现,而且分母不是同一批人。比率的分母是当天撞墙人数,每天都在动,读比率时要同时看第一列。最后一列是按规则不会撞墙的那批人,他们不在任何分子里,撞墙人数下降时先看这一列的量级。｜ One row per day × wall type; never sum the two.')),
   ("monetize_payment_funnel_daily", "付费漏斗 · Payment Funnel Daily", "table",
       # 2026-09-09 新建。付费链路 09-08~09 刚打通。
       #   选表格不选折线:① 量级个位数到几十,折线全是贴地的点;② 左右两半是两个源、时效不同,
       #   叠在一张图上会诱导跨源比较;③ 日报要精确读数,表格直读。
       #   与 Discover_search usage / Model_provider daily 一致,按 date 倒序。
       # 2026-09-11 随 SQL 改:付费墙曝光拆出专家墙 / 额度墙两列。
       #   客户端给额度墙补了曝光埋点(复用 paywall_viewed、带 source='plus_sheet'),上线后
       #   总数会从「只有专家墙」变成两墙混合,拆开才看得见那个口径断点、两墙也能各读各的。
       # 🔴 2026-12-02 删「其中·专家墙」和「其中 0.99」两列(SQL 侧同日删三列)。
       #   专家墙那个入口末次有数 2026-10-18、0.99 末次 2026-11-10,都是**结构性恒为 0**,
       #   不是量小 —— 留着会被读成「专家墙没人看 / 没人买 0.99」,实际是这两样已经不存在。
       #   🛑 曝光现在只剩「额度墙 plus_sheet」一个来源,所以不再有「两墙混读」的问题。
       dict(top=14,
            cols=[("date","日期 Date","text"),
                  ("paywall_users","付费墙曝光 Paywall","int"),
                  ("plus_paywall_users","其中·额度墙 Plus","int"),
                  ("purchase_started_users","发起购买 Started","int"),
                  ("purchase_started_rate","曝光→发起","pct1"),
                  ("purchase_recovered_users","找回成交 Recovered","int"),
                  ("purchase_completed_users","购买成功 Completed","int"),
                  # 2026-10-29 新增:非订阅购买单列。🛑 和订阅那几列是**并列的三类**,不要相加。
                  ("energy_pack_users","能量包 Energy","int"),
                  ("pass3day_users","3天通行证 Pass","int"),
                  ("purchase_canceled_users","用户取消 Canceled","int"),
                  ("paid_users","付费 Paid","int"),
                  ("new_subscription_apple","Apple","int"),
                  ("new_subscription_google","Google","int"),
                  ("restore_success_users","恢复成功 Restored","int")],
            bar=["paywall_users","new_subscription_users"],
            note='左半走埋点、滞后 1~2 天,右半走服务端、实时,两半不可相加也不可互验,最新一天左半为 0 是数据未到。真实成交等于成交加上找回成交,找回那一笔不会再发成交事件,只数后者约漏 15%。付费墙曝光现在只有额度墙一个来源,专家墙那个入口 2026-10-18 之后就没有了,相关的列已经删掉。｜ Left telemetry, right server-side.')),
   ("monetize_full_funnel_by_version", "全链路付费漏斗分版本 · Full Payment Funnel by Version", "funnel",
       # 2026-09-21 新建。
       # 🔴 2026-11-12:第 2~6 步由埋点(设备级)改为服务端(账号级),本卡由超时变成 4.9 秒。
       #   改法与实测见 SQL 卡头。看板侧只改了 note(八步 → 九步、去掉「暂停出数」)。
       #   🛑 新增的 `2_接到账号` 是**桥接损耗**那一级:10,440 台装机只有 7,597 台接得回账号,
       #      剩下 27% 在第 3 步往后必然算未达。原来这段流失藏在「点击角色卡」里面,
       #      看上去像「装了不点」;单列出来才读得对。
       # 🛑 队列起点写死 09-12(额度墙上线日),装机量不足 200 的版本并入「zz_其它版本合计」,
       #   不丢行,否则各版本之和对不上总数。
       # 🛑 `5_撞墙` 跨 10-28 不可比:旧免费额度墙正在被能量制替换,人数已腰斩。
       #   (原来这里写的「20/40/60 三档随机实验」2026-11-04 已实测不成立,只剩 20 和 30 两档。)
       dict(gsort="version", note='九步按 App 版本分组,队列是 2026-09-12 起新装的设备,装机量不足 200 的版本并入其它。第 1 步是埋点、按设备数,第 2 步起是服务端、按账号数。装机设备里只有七成三接得回账号,接不回的从第 3 步起一律算未达,所以第 2 步那段落差是桥接丢的,不是用户不点。｜ Nine steps by version; step 1 device-level, step 2 onward account-level.')),
   ("checkout_chain_server", "结账链路(服务端) · Checkout Chain (Server)", "table",
       # 2026-11-23 新建(Metabase 卡 477)。数据源 soulmap_energy_order,服务端 11-16 上线,
       #   此前看板上一张卡都没用过它。和下面那张「付款页成功率与真实失败」**并存不替代**:
       #   客户端那张有 ms_in_sheet 和 trigger,这张有完整时间戳、不漏报、带实验臂和档位。
       # 🔴 两个坑写在 SQL 卡头:① 11-19 之前没有客户端上报的链路字段(3.9.7 才上报);
       #   ② tapped_at 为空的是服务端回调补记的成交(全是 credited),混进分母会把到账率抬高。
       dict(top=45,
            cols=[("date","日期 Date","text"),
                  ("arm","弹窗 Arm","text"),
                  ("orders","订单 Orders","int"),
                  ("users","人数 Users","int"),
                  ("reported","走完流程 Reported","int"),
                  ("sheet_opened","开付款页 Sheet","int"),
                  ("got_result","有结果 Result","int"),
                  ("credited","到账 Credited","int"),
                  ("credited_rate","到账率 %","d1"),
                  ("user_cancel","用户取消 Cancel","int"),
                  ("err_not_allowed","错:不允许购买 Not Allowed","int"),
                  ("err_already_owned","错:已经买过 Owned","int"),
                  ("err_other","错:其他 Other","int"),
                  ("still_open","还没结束 Open","int"),
                  ("declined_insufficient_funds","被拒:余额不足 Declined","int"),
                  ("declined_then_no_retry","其中没再尝试 No Retry","int"),
                  ("credited_backfill","补记到账 Backfill","int")],
            bar=["reported","credited_rate"],
            note='一行是一天里的一个弹窗实验臂,这张卡从十一月十九日算起。补记到账是服务端回调记下的成交,'
                 '没经过客户端上报,不进前面几级的分母,否则到账率会被抬高。被拒那两列按人数算,后一列是其'
                 '中至今没再下过单的人,会随他们回来购买而变小。到账率分子不足十笔时留空。全屏那一组已经停'
                 '了,所有人统一走半屏。｜ One row per day per paywall arm'
                 '; the full-screen arm has ended and everyone'
                 ' is on half. The two decline columns count p'
                 'eople, and the second shrinks as they come b'
                 'ack.')),
   ("checkout_by_tier", "结账档位对比 · Checkout by Tier", "table",
       # 2026-11-23 新建(Metabase 卡 478)。和上面那张同源,那张按天、这张按档位横向比。
       # 🛑 **不拆天的理由是「比较档位需要分母」,不是「量小」** ——
       #   每档每天只有几单,按天拆比率全部读不出。要看逐日变化用上面那张。
       dict(top=12,
            cols=[("tier","档位 Tier","text"),
                  ("orders","订单 Orders","int"),
                  ("users","人数 Users","int"),
                  ("credited","到账 Credited","int"),
                  ("credited_rate","到账率 %","d1"),
                  ("user_cancel","用户取消 Cancel","int"),
                  ("cancel_rate","取消率 %","d1"),
                  ("errors","错误 Errors","int"),
                  ("err_not_allowed","错:不允许购买 Not Allowed","int"),
                  ("err_other","错:其他 Other","int")],
            bar=["orders","credited_rate"],
            note='只统计走完流程的单,十一月十九日起。最便宜的那一档掉得最多,而且失败几乎全是用户主动取消'
                 ',不是报错。空着的比率是分子不足十笔读不出,不是没有数据。各国显示的档位数不一样,冒出新'
                 '档位多半是显示范围变了,不是需求突然出现。｜ Completed-flow orders'
                 ' only; the cheapest tier drops the most, mos'
                 'tly via user cancellation. The tiers shown d'
                 'iffer by country.')),
   # 🛑 2026-12-03 下线「付款页成功率与真实失败」(Metabase 卡 433,SQL 已删,内容在 git 历史)。
   #   11-24 曾判「留作换之前的基线,不下线」,12-03 复核推翻:数据已经停了 20 天
   #   (最后有数 11-13),全表只剩 2~5 行、每行 3 个人,分子远不到十读不出。
   #   基线的价值是能回看,不是挂在页面上 —— 挂着只会让人把 11-13 的数读成现在。
   #   衰减是真实的功能退役:服务端 paywall_shown 从 10 月下旬每天 507~1,037 次
   #   单调掉到 11-18 起每天 3~16 次,旧订阅付费墙被能量体系接管、订阅 11-10 停售。
   #   能量制的结账看「结账链路(服务端)」和「结账档位对比」两张。
   # 软墙只挂在客户端 paywall_viewed 上 ⇒ 本卡走 host.firebase_event(T+1,最后一天偏低)。
   # 🛑 2026-12-03 下线「印度软墙转化」(SQL 已删,内容在 git 历史)。
   #   11-24 曾判「留作换之前的基线,不下线」,12-03 复核推翻,两条理由:
   #   ① 量已经读不出:近 7 天每天只有 1 条曝光、dismiss 100%、下游(点订阅/付款页/成交)全 0,
   #      最后有数 11-28。`trigger='quota_soft_wall'` 自 11-17 起恒为 0。
   #   ② **内容重复**:「五道付费墙对比」里本来就有「软墙(印度·可关)」那一行,同一批数。
   #   ⇒ 基线留在 git 历史和 backup/metabase_cards 里,不必挂在页面上。
   # 🛑 2026-12-03 下线「退订时点分讲话前后」(Metabase 卡 436,SQL 已删,内容在 git 历史)。
   #   订阅 11-10 停售后主动退订自然枯竭:全卡只剩 23 行、**每天 1 个退订人**,
   #   `before_speaking_rate` 因此非 0 即 100% —— 在一个人身上算比率没有意义,
   #   而页面上它看起来仍是一条会波动的曲线,比没有这张卡更容易读错。
   #   新建时(10-22)的那个结论「约 17% 的人一句话没说就退」留在 git 历史里备查。
   # 🛑 2026-10-27 摘牌:「印度·0.99首购率与次日回来 · India Intro & Return」(Metabase 卡 434)。
   #   原因:和下面这张只差一个 WHERE,**剔除版才是对的**(A 类实验广告的落地链路是断的,会污染分母),
   #   两个数并存只会在会上被问「到底看哪个」。
   #   处理方式:**只把 dashcard 从看板 24 摘掉,卡没有归档** —— 434 仍在 collection 里能单独打开。
   #   ⇒ 抓数侧不用加 SKIP_CARDS(fetch 遍历的是 dashcard,卡不在看板上就不会被抓)。
   #   恢复:先把 dashcard 加回看板 24,再把卡定义写回这里。
   #   🛑 2026-10-28:摘牌之后 435 成了印度这一块唯一的卡,**已把它的标题改回**
   #     「印度·0.99首购率与次日回来」(Metabase 卡名同步改了)。要恢复 434 的话,
   #     **记得把 435 的标题改回带「剔除A类实验广告」**,否则两张卡会同名。
   #   摘牌前的看板配置备份在 scratchpad/dashboard_24.bak_20261027.json
 ]),
 # ╔══════════════════════════════════════════════════════════════════════════╗
 # ║ 2026-11-19 新增:能量定价实验(Metabase 看板 25,卡 467~476)              ║
 # ║ 2026-11-26 按 arm 分组的七张全部下线,本区只剩下面三张通用卡          ║
 # ╚══════════════════════════════════════════════════════════════════════════╝
 # 原来是独立的一页 site/energy-ab.html,按 Chris 的决定并进主看板成为一个区。
 # 🛑 这十张全是 table ⇒ 不会进页头的「变化最大的 5 个数」(_movers 跳过 table/funnel),
 #    所以混进主看板的 raw_metrics.json 是安全的。
 # 🛑 分组来源是 soulmap_energy_pricing_arm(服务端 11-18 16:42 新建)。
 # 🔴 **2026-11-24 14:10 实验已整体停止**,Javier 决定,所有人回到每条 1 能量。
 #    停的理由不是数据而是公平性:被收 3.5 的正好是最忠实的用户,刚开始付钱(约第 30 条)
 #    价格就涨,像被误导。实验整段 11-20 16:50 ~ 11-24 14:10,约 3.9 天,A 775 人 / B 793 人。
 #
 # 🔴 **2026-11-26:按 arm 分组的七张(467~472 / 474)全部下线。**
 #    11-25 曾定「十张全保留,是实验的完整记录」,但那时漏了一件 ——
 #    卡的取数窗口是「11-20 以后注册的人」,**没有上界**。实验停的是分组,卡没停:
 #    A / B / out 三行冻在 11-24,而 `unassigned` 那一行**每天还在涨 900+**
 #    (11-26 已到 1,881 人,11-25 起就是当天全部新注册)。
 #    它和冻住的 A 722 / B 735 并排显示,很容易被读成「实验的第三组」。
 #    ⇒ 七张一起下线。**实验结论在文档里**(台账 2026-11-26 一节 + 口径 24.3x),
 #      卡在 Metabase 归档区可恢复,SQL 在 `Metabase/old/下线的卡/`。
 #    🛑 跨 11-24 14:10 比每条单价、能量消耗、付费率都不可比。
 ("⑩ 单位经济 · Unit Economics", [
   ('energy_company_margin', '产品逐日毛利 · Company Margin Daily', 'table',
       dict(top=21,
            cols=[('activity_date', '日期 Date', 'text'),
                  ('purchases', '成交笔数 Purchases', 'int'),
                  ('paying_users', '付费人数 Payers', 'int'),
                  ('takehome_usd', '到手 Takehome $', 'd2'),
                  ('cost_chat_usd', '聊天成本 Chat $', 'd2'),
                  ('cost_voice_usd', '语音成本 Voice $', 'd2'),
                  ('cost_usd', '成本合计 Cost $', 'd2'),
                  ('margin_usd', '毛利 Margin $', 'd2'),
                  ('margin_pct', '毛利率 %', 'd1'),
                  ],
            bar=['takehome_usd', 'margin_usd'],
            note='一行一天。毛利等于到手收入减服务成本,不含广告花费和人力。成本从 11-06 中午起才记齐,更早的日子毛利率会偏高。当天没有成交也照样出一行,跳过会让趋势看起来比实际好。 ｜ One row per day. Margin is takehome less serving cost, excluding ad spend. Days with no sales still get a row.')),
   ('energy_margin_band', '分条数段的每条毛利 · Margin by Message Number', 'table',
       dict(top=10,
            cols=[('message_band', '第几条 Message No.', 'text'),
                  ('messages', '消息数 Messages', 'int'),
                  ('users', '人数 Users', 'int'),
                  ('cost_usd', '成本 Cost $', 'd2'),
                  ('cost_per_message_usd', '每条成本 Cost/Msg $', 'd6'),
                  ('revenue_per_message_usd', '每条收入 Rev/Msg $', 'd6'),
                  ('margin_per_message_usd', '每条毛利 Margin/Msg $', 'd6'),
                  ('margin_pct', '毛利率 %', 'd1'),
                  ('numerator_over_denominator', '分子/分母 Numerator', 'text'),
                  ],
            bar=['messages', 'margin_pct'],
            note='一行一个条数档,分母是该档内的消息数。只统计近十四天注册的新用户,因为第几条是在窗口内从一数起的,放进老用户会把前十条那一档混满中段对话。聊得越久每条成本越高。换一个窗口长度,聊得最深那一档就会换成另一批人,两次读数不要直接比。｜ One row per message band; the denominator is messages in that band. Only users who signed up in the last 14 days, because the message number is counted from the start of the window.')),
   ('energy_per_energy_country', '分国家每能量到手 · Revenue per Energy by Country', 'table',
       dict(top=25,
            cols=[('country', '国家 Country', 'text'),
                  ('active_users', '活跃人数 Active Users', 'int'),
                  ('buyers', '买过 Buyers', 'int'),
                  ('energy_consumed', '消耗能量 Energy', 'int'),
                  ('takehome_usd', '到手 Takehome $', 'd2'),
                  ('cost_usd', '服务成本 Cost $', 'd2'),
                  ('takehome_usd_per_energy', '每能量到手 $/Energy', 'd6'),
                  ('numerator_over_denominator', '分子/分母 Numerator', 'text'),
                  ('net_usd', '净额 Net $', 'd2'),
                  ],
            bar=['energy_consumed', 'takehome_usd_per_energy'],
            note='一行一个国家,国家按注册时的地理位置判定,不是手机语言设置也不是商店地区。每能量到手等于该国到手收入除以该国消耗的能量,分子是付过钱的人,分母是所有消耗能量的人,两边不是同一批。消耗不足一百能量或买家不到十人的标读不出,澳洲就是后一种,四个买家里一个人占了绝大部分。净额不含广告花费。 ｜ One row per signup country. Revenue per energy is takehome divided by energy spent; the numerator and denominator are different groups of people. Rows with under 100 energy or fewer than 10 buyers are marked unreadable.')),
   ('energy_voice_per_charge', '语音生成与扣费比 · Voice Generations per Charge', 'table',
       dict(top=30,
            cols=[('activity_date', '日期 Date', 'text'),
                  ('voice_kind', '类型 Kind', 'text'),
                  ('shadow_charges', '生成时记账 Shadow', 'int'),
                  ('energy_charges', '实际扣费 Charged', 'int'),
                  ('vendor_calls', '厂商调用 Vendor Calls', 'int'),
                  ('vendor_calls_per_charge', '每次扣费几次生成 Ratio', 'd2'),
                  ('numerator_over_denominator', '分子/分母 Numerator', 'text'),
                  ('vendor_cost_usd', '厂商成本 Cost $', 'd2'),
                  ],
            bar=['vendor_calls', 'vendor_calls_per_charge'],
            note="一行一天,分母是当天的扣费次数。生成时记账和厂商调用两列几乎逐日相等,而实际扣费比它们低四成,说明语音在检查能量之前就已经生成了。11-13 之前老 Plus 用户不扣费,分母接近 0,那几天的比值读不出。 ｜ One row per day; the denominator is that day's charges. Generations run about 40% above charges, so audio is produced before the energy check.")),
 ]),
 ("⑪ 邀请 · Invite", [
   ("invite_funnel_guards", "新链路漏斗与防刷 · Invite — Funnel and Abuse Guards", "table",
       # 2026-11-20 改成一天一行(原来十行一级)。逐日的 pct_of_previous 已去掉 ——
       #   每天的量是个位数,那一列只会在 0% 和 100% 之间跳。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("cards_created","建卡 Cards","int"),
                  ("invites_sent","发出 Sent","int"),
                  ("invites_clicked","朋友点开 Clicked","int"),
                  ("friends_bound","朋友绑定 Bound","int"),
                  ("friends_started_chatting","朋友开聊 Chatting","int"),
                  ("rewards_to_friend","朋友侧奖励 Reward","int"),
                  ("bindings_total","防刷·绑定总数 Bindings","int"),
                  ("bindings_same_country","防刷·同国家 Same Country","int"),
                  ("bindings_same_device","防刷·同设备 Same Device","int"),
                  ("bindings_revoked","防刷·已撤销 Revoked","int")],
            bar=["invites_sent","friends_bound"],
            note='一行一天。建卡和发出之间不是转化关系,一人可建多卡、一卡可发多条。防刷四列的分母是绑定总'
                 '数,它和朋友绑定不是同一个口径,前者含不走这条链路进来的绑定。同国家那一列存的其实是同地'
                 '区不是同 IP,不是防刷信号。每天的量是个位数,看有没有就行,不要算逐日转化率。｜ On'
                 'e row per day. Cards created and invites sen'
                 't are not a funnel.')),
   ("invite_invitee_side", "被邀请人侧 · Invite — Invitee Side", "table",
       # 2026-11-20 改成一天一行(原来六行一步、整段合计)。同日换掉了三个死掉的步骤:
       #   incoming_shown / incoming_confirm / redeem via=referrer 自 10-14 起再无数据,
       #   深链接改成自动绑定不弹确认框了。详见 SQL 卡头。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("arrived_with_code","带回邀请码 Code Arrived","int"),
                  ("redeemed_via_link","走链接兑换 Via Link","int"),
                  ("redeemed_manual","手动输码 Manual","int"),
                  ("code_failed","输码失败 Code Failed","int"),
                  ("bound_notice","绑定提示 Bound Notice","int"),
                  ("bonus_notice","奖励提示 Bonus Notice","int"),
                  ("bound_on_server","服务端绑上 Bound (Server)","int")],
            bar=["bound_on_server"],
            note='一行一天。前六列来自客户端埋点按埋点日算,最后一列来自服务端表按绑定时间算,两边日界不同,同一天对不上是正常的。输码失败平时应该是零,不是零就要看码的下发有没有问题。每天的量只有个位数,看今天有没有就行,不要算转化率。｜ One row per day; client telemetry and server table use different day boundaries.')),
   ("invite_bonus_30msg", "30 条奖励发放 · 30-Message Bonus Grants", "table",
       # 2026-11-20 换数据源 + 改成一天一行。原来查的是 soulmap_invite_binding 的
       #   invitee_bonus_at / inviter_bonus_at,而那两列**自 11-13 起不再写入**
       #   (v2 策略 11-12 停,之后的 energy1 / card_v1 两侧都是 0)。
       #   新链路的奖励记在 soulmap_invite_send,详见 SQL 卡头。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("sends","发出 Sends","int"),
                  ("send_reward_n","发出即给 Send Reward","int"),
                  ("friend_gift_n","朋友侧已发 Friend Gift","int"),
                  ("merit_granted","邀请人侧已发 Granted","int"),
                  ("merit_blocked","被拦 Blocked","int"),
                  ("blocked_same_ip","拦:同IP Same IP","int"),
                  ("blocked_self_invite","拦:自邀 Self Invite","int"),
                  ("blocked_duplicate_code","拦:重复码 Dup Code","int"),
                  ("blocked_other","拦:其他 Other","int"),
                  ("legacy_bindings","旧链路绑定 Legacy Bound","int"),
                  ("legacy_granted","旧链路已发 Legacy Granted","int")],
            bar=["sends","merit_granted"],
            note='一行一天。新链路各列按邀请发出日归集,所以今天发出的邀请,它后面几天才产生的绑定和奖励会'
                 '回填到今天这一行,最近一两天的已发列天然偏低,不是奖励停了。被拦四列是防刷结果,其他那一'
                 '列不是零就说明服务端加了新的拦截原因。最后两列是旧链路对照,按绑定日算,同一天对不上是正'
                 '常的。｜ One row per day. New-flow columns are g'
                 'rouped by invite-sent date, so recent days b'
                 'ackfill.')),
   ("invite_redeem_by_source", "兑换结果按来源 · Redeem by Source & Reason", "table",
       # 2026-11-20 加 date:监控用,要看出哪天开始有某种失败。每天 2~4 行。
       dict(top=60,
            cols=[("date","日期 Date","text"),
                  ("via_cn","来源 Source","text"),
                  ("via","Source (raw)","text"),
                  ("reason_cn","原因 Reason","text"),
                  ("reason","Reason (raw)","text"),
                  ("ok","成功? OK","text"),
                  ("attempts","尝试 Attempts","int"),
                  ("users","人数 Users","int")],
            bar=["attempts"],
            note="一行是一天里的一种兑换结果,按来源和原因拆。这张卡是监控用的,看的是今天有没有、有几条,数本身很小,不要拿它算成功率或跨天比增幅。｜ One row per day per outcome; counts are small, use it as a monitor rather than a rate.")),
 ]),
 ("⑫ 质量与后端 · Quality & Backend", [
   ("capability_funnel_by_capability", "各能力数据可读性 · Capability Readability", "table",
       dict(top=40,          # 不填 sort = 保持 SQL 的 ORDER BY surfaced_7d DESC
            cols=[("capability","能力 Capability","text"),
                  ("readability","可读性 Readability","text"),
                  ("surfaced_7d","近7天出现 Surfaced 7d","int"),
                  ("delivered_7d","近7天送达 Delivered 7d","int"),
                  ("unknown_7d","近7天未知 Unknown 7d","int"),
                  ("delivery_rate_before_0819","08-19前送达率 % Pre-0819 Delivery","d1"),
                  ("reply_rate_before_0819","08-19前回复率 % Pre-0819 Reply","d1"),
                  ("surfaced_before_0819","08-19前出现 Pre-0819 Surfaced","int"),
                  ("delivered_before_0819","08-19前送达 Pre-0819 Delivered","int"),
                  ("unknown_top_reason","最大未知原因 Top Unknown Reason","text")],
            bar=["surfaced_7d"],
            note='每个能力一行,用于在日度健康卡报警后定位是哪些能力。送达率分近 7 天与 08-19 之前两段,后者是历史基线。｜ One row per capability; delivery is split into last 7 days and the pre-08-19 baseline.')),
   ("capability_funnel_daily_health", "能力链路日度健康 · Capability Chain Daily Health", "table",
       dict(top=30,          # 不填 sort = 保持 SQL 的 ORDER BY log_date DESC
            cols=[("log_date","日期 Date","text"),
                  ("status","状态 Status","text"),
                  ("caps_reporting_delivered","报 delivered 的能力数 Caps Reporting","int"),
                  ("caps_active","活跃能力数 Caps Active","int"),
                  ("surfaced","出现 Surfaced","int"),
                  ("delivered","送达 Delivered","int"),
                  ("unknown_events","未知 Unknown","int"),
                  ("replied","回复 Replied","int"),
                  ("delivery_rate_pct","送达率 % Delivery","d1"),
                  ("unknown_share_pct","未知占比 % Unknown","d1"),
                  ("top_unknown_reason","最大未知原因 Top Unknown Reason","text")],
            bar=["surfaced"],
            note='一天一行,看能力链路当天是否正常。状态由当天报送达的能力数判定,该列正常时送达率才有意义。｜ Daily health of the capability chain; the delivery rate is only meaningful when the status column is normal.')),
   ("chat_quality_daily_alerts", "对话质量每日告警 · Chat Quality — Daily Alerts", "table",
       # 2026-10-28 新建(Metabase 卡 449)。出处:埋点需求 §7「对话质量(每天自动算,
       #   不靠人看)」。该节四条标「System A」的判据**库里直接能算**,没等回传。
       # 【展示形式】表格,一天一行 —— 告警要的是「今天有没有、有几条」,
       #   且四类量级差几十倍(兜底 12 条 vs 回复 15 万条),画折线小的那条永远贴 0 轴。
       # 🛑 放在 ⑪ 风险 不放 ④ 对话:它不是对话指标,是「>0 即报」的告警。
       #   与下面的语言错配卡**剔除规则完全一致,两张必须同步改**。
       dict(top=20,
            cols=[("date_msg","日期 Date","text"),
                  ("host_msgs","模型回复数 Replies","int"),
                  ("blank_msgs","空回复 Blank","int"),
                  ("blank_pct","空回复率 %","d1"),
                  ("fallback_msgs","兜底话术 Fallback","int"),
                  ("fallback_pct","兜底率 %","d1"),
                  ("phone_like_msgs","疑似手机号 Phone?","int"),
                  ("email_msgs","邮箱 Email","int"),
                  ("arabic_slash_msgs","阿语模板残留 AR /ة","int"),
                  ("excluded_alert_msgs","被剔人群中的告警 Excluded","int")],
            bar=["host_msgs"],
            note='本卡只统计 SoulMap,不含 CityPLX。另有几张卡把两者并列成业务线两栏,本卡没有,不要和那些卡的合计相加或互相对比。分母是模型生成的角色回复,已剔开场白模板和主动问候。疑似手机号是宽判据,会误报,用途是大于 0 就去看一眼,不要算比率也不要写进对外材料。｜ Daily quality alerts on model-generated replies.')),
   ("chat_quality_lang_mismatch", "语言错配 · Chat Quality — Language Mismatch", "table",
       # 2026-10-28 新建(Metabase 卡 450)。出处:埋点需求 §7「语言对不上」。
       # 🛑 **不和 449 合卡**:449 的分母是 host 回复条数,本卡是「用户问—host 答」的
       #   配对数,两者不是一回事。口径清单 ⑥:分母不同必须拆成两张。
       # 【展示形式】表格,一行 = 一天 × 用户用的书写系统 —— 要回答的是
       #   「**哪种语言的用户**被用别的语言回」,是二维问题,折线画不下;
       #   且各语言配对量差两个量级(拉丁 8 千/天、天城文个位数)。
       dict(top=40,
            cols=[("date_msg","日期 Date","text"),
                  ("user_script","用户书写系统 User Script","text"),
                  ("pairs","配对数 Pairs","int"),
                  ("mismatch_pairs","错配 Mismatch","int"),
                  ("mismatch_pct","错配率 %","d1")],
            bar=["pairs","mismatch_pct"],
            note='本卡只统计 SoulMap,不含 CityPLX,不要和把两者并列的那些卡相加或对比。判的是书写系统不是语言,所以拉丁字母内部的错配判不出来,错配数是下界不是真实量,不要当语言错配率对外报。只看文字消息,语音那侧是转写文本。分母不足 30 的格子整行不出。｜ Lower-bound mismatch by writing system.')),
 ]),
 ("⑬ Super Power", [
   ("sp_memories_usage", "回忆页使用情况 · Memories Page Usage", "table",
       # 2026-10-20 新建(Metabase 卡 428)。Super Power 里唯一对所有角色都开的入口。
       # 🛑 这几步不是独立事件名,是 sp_step 的 params.step 取值 —— 按事件名查会一条都查不到。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("entry_tap_devices","点入口 Entry","int"),
                  ("open_devices","打开 Open","int"),
                  ("loaded_devices","加载完 Loaded","int"),
                  ("loaded_nonempty_devices","其中有内容 Non-empty","int"),
                  ("nonempty_rate","有内容率 Non-empty %","pct1"),
                  ("filter_devices","用了筛选 Filter","int"),
                  ("load_failed_devices","加载失败 Load Failed","int")],
            bar=["entry_tap_devices","nonempty_rate"],
            note='有内容率低是正常的,不是故障:入口对所有角色显示,大部分人的回忆本来就是空的。三级不是严格嵌套,加载完可能多于页面打开,不要相除当转化率,只看量级是否匹配。埋点次日入库,最后一天通常偏低。｜ A low non-empty rate is expected; the three steps are NOT a nested funnel.')),
   ("acceptance_power_charges", "Power 扣费验收 · Power-Source Energy Charges", "table",
       # 2026-11-13 新建(Metabase 卡 465)。出处:WW48 定稿 〇.8 待办 8(D-564)。
       # 🔴 定稿要三档都扣(活动每条 2、研究 10 / 50),实测**只上了活动这一档**:
       #   2026-11-10 14:08:56 第一笔,到 11-13 共 70 笔 / 18 人;研究两档 0 笔。
       #   🛑 定稿 〇.8 把待办 8 写成「未开始」、第一节写「现在线上没扣」——
       #      这两句到 11-10 14:08 就过期了,引用定稿要带上这个时点。
       # 🛑 档位靠 ABS(amount) 认,**没有单独的「活动/研究」列**。以后两种价格要是撞到
       #   一起(比如研究也改成 2),这张卡就分不开了,届时要让服务端加一列。
       # 🛑 没有扣费的那一天不出行(不是补 0),量只有 18 个人,单日别单独下结论。
       dict(top=40,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("charge_tier","档位 Tier","text"),
                  ("charges","扣费笔数 Charges","int"),
                  ("users","人数 Users","int"),
                  ("energy_spent","扣掉能量 Energy","int")],
            bar=["charges","users"],
            note='这张卡数的不是 Super Power。每条扣两能量的那些笔扣的是 A 类角色的回复,和'
                 '照片任务没有关系,照片走的是次数额度,一个能量都不扣。档位靠扣费金额认,没有单独的类型列'
                 '。卡名里的研究两档至今一笔都没有。没有扣费的日子不出行,不是补零。｜ 🛑 Despite'
                 ' the name, the rows here are Type A characte'
                 'r replies charged 2 energy each, not Super P'
                 'ower photo tasks (those consume no energy). '
                 'The two research tiers have never fired.'))
 ]),
 ("⑭ 附录 · Appendix", [
   ("retention_d1", "留存 D1(设备) · Retention D1", "long_dim",
       # 🛑 2026-10-27 卡头补口径(口径清单 ② / ⑥)。SQL 没动,只写清楚这是哪一套。
       dict(rate=("retained_users","new_users"), **RETENTION_DIMS,
            note='设备级:次日开 App 的设备 ÷ 装机当天的新设备。这一套和 D3、D7 同源同层级,留存曲线要连着读就用这张。另一张有效留存 D1 是账号级、分子是发消息,两者差 1.4 倍,不要互相比也不要相除。北极星用哪一套尚未统一,定之前这个数只当参考。｜ Device-level D1, same basis as D3/D7.')),
   ("discover_search_usage", "发现页搜索使用与质量 · Search Usage & Result Quality", "table",
       # 2026-09-09 新建。选表格不选折线:13 个指标折线放不下,而零结果率需要精确读数
       #   (40.0% 与 52.0% 的差别要看得出);且日均仅 33–467 次搜索、6–70 用户,折线噪声大。
       #   表格按 date 倒序 —— 纵向扫一列看趋势,横向扫一行看当天横截面,两种读法都在。
       # 不写 sort = 保持 SQL 的 ORDER BY date DESC(行序有含义)。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  # 2026-10-29 新增。30 天窗里有三代搜索,zero_result_rate 不是同一个指标。
                  ("search_era","搜索世代 Era","text"),
                  ("discover_users","发现页用户 Discover","int"),
                  ("search_users","搜索用户 Searchers","int"),
                  ("search_penetration_rate","搜索渗透率 Penetration","pct1"),
                  ("search_count","搜索次数 Searches","int"),
                  ("searches_per_user","人均次数 per User","d1"),
                  ("distinct_query_count","不同 query Distinct","int"),
                  ("repeat_search_rate","重复搜索率 Repeat","pct1"),
                  ("zero_result_count","零结果 Zero","int"),
                  ("zero_result_rate","零结果率 Zero %","pct1"),
                  ("narrow_result_count","1-20 结果","int"),
                  ("broad_result_count","21-399 结果","int"),
                  ("near_full_result_count","400+ 结果","int")],
            bar=["search_penetration_rate","zero_result_rate"],
            note='渗透率的分母是当天打开过发现页的人,不是 DAU;零结果率的分母是当天全部搜索次数。账号级,走服务端表,实时。窗口里有三代搜索,换代那两天已单独标出。零结果跨代不是同一个指标,语义搜索几乎总能返回些东西,不是搜不到的变少了。｜ Three search generations.')),
   ("discover_click_position_distribution", "点击位次分布 · Click Position Distribution", "long_dim",
       dict(rate=("numerator","denominator"), fmt="pct0", **POSITION_DIMS,
            note='每个子 tab 里点击落在哪些位次档,占该 tab 当天点击的比例,只用点击侧数据、不含曝光。发现页上报的设备只剩一小部分,占比算得出来但分母没有代表性。本卡按天出行、不跨天汇总,要当心的是把 30 天平着看。｜ Tap-side only.')),
   ("discover_character_daily_ctr", "每日角色 CTR · Daily CTR by Character", "long_dim",
       dict(rate=("numerator","denominator"), fmt="pct1", **CHAR_DAILY_CTR_DIMS,
            note='每天各角色在目录里的点击除以曝光,按累计点击取前 10,曝光不足 20 次的角色不出。O'
                 'verall 分旧版和 4.0 两条线,两边展示位置不一样,各算各的不要比高低;按角色看'
                 '那一栏是两版相加。点击不足 10 次的点不画,搜索不计入。曝光少的角色开头几天偏高再回落'
                 ',是小样本收敛不是变差。｜ Overall splits into legacy and'
                 ' 4.0 lines; the two cover different surfaces'
                 ', so read each on its own.')),
   ("discover_character_coverage", "角色覆盖 · Character Coverage", "line",
       dict(val="characters", cap=4,
            note='每天被曝光或被点击过的角色个数,不是用户数,近 14 天。对照基数是上线可见角色 763 个。搜索有意不算。跨 2026-10-29 不要前后对比,那天 For You 进了白名单、窗口同时由 30 天缩到 14 天。｜ Distinct characters impressed or tapped per day.',
            dims=[("metric","","metric")])),
   ("chat_daily_msgs_per_user", "当天人均消息数 · Daily Msgs per User (median)", "line",
       dict(val="user_messages", agg="median",
            note='当天每个用户发出的消息条数,不含 AI 回复。图上两条线是中位数和均值,均值被少数极端值拉高、中位数不会,两条线分得越开说明分布越偏,这时拿均值当典型用户就是错的,2026-11-03 起以中位数为准。均值那条就是原来的人均消息数,历史可以接着读。｜ Median and mean messages per user per day.',
            dims=[("overall","Overall",None)])),
   # 2026-11-19 修:dims 的标签原本被误写成一整段说明(粘贴时把上一张卡的 note 粘进来了),
   #   那个标签会显示在页面的维度切换按钮上,变成一个几十字的长按钮。说明挪回 note。
   ("chat_session_duration", "对话时长 · Session Duration (median min)", "line", dict(val="duration_min", agg="median",
       note="当天开始的每场会话首末消息间隔,取平均(仅含 2 条以上消息的会话)。图上两条线是中位数和均值,均值被少数极端值拉高、中位数不会,两条线分得越开说明分布越偏。｜ Avg minutes from a session's first to last message, for sessions with 2+ messages.",
       dims=[("overall","Overall",None)])),
   ("energy_legacy_migration", "老订阅迁移 · Legacy Subscriber Migration", "table",
       # 2026-11-04 新建(Metabase 卡 456)。出处:产品玩法 §15.7「老用户怎么迁」。
       dict(top=100,
            cols=[("date","续费日 Renew Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("days_to_renew","还有几天 Days","int"),
                  ("period_type","付费形态 Period Type","text"),
                  ("sub_status","订阅状态 Status","text"),
                  ("product_id","商品 Product","text"),
                  ("user_id","用户 User","int"),
                  ("in_energy_system","进了能量系统 In Energy","int"),
                  ("switched","已切 Switched","int"),
                  ("plan_energy_granted","已发订阅额度 Plan Energy","int"),
                  ("wallet_remaining","钱包余额 Wallet","int")],
            note='一人一行,队列是在册且自动续费、到期日在今天之后的订阅。老订阅切换前不限量,切换后每月 950 能量,切换点是 3.9.0 上架满 7 天后的第一个续费日。首购价、试用、促销这三类没有换算规则,最该盯,0.99 的人若照常发 950 会非常划算。｜ Legacy subscribers due to switch to 950 energy/month.'
            )),
   ("legacy_unlimited_status", "老不限量订阅 · Legacy Unlimited", "table",
       # 2026-11-12 新建(Metabase 卡 461)。出处:需求文档 §4.4 / 团队包看板 5。
       # 🔴 ①「老商品新开数」目标是 0,实际每天还有 1~12 笔。
       # 🔴 ② 【2026-11-13 改】**迁移已经发生,建卡当天写的「一个人都还没进」已经过期。**
       #   当天分两批:12:07:42 九人(energy_txn.source='oldplus_multi')、
       #   17:33:15 七十九人(source='oldplus_switch',每人 950)。
       #   soulmap_energy_legacy 已从 141 人涨到 158 人,其中 88 人 migrated_at 非空。
       #   🛑 **走的不是「每天 100 的过渡月」,是直接切每月 950** —— soulmap_energy_daily_plan
       #      到现在仍是 0 行 ⇒ entered_transition 读到的是「当天切过去的人数」,
       #      不是「当天在过渡月里的人数」。
       #   🛑 点过「Got it」的只有 2 人 ⇒ **它不是迁移的前置条件**,建卡当天推断的
       #      「先点 Got it、再等满 30 天后第一次续费」那条链路不成立。
       #   🛑 hit_daily_cap_users 那一列因此暂时读不出业务含义,只当「当天影子消耗 ≥100
       #      的人数」看,不要读成「被额度挡住的人」。
       # 🛑 `shadow_energy` 是**能量单位不是美元**:折美元要一个「每能量多少钱」的汇率,
       #   定稿里没给(§4.1 那个 $0.0066 是看广告送出的 coin 成本,不是服务成本)。
       dict(top=30,
            cols=[("date","日期 Date","text"),
                  ("app_line","业务线 Line","text"),
                  ("new_legacy_buys","老商品新开 New (目标0)","int"),
                  ("renewed_users","续上 Renewed","int"),
                  ("expired_users","到期没续 Expired","int"),
                  ("billing_issue_users","扣款失败 Billing Issue","int"),
                  ("renew_pct","续费率 %","d1"),
                  ("revenue_usd","收入 USD","d1"),
                  ("entered_transition","进过渡月 Transition","int"),
                  ("acked_notice","点过 Got it","int"),
                  ("active_legacy_users","当天在用 Active","int"),
                  ("hit_daily_cap_users","碰到每日额度 ≥100","int"),
                  ("shadow_energy","影子消耗 Energy","int"),
                  ("shadow_energy_per_user","人均影子消耗","d1")],
            bar=["new_legacy_buys","shadow_energy"],
            note='老的不限量订阅现在是什么状态,一行一天。老商品新开数的目标是 0,不是 0 就说明商店里'
                 '还买得到。迁移那一列读到的是当天切过去的人数。影子消耗是按能量制算出来的服务成本,但不真'
                 '的扣,单位是能量不是美元,要折美元得另外定汇率。｜ Legacy unlimited s'
                 'ubscriptions and the migration off them.')),
 ]),
]

# ── 专题页 ────────────────────────────────────────────────────────────
# 2026-12-22 新增。主看板 index.html 不受影响:这里只是把 SECTIONS 里同一批
# 卡规格换一组章节重新摆一遍,数据仍来自同一份 raw_metrics.json,不额外抓数。
# 🛑 这里只写 key,卡的口径、note、展示形式一律沿用 SECTIONS 里的定义 ——
#    改卡只改 SECTIONS 一处,专题页自动跟着变。
EXTRA_PAGES = {
    "report": {
        "h1": "SoulMap Report · 收入与单位经济",
        "sections": [
            # 第一节是 Loops 的 Report 看板那个写法:先看新人怎么一路走到付费,
            # 再看钱本身。前两张与主看板重复放,同一份数据渲两次,不多抓。
            ("① 新人到付费 · New User to Paying", [
                "growth_new_user", "ad_register_to_paywall",
                "newuser_pay_within_7d", "monetize_full_funnel_by_version"]),
            ("② 净利润 · Net Profit", ["energy_net_profit_weekly"]),
            ("③ 收入 · Revenue", [
                "revenue_daily_by_type", "revenue_first_time_payers", "revenue_renewals",
                "price_by_market", "energy_repeat_and_monthly", "churn_winback",
                "energy_top_spenders", "energy_legacy_migration", "legacy_unlimited_status"]),
            ("④ 能量 · Energy", [
                "energy_waterfall", "energy_daily_in_out", "energy_daily_grants",
                "energy_ad_reward_chain", "energy_wallet_snapshot", "energy_ladder_progression",
                "paywall_free_quota_line", "energy_free_voice_trial", "energy_start_arm"]),
            ("⑤ 付费与结账 · Paywall & Checkout", [
                "paywall_triggers_side_by_side", "quota_wall_blocked_next",
                "monetize_payment_funnel_daily",
                "checkout_chain_server", "checkout_by_tier"]),
            ("⑥ 单位经济 · Unit Economics", [
                "energy_company_margin", "energy_margin_band",
                "energy_per_energy_country", "energy_voice_per_charge"]),
        ],
    },
    "data-quality": {
        "h1": "SoulMap 数据与链路健康 · Data & Delivery Health",
        "sections": [
            # 划分依据:这一页放的是「出问题了要有人去修」的卡,不是用来做决策的。
            ("① 埋点与数据可信度 · Telemetry & Attribution", [
                "capability_funnel_by_capability", "capability_funnel_daily_health",
                "attribution_ad_source_coverage", "attribution_adjust_recon",
                "channel_start_success"]),
            ("② 回复与链路 · Response & Delivery", [
                "chat_quality_daily_alerts", "chat_quality_lang_mismatch",
                "retention_push_delivery", "energy_ad_reward_chain",
                "checkout_chain_server"]),
        ],
    },
    "chat-quality": {
        "h1": "SoulMap 对话质量 · Chat Quality",
        "sections": [
            # 划分依据:这一页只看「聊得怎么样」,不看角色怎么被发现(那是发现页的事),
            # 也不看聊完有没有付费(那在 Report 页)。
            ("① 聊得深不深 · Depth", [
                "chat_character_type_ab_funnel", "chat_engaged_new_user_rate",
                "chat_daily_msgs_per_user", "chat_session_duration"]),
            ("② 回复质量 · Response Quality", [
                "host_a_latency_and_depth", "chat_quality_daily_alerts",
                "chat_quality_lang_mismatch"]),
            ("③ 语音 · Voice", [
                "snapshot_voice_text_share", "voice_latency_miss", "voice_playback_reasons"]),
        ],
    },
}

# 🛑 EXTRA_PAGES 里只能写**独立卡**的 key。父卡表格里的列(如 g_ce_ad 是
#    每天发放能量的一列、plus_paywall_users 是付费漏斗的一列)写进来会直接报错 ——
#    它们跟着父卡一起显示,不需要也不能单独列。


def _sections_for(page=None):
    """主看板返回 SECTIONS 原样;专题页按 EXTRA_PAGES 重新摆同一批卡规格。"""
    if not page:
        return SECTIONS
    cfg = EXTRA_PAGES.get(page)
    if not cfg:
        raise SystemExit("未知的专题页 %r,可选:%s" % (page, ", ".join(EXTRA_PAGES)))
    spec_by_key = {spec[0]: spec for _sec, cards in SECTIONS for spec in cards}
    picked_sections = []
    for name, keys in cfg["sections"]:
        missing = [k for k in keys if k not in spec_by_key]
        if missing:
            raise SystemExit("专题页 %s 引用了 SECTIONS 里没有的卡:%s"
                             % (page, ", ".join(missing)))
        picked_sections.append((name, [spec_by_key[k] for k in keys]))
    return picked_sections


def _fmt_of(kind, pct, p):
    """每张图统一的小数格式:pct=百分比1位 / d1=1位小数 / int=整数。"""
    if p.get("fmt"): return p["fmt"]
    if pct: return "pct"
    if p.get("agg") in ("avg", "median"): return "d1"
    return "int"

def _finish(dims, p):
    """按 order 固定序列顺序 + 按 slfmt 改序列名(如 25→25%、position→位N、reason→中文)。"""
    order, slfmt, only = p.get("order"), p.get("slfmt"), p.get("only")
    for dm in dims:
        if dm.get("key") == "overall":   # overall(总计)不参与 only/order/slfmt,避免被过滤或改名
            continue
        data = dm["data"]
        if only:
            data = {k: v for k, v in data.items() if k in only}
        if order:
            od = OrderedDict((k, data[k]) for k in order if k in data)
            for k in data:
                if k not in od: od[k] = data[k]
            data = od
        if slfmt:
            data = OrderedDict((slfmt(k), v) for k, v in data.items())
        dm["data"] = data
    return dims

def build_card(metrics, mid, title, kind, p):
    base = dict(id=mid, title=title, kind=kind, note=p.get("note"))
    try:
        if kind == "funnel":
            rows = metrics.get(mid) or []
            if not rows or "step" not in rows[0]: return None
            if "grp" in rows[0]:   # 分组对比漏斗(如 adgroup):每组一条,可切换;取 step1 最大的前 8 组
                groups = {}
                for r in rows:
                    g = str(r["grp"]); st = r["step"]
                    groups.setdefault(g, {}); groups[g][st] = groups[g].get(st, 0) + _num(r.get("users"))
                # 2026-09-20:改自然序。原按字符串排,步骤 ≥10 级时 '10_'/'11_' 会排到
                #   '1_' 前面,漏斗第一级变成最后一步、成了 100% 基准(护栏卡实测 624%/761%)。
                def _sk(st):
                    h = str(st).split("_", 1)[0]
                    return (int(h), str(st)) if h.isdigit() else (1 << 30, str(st))
                steps = sorted({r["step"] for r in rows}, key=_sk); s1 = steps[0] if steps else None
                if p.get("gsort") == "version":   # 按版本号从大到小(如 2.5.1 > 2.5.0 > 2.4.2)
                    def _vk(g):
                        try: return tuple(int(x) for x in str(g).split("."))
                        except ValueError: return (0,)
                    order = sorted(groups, key=_vk, reverse=True)[:8]
                else:                              # 默认按 step1 量最大排
                    order = sorted(groups, key=lambda g: groups[g].get(s1, 0), reverse=True)[:8]
                base.update(steps=steps, weeks=order, defwk="first",
                            matrix={st: {g: groups[g].get(st, 0) for g in order} for st in steps})
                return base
            wcol = "wk_start" if "wk_start" in rows[0] else ("wk" if "wk" in rows[0] else None)
            if wcol:  # 长表(自动滚动近四周):step, wk_start, users
                def _wl(iso):   # 周六起始 → "M/D–M/D"(整周区间,别被当成单日)
                    d0 = datetime.strptime(iso, "%Y-%m-%d"); d1 = d0 + timedelta(days=6)
                    return f"{d0.month}/{d0.day}–{d1.month}/{d1.day}"
                wks = sorted({_nd(r[wcol]) for r in rows})[-4:]           # 最近 4 个版本周
                wmap = {w: _wl(w) for w in wks}
                matrix = {}
                for r in rows:
                    w = _nd(r[wcol])
                    if w not in wmap: continue
                    st = r["step"]; matrix.setdefault(st, {})
                    matrix[st][wmap[w]] = matrix[st].get(wmap[w], 0) + _num(r.get("users") or r.get("value"))
                base.update(steps=sorted(matrix.keys()), weeks=[wmap[w] for w in wks], matrix=matrix, defwk="last")
            else:     # 旧宽表:step + 各周列(动态读,不依赖 WEEK_ORDER)
                weeks = [k for k in rows[0].keys() if k != "step"]
                base.update(steps=[r["step"] for r in rows], weeks=weeks,
                            matrix={r["step"]: {w: _num(r.get(w)) for w in weeks} for r in rows})
            return base
        if kind == "table":
            # 表格卡:SQL 出什么就铺什么,渲染器不做聚合。用于排行榜这类
            # 折线/漏斗表达不了的形态(行数多、每行是一个实体、多列指标并列)。
            rows = metrics.get(mid)
            # 🛑 2026-10-22:`empty_ok=True` 的卡,**零行是结论不是故障**,要照常出卡
            #   (只有表头 + 卡头注释,前端显示「0 行」)。
            #   起因:431 每天续费 —— 全库没有一个人扣过第二次钱,这正是要让人看到的事;
            #   按老逻辑 return None,卡直接从看板上消失,那个结论也跟着没了,
            #   而且页头的「缺 N」会把它算成一张抓失败的卡。
            #   不加这个开关的卡保持原样:空 = 当缺卡处理,免得真的取数坏了被静默吞掉。
            if not rows:
                if not p.get("empty_ok"): return None
                base.update(kind="table", fmt=None,
                            cols=[{"k": c, "label": l, "fmt": f, "max": None}
                                  for c, l, f in p["cols"]],
                            rows=[], top=p.get("top", 20))
                return base
            # 🛑 2026-10-21:抓到的东西可能不是行数组 —— Metabase 出错时返回 HTTP 200 +
            #    错误对象(dict)。原来直接 rows[0] 会抛 KeyError: 0,卡上只显示「渲染失败: 0」,
            #    看不出到底怎么了。fetch 侧已加同样的检查,这里是第二道防线。
            if not isinstance(rows, list) or not isinstance(rows[0], dict):
                raise ValueError(
                    f"抓到的不是行数组({type(rows).__name__}),很可能是 Metabase 的错误响应:"
                    f"{str(rows)[:160]}")
            cols = p["cols"]                      # [(列名, 表头, 格式)] 顺序即显示顺序
            # 发布期间若抓数回退到旧 SQL 缓存，只把明确标为可缺的新增列留空。
            optional_cols = p.get("optional_cols", ())
            miss = [c for c, _l, _f in cols if c not in rows[0] and c not in optional_cols]
            if miss:
                raise ValueError(f"table 卡缺列 {miss},SQL 实际列: {list(rows[0])}")
            # sort 不填 = 保持 SQL 的 ORDER BY(2026-08-20 改)。
            # 改前是「不填就按 cols 第一列降序」,结果「行序本身有含义」的表(如用量分位的
            # 人群×计量口径)在 DataGrip 里对、上了看板就乱 —— 渲染器不该替 SQL 决定行序。
            # 代价:SQL 忘写 ORDER BY 的话行序就是数据库返回的顺序。写表格卡记得加 ORDER BY。
            srt = p.get("sort")
            if srt:
                rows = sorted(rows, key=lambda r: _num(r.get(srt)), reverse=True)
            # bar=需要画格内条形的列;每列各自按本列最大值归一化
            bars = {c: max([_num(r.get(c)) for r in rows] + [0]) for c in (p.get("bar") or [])}
            base.update(kind="table", fmt=None,
                        cols=[{"k": c, "label": l, "fmt": f, "max": bars.get(c)} for c, l, f in cols],
                        rows=[{c: r.get(c) for c, _l, _f in cols} for r in rows],
                        top=p.get("top", 20))
            return base
        if kind == "long_dim":
            # 长维度形状:一张卡自带全部维度,SQL 输出 date | dimension | dimension_value | 值列…
            # 每个 dimension 取值 = 一个维度选项卡,dimension_value = 该选项卡里的各条线。
            rows = metrics.get(mid)
            if not rows: return None
            r0 = rows[0]
            dim_col = "dimension" if "dimension" in r0 else ("dim_name" if "dim_name" in r0 else None)
            val_col = "dimension_value" if "dimension_value" in r0 else ("dim_value" if "dim_value" in r0 else None)
            if not dim_col or not val_col:
                raise ValueError(f"long_dim 需要 dimension/dimension_value 列,实际列: {list(r0)}")
            dc = _dc(rows)
            labels = p.get("dimlabels") or {}
            order  = p.get("dimorder") or []
            slorder = p.get("slorder") or {}          # 某个维度内部的固定线序
            buckets = defaultdict(list)
            for r in rows:
                buckets[str(r.get(dim_col))].append(r)
            keys = [k for k in order if k in buckets] + [k for k in buckets if k not in order]
            dims = []
            # 率类卡按"量"筛线,不按率:否则只有 1 个用户、恰好回访的小国会以 100% 排在最前
            # 排线/过滤用哪一列的"量":默认率卡用分母、量卡用值列。
            # volcol 可整卡指定,也可 {维度: 列} 分维度指定 —— 角色卡 CTR 必须按分子(点击)排,
            # 因为目录按字母序展示,曝光被顶得人人相近(实测 top5 全是 A 开头、都是 ~1960),
            # 按曝光取 top10 等于按首字母取,真正高 CTR 的角色永远进不来。
            volcol_cfg = p.get("volcol")
            # min_vol 可以是数,也可以是 {维度: 数} —— 同一张卡的各选项卡分母量级可能差几十倍
            # (实测角色卡漏斗:tap_rate 分母=曝光 最大 17379,chat_rate 分母=点击 最大 682,差 25 倍),
            # 用单一阈值会把小分母那个选项卡的线几乎全滤光。
            min_vol_cfg = p.get("min_vol", 0)
            for k in keys:
                min_vol = min_vol_cfg.get(k, 0) if isinstance(min_vol_cfg, dict) else min_vol_cfg
                vc = volcol_cfg.get(k) if isinstance(volcol_cfg, dict) else volcol_cfg
                vol_col = vc or (p["rate"][1] if p.get("rate") else p.get("val"))
                sub = buckets[k]
                volume = defaultdict(float)
                for r in sub:
                    volume[str(r.get(val_col))] += _num(r.get(vol_col))
                ser = _rate(sub, p["rate"][0], p["rate"][1], val_col, dc=dc) if p.get("rate") \
                      else _agg(sub, p["val"], val_col, p.get("agg", "sum"), dc=dc)
                if k in slorder:
                    # 固定线序;但同样按量过滤 —— 否则刚上线的小主题(如 1 人 100%)会以噪音线混进来
                    ser = OrderedDict((s2, v) for s2, v in ser.items() if volume.get(s2, 0) >= min_vol)
                    ser = _ord(ser, slorder[k])
                else:
                    keep = [s for s in sorted(ser, key=lambda s: volume.get(s, 0), reverse=True)
                            if volume.get(s, 0) >= min_vol][: p.get("cap", 8)]
                    ser = OrderedDict((s, ser[s]) for s in keep)
                dims.append({"key": k, "label": labels.get(k, "by " + k), "data": dict(ser)})
            if not any(d["data"] for d in dims): return None
            base.update(kind="line", pct=bool(p.get("rate")),
                        fmt=p.get("fmt", "pct" if p.get("rate") else "int"), dims=dims)
            return base
        rows = metrics.get(mid)
        if not rows: return None
        if p.get("where"):
            wc, wv = p["where"]; rows = [r for r in rows if str(r.get(wc)) == wv]
            if not rows: return None
        dc = _dc(rows)
        pct = p.get("pct", kind == "rate")
        dims = []
        rollup = p.get("rollup") or {}
        for key, label, by in p["dims"]:
            # 该维度配了 rollup:把 cap 交给聚合函数,尾部并成「其他」而不是丢掉
            rcap = rollup.get(key)
            ser = _rate(rows, p["rate"][0], p["rate"][1], by, dc=dc, cap=rcap) if kind == "rate" \
                  else _agg(rows, p["val"], by, p.get("agg", "sum"), dc=dc, cap=rcap)
            if rcap:
                pass                                   # 已在聚合层截断+归并,不再走 _cap
            elif not (p.get("only") or p.get("order")):
                ser = _cap(ser, p.get("cap", 6))
            dims.append({"key": key, "label": label, "data": {s: pts for s, pts in ser.items()}})
        dims = _finish(dims, p)
        base.update(kind="line", pct=pct, fmt=_fmt_of(kind, pct, p), dims=dims)
        return base
    except Exception as ex:
        base.update(kind="line", pct=False, fmt="int", dims=[], error=str(ex))
        return base

# ---------- 柔和统一配色 ----------
# 2026-09-10 由 8 色扩到 20 色。
#   改了什么:前 8 个保持原值不变(既有卡的配色不动),后面补 12 个。
#   为什么:by country 的 rollup 从 12 调到 20(见下),而前端取色是 P[i%P.length] ——
#          8 色下 20 条序列每色要重复 2~3 次,图例无法辨认。
#   后 12 个的构成:4 个原调色板没占用的色相(黄绿/青/品红/珊瑚)+ 原 8 色的深色版。
#   影响:第 9 条及以后的序列换色;前 8 条不变。深浅两档在明暗两种主题下都测过可读。
PAL = ["#6f9de0", "#5cbfa6", "#e0b366", "#9a8cd9", "#e0899f", "#7cc490", "#8b98ac", "#d69a72",
       "#8fb84a", "#4aa8c4", "#c46fb8", "#d4665c",
       "#3f6fb0", "#2f8f78", "#b0873a", "#6f5fa8", "#b05f78", "#4f9460", "#5b6878", "#a86f48"]
WKPAL = ["#bcd3f2", "#8fb4e6", "#6f9de0", "#4a79c9"]   # 4 版本周,由浅到深(旧→新)

# 卡名别名:现 Metabase 卡名 → 权威清单 metric_id(两种名字都能认)
ALIAS = {
    "growth_new_users": "growth_new_user",
    "growth_activated_new_users": "growth_new_activated_user",
    "growth_deep_new_users": "growth_new_activated_user",   # 2026-08-14 卡名 Activated → Deep(阈值≥3→≥5);旧名保留以便回滚
    "activation_first_msg_latency": "activation_user_first_latency",
    # 2026-08-18 卡名 card ctr → position ctr;Metabase 若未同步改名,旧名兜底
    "discover_character_card_ctr": "discover_click_position_distribution",
    "growth_meta_qcd_trend_by_creative": "growth_meta_daily_qcd_by_creative",
    "growth_meta_qcd_by_creative":       "growth_meta_daily_qcd_by_creative",
    "discover_character_position_ctr": "discover_click_position_distribution",
}

CSS = """
/* 不用 table-layout:fixed —— 固定布局会按列数均分宽度,长角色名和 host_id 必被截断。
   改成按内容撑开(min-width:100% 保证不足一屏时仍铺满),放不下由 .tblwrap 横向滚动。 */
.tbl{width:max-content;min-width:100%;border-collapse:collapse;font-size:12px}
.tbl th{position:sticky;top:0;background:var(--plane);color:var(--ts);font-weight:600;
  text-align:left;padding:7px 8px;border-bottom:1px solid var(--bd);white-space:nowrap;z-index:1}
.tbl td{padding:6px 8px;border-bottom:1px solid var(--grid);color:var(--tp);white-space:nowrap}
.tbl tr:last-child td{border-bottom:none}
.tbl tr:hover td{background:var(--plane)}
.tbl .num{text-align:right;font-variant-numeric:tabular-nums}
.tbl .bar{position:relative}
.tbl .bar>i{position:absolute;left:0;top:3px;bottom:3px;border-radius:2px;
  background:var(--acc);opacity:.16;pointer-events:none}
.tblwrap{max-height:380px;overflow:auto;border:1px solid var(--bd);border-radius:8px}
.tblmore{margin-top:8px;font-size:12px;color:var(--acc);cursor:pointer;user-select:none}
.tblmore:hover{text-decoration:underline}

:root{--surface:#fcfcfb;--plane:#f7f7f5;--tp:#1f2430;--ts:#5b6270;--mut:#9aa0ac;
--grid:#edeef1;--bd:#e7e8ec;--acc:#6f9de0;--stalefg:#9a6b2f;--stalebg:#f7efe1;--stalebd:#e3cfa8}
:root[data-theme=dark],@media (prefers-color-scheme:dark){}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--surface:#1b1c1f;--plane:#141517;--tp:#f2f3f5;
--ts:#b7bcc7;--mut:#7f8794;--grid:#2a2c30;--bd:#2f3237;--acc:#8fb4e6;--stalefg:#d9b076;--stalebg:#2b2519;--stalebd:#4a3f28}}
:root[data-theme=dark]{--surface:#1b1c1f;--plane:#141517;--tp:#f2f3f5;--ts:#b7bcc7;--mut:#7f8794;--grid:#2a2c30;--bd:#2f3237;--acc:#8fb4e6;--stalefg:#d9b076;--stalebg:#2b2519;--stalebd:#4a3f28}
*{box-sizing:border-box}body{margin:0;background:var(--plane);color:var(--tp);
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;font-size:14px}
header{padding:22px 26px 8px}h1{margin:0;font-size:19px;font-weight:650}
.meta{color:var(--mut);font-size:12px;margin-top:4px}
.meta.lag{margin-top:6px;font-size:11.5px;line-height:1.5;max-width:1000px;opacity:.9}
h2{font-size:14px;color:var(--ts);font-weight:600;margin:24px 26px 10px;letter-spacing:.02em}
.grid-cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;padding:0 26px}
@media (max-width:920px){.grid-cards{grid-template-columns:1fr}}
.card{background:var(--surface);border:1px solid var(--bd);border-radius:12px;padding:16px 18px 12px}
.card h3{margin:0 0 2px;font-size:14px;font-weight:600}
.toolbar{display:flex;gap:6px;margin:8px 0 4px;flex-wrap:wrap}
.tbtn{font-size:12px;color:var(--ts);background:transparent;border:1px solid var(--bd);
border-radius:999px;padding:3px 11px;cursor:pointer}
.tbtn.on{background:var(--acc);border-color:var(--acc);color:#fff}
.cw{position:relative;height:320px}
.empty{color:var(--mut);font-size:12px;padding:26px 0;text-align:center}
.banner{margin:8px 26px 2px;padding:10px 14px;border-radius:9px;font-size:12.5px;line-height:1.55;
background:rgba(240,180,60,.14);border:1px solid rgba(240,180,60,.55);color:var(--tp)}
/* 「今天变化最大的 5 个数」。五列网格:指标 | 比较的两天 | 前→后 | 变化量 | 切点提示。
   数字列一律 tabular-nums,否则五行的位数对不齐,一眼看不出谁大。
   窄屏(手机)退化成两列:指标占满一行,数字那组换行跟在下面。 */
.movers{margin:10px 26px 2px;padding:11px 14px 9px;border-radius:9px;
  background:var(--surface);border:1px solid var(--bd)}
.mv-h{font-size:13.5px;font-weight:700;color:var(--tp);margin-bottom:3px}
.mv-sub{font-size:11px;color:var(--mut);line-height:1.5;margin-bottom:8px}
.mv-drop{font-size:11px;color:var(--mut);line-height:1.5;margin-top:8px;
  padding-top:7px;border-top:1px dashed var(--bd)}
.mv-row{display:grid;grid-template-columns:minmax(0,1fr) auto auto auto minmax(0,1.1fr);
  gap:4px 14px;align-items:baseline;padding:5px 0;border-top:1px solid var(--grid)}
.mv-t{font-size:12.5px;color:var(--tp);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mv-s{color:var(--ts);font-weight:400}
.mv-dt{font-size:11px;color:var(--mut);font-variant-numeric:tabular-nums;white-space:nowrap}
.mv-n{font-size:12.5px;color:var(--ts);font-variant-numeric:tabular-nums;white-space:nowrap}
.mv-n b{color:var(--tp)}
.mv-ar{color:var(--mut);padding:0 1px}
/* 🛑 涨跌不上色。这张榜什么卡都可能上(新用户数、零结果数、扣款失败数……),
   涨不等于好、跌不等于坏 —— 用红绿会替读者下一个这张卡给不出的判断。
   方向交给 ▲/▼,颜色只负责让数字跳出来。 */
.mv-d{font-size:12.5px;font-weight:700;font-variant-numeric:tabular-nums;
  white-space:nowrap;color:var(--tp)}
.mv-c{font-size:11px;color:var(--stalefg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mv-all-cut{font-size:11.5px;color:var(--stalefg);background:var(--stalebg);border:1px solid var(--stalebd);
  border-radius:6px;padding:5px 9px;margin:0 0 7px;line-height:1.45}
.mv-empty{font-size:12px;color:var(--mut);padding:6px 0}
/* ---- change log ---- */
/* 限高约 10 条(每行约 29px),其余上下滑动 */
.chg-list{max-height:290px;overflow-y:auto;overscroll-behavior:contain;border-bottom:1px solid var(--grid)}
.chg-row{display:grid;grid-template-columns:auto auto minmax(0,1fr) auto;
  gap:4px 14px;align-items:baseline;padding:5px 0;border-top:1px solid var(--grid)}
.chg-d{font-size:11.5px;color:var(--mut);font-variant-numeric:tabular-nums;white-space:nowrap}
.chg-w{font-size:11px;color:var(--mut);white-space:nowrap}
.chg-x{font-size:12.5px;color:var(--tp);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* 🛑 状态不用红绿:「开关关着」不是坏事,只是还没生效。用底色区分「生效 / 没生效」即可。 */
.chg-s{font-size:11px;white-space:nowrap;border-radius:5px;padding:1px 7px;
  color:var(--mut);background:var(--grid)}
.chg-s.off{color:var(--stalefg);background:var(--stalebg);border:1px solid var(--stalebd)}
.chg-cut{color:var(--stalefg);font-weight:700;padding-right:3px}
.chg-x code{font-size:11.5px;background:var(--grid);border-radius:4px;padding:0 4px}
.chg-src{font-size:11px;color:var(--mut);padding:7px 0 0;line-height:1.45}
@media (max-width:720px){
  .chg-row{grid-template-columns:auto 1fr}
  .chg-x{grid-column:1/-1;white-space:normal}
  .chg-s{grid-column:1/-1;justify-self:start}
}
@media (max-width:720px){
  .movers{margin:10px 14px 2px}
  .mv-row{grid-template-columns:auto auto 1fr}
  .mv-t{grid-column:1/-1}
  .mv-c{grid-column:1/-1;white-space:normal}
}
.cnote{color:var(--mut);font-size:11.5px;margin:1px 0 4px;line-height:1.4}
.chead{display:flex;align-items:baseline;justify-content:space-between;gap:8px}
.chead h3{margin:0 0 2px}
.latest{font-size:12px;color:var(--acc);font-weight:600;white-space:nowrap}
/* 沿用上一次数据的卡:虚线边 + 斜纹底 + 角标。只加文字容易被忽略,所以整卡降级 —— */
/* 一张画得好好的图在展示旧数据,是这套看板最容易骗到人的状态。 */
.stalefoot{margin-top:6px;font-size:10.5px;font-weight:600;color:var(--stalefg);text-align:left}
.stalefoot::before{content:'⟳ ';opacity:.8}
.chips{display:flex;flex-wrap:wrap;gap:4px;margin:2px 0 5px}
.chip{font-size:11px;color:var(--ts);background:transparent;border:1px solid var(--bd);border-radius:999px;padding:2px 9px;cursor:pointer}
.chip.on{background:var(--acc);border-color:var(--acc);color:#fff}
.vlink{text-align:right;margin-top:4px;font-size:11.5px;color:var(--acc);cursor:pointer}
.vlink:hover{text-decoration:underline}
.modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:20;align-items:center;justify-content:center}
.modalbox{background:var(--surface);border:1px solid var(--bd);border-radius:12px;width:min(1000px,92vw);max-height:88vh;overflow:auto;padding:18px 20px;position:relative}
/* 2026-09-09 表格详情用更宽的弹窗。卡片本身是两列网格里的半屏格子,13 列的表在那里必须
   横向滚才能读全;点 View details 后用这个尺寸,常见屏幕一屏放得下。
   只给表格加,折线/漏斗仍用 1000px —— 那两种图放大到 1800px 反而稀疏。 */
.modalbox.wide{width:min(1800px,96vw)}
/* 详情里的表格给到 70vh,而不是卡片里的 380px */
.tbldetail .tblwrap{max-height:70vh}
.mtitle{font-size:15px;font-weight:600;margin-bottom:10px;color:var(--tp);padding-right:24px}
.mbody{min-height:320px;height:64vh}
.mclose{position:absolute;top:10px;right:14px;border:none;background:transparent;font-size:17px;cursor:pointer;color:var(--ts)}
.frow{display:grid;grid-template-columns:128px 1fr 52px;align-items:center;gap:8px;margin:2px 0}
.fconn{display:grid;grid-template-columns:128px 1fr 52px;gap:8px}
.fconn>span{grid-column:2;text-align:center;font-size:10px;color:var(--mut)}
.flab{font-size:11.5px;color:var(--ts);text-align:right;line-height:1.2}
.fbarwrap{display:flex;justify-content:center}
.fbar{background:var(--acc);color:#fff;text-align:center;border-radius:5px;padding:5px 6px;font-size:11px;font-weight:600;white-space:nowrap;min-width:24px}
.fpc{font-size:11px;color:var(--ts);text-align:right;font-weight:600}
.meta.src{margin-top:6px;line-height:1.55;max-width:1100px}
.meta.src b{color:var(--ts);font-weight:600}
.nav{position:sticky;top:0;z-index:8;display:flex;gap:6px;flex-wrap:wrap;align-items:center;
padding:8px 24px;margin-bottom:4px;background:var(--plane);border-bottom:1px solid var(--bd)}
.nav .nb{font-size:12.5px;color:var(--ts);background:transparent;border:none;border-radius:7px;padding:5px 12px;cursor:pointer}
.nav .nb:hover{background:var(--surface)}
.nav .nb.on{background:var(--acc);color:#fff}
.nav .sp{flex:1}
section{scroll-margin-top:56px}
.theme{position:fixed;top:14px;right:18px;background:var(--surface);border:1px solid var(--bd);
border-radius:8px;padding:5px 11px;font-size:12px;cursor:pointer;color:var(--ts)}
"""

STALE_MAX_DAYS = 14   # 抓失败时沿用上一次的值,超过这个天数就让卡消失。
                     # 不设上限的话,长期超时的卡(AI 响应时延等)会永久显示冻结数据,
                     # 比"图不见了"更危险:看的人不会怀疑一张画得好好的图。
                     #
                     # 2026-09-07 临时 3 → 14:Metabase 主机 502(nginx 活着、后面的
                     # Java 进程连不上,/api/health 也 502),抓数在 login() 就失败,
                     # 流水线每次都死在第一步 —— 好处是 index.html 没被覆盖,页面冻在
                     # 最后一版;风险在恢复那一刻:沿用来源是上一版 index.html 本身,
                     # 只要有一次跑够 25 张卡过了 guard 就会渲染+push,此时超过上限的卡
                     # 被删掉,而卡一旦从 index.html 消失,下次连沿用的来源都没有了。
                     # 当时已有 1 张卡沿用到 2026-09-03(4 天,已过原来的 3 天线)。
                     # Metabase 稳定后调回 3 —— 14 天的冻结数据本身也是误导。


def _load_prev(out_path: Path) -> tuple[dict, str | None]:
    """从上一次写出的 index.html 里取回 DATA —— 这个文件是入库的,所以 checkout 就有。
    不用 actions/cache、也不必把几十 MB 的 raw_metrics.json 提交进仓库。
    返回 ({metric_id: 卡对象}, 上一版的数据日期)。任何解析失败都退化成"没有上一版"。"""
    try:
        html = out_path.read_text(encoding="utf-8")
        i = html.index("{", html.index("const DATA"))
        data, _ = json.JSONDecoder().raw_decode(html[i:])
        cards = {c["id"]: c for sec in data.get("sections", []) for c in sec.get("cards", [])
                 if c.get("id")}
        run_date = data.get("run_date")
        if not run_date:              # 老版本页面没往 DATA 里写 run_date,退回解析页头
            m = re.search(r"数据 (\d{4}-\d{2}-\d{2})", html)
            run_date = m.group(1) if m else None
        return cards, run_date
    except Exception:
        return {}, None


def _carry(prev_cards: dict, mid: str, prev_date: str | None,
           title: str | None = None, note: str | None = None):
    """这次没抓到 → 沿用上一次的卡。stale 记的是数据真正的日期,沿用链上不刷新,
    否则一张永久超时的卡会天天显示"昨天",永远不过期。"""
    card = prev_cards.get(mid)
    if not card: return None
    # 🛑 2026-10-22:不沿用「上一次就渲染失败」的卡。
    #   原来不检查 error,于是一张失败的卡会被每天捞出来重显示一遍,
    #   错误信息一路传下去 —— 实测 425 四道墙并排的 `渲染失败: 0` 就是这么挂了两天的,
    #   而且页头的「缺 N」数不到它(它被当成"沿用旧值"而不是"缺")。
    #   改后:上次失败 + 这次没抓到 → 这张卡**不显示**,并计入「缺 N」。
    #   宁可少一张,也不要显示一张带错误的僵尸卡。
    if card.get("error") is not None or card.get("kind") == "unavailable": return None
    stale = card.get("stale") or card.get("fetched_at") or prev_date
    if not stale: return None
    try:
        age = (datetime.now().date() - datetime.fromisoformat(stale).date()).days
    except ValueError:
        return None
    if age > STALE_MAX_DAYS: return None
    out = dict(card); out["stale"] = stale
    # 🛑 2026-11-12:只沿用数字,不沿用口径说明 —— title / note 永远跟当前代码走。
    #   原来是整个 dict(card) 搬过来,于是一张常年超时的卡会把**它最后一次抓成功那天**
    #   的 note 一直顶在页面上。实测 11-12 全量改写 note 之后,8 张沿用旧值的卡里
    #   仍挂着旧的长版 note(还带着已经清掉的基建内部话),其余 77 张已是新版。
    #   🛑 cols / steps / matrix **不换** —— 它们和沿用下来的那批数字是配套的,
    #      换成新列会对不上数(比如新加的「业务线」列在旧数据里压根没有这一项)。
    if title is not None: out["title"] = title
    if note  is not None: out["note"]  = note
    return out


# ---------- 页头:今天变化最大的 5 个数 ----------
# 2026-10-28 新建。出处:埋点需求 §10 最后一行(Michael 10-28 要的每日例行)。
#
# 【为什么不从已渲染好的卡里取数】第一版是扫 build_card 的产物,结果只有 5 张卡够格 ——
# 渲染层拿到的比率卡只剩比率本身,**分子已经被除掉了**,没法做「分子 ≥ 30」这道门槛,
# 只能把比率卡整类排除,候选池就只剩 5 张,「前 5」等于「全部 5」,不成榜。
# ⇒ 改成直接读 raw 里的原始行,自己按天汇总 —— 这样比率卡的分子分母都在手上。
#
# ═══ 🛑 五条口径,已写在卡头上,不要在看板之外另解释 ═══
# ① **只比已过完的整天**:任何 `date >= run_date` 的点一律不参与。
#    服务端表是实时的,当天那条是半天数据;埋点表 T+1,当天那条根本还没入库。
#    拿它们去比,榜上天天是假跌 —— 这是这张卡最容易出的错,所以放在第一条。
# ② **分子 ≥ MOVERS_MIN_N(30),两天都要**。比率卡卡分子、绝对数卡卡值本身。
#    ⚠️ 这是 185 里请 Javier 拍板的那条(「按百分比排小分母霸榜」)的从严版,
#    他定了别的口径就改 MOVERS_MIN_N 一处。
# ③ **均值卡(`agg="avg"`)和中位数卡(`agg="median"`)不进榜** —— 没有分子,门槛 ② 落不到实处。
# ④ **表格卡和漏斗卡不进榜** —— 一行一个实体 / 一行一级,没有「今天这一个数」。
# ⑤ **一张卡只出一行**,取整卡总体(不拆维度),否则一张多序列的卡能占满五行。
#
# 排序按**相对变化**,但两天的绝对值、变化量、比率卡的分子**同时给** ——
# 只给百分比会把「40 → 80」和「4,000 → 8,000」混为一谈。
# 各卡的「最后两个完整日」可能不同(埋点 T+1、服务端实时),所以**日期逐行给**,
# 表头不写统一区间。
def _movers(metrics, run_date, top=None, cfg=None, history=None):
    """直接从 raw 行里算,不走 build_card。返回 (上榜的, 被压制的)。

    门槛和压制规则在 config/movers.json,见 _load_movers_config()。"""
    cfg = cfg or MOVERS_CFG
    top = top or cfg["top"]
    min_n = cfg["min_numerator"]
    skip_kind, skip_agg = tuple(cfg["skip_kind"]), tuple(cfg["skip_agg"])
    cand = []
    for _sec, cards in SECTIONS:
        for mid, title, kind, p in cards:
            if kind in skip_kind: continue                     # 口径 ④
            if not isinstance(p, dict): continue
            rows = metrics.get(mid)
            if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
                continue
            if p.get("where"):
                wc, wv = p["where"]
                rows = [r for r in rows if str(r.get(wc)) == wv]
                if not rows: continue
            if kind == "long_dim":
                # 🛑 long_dim 的同一天在**每个维度里各出现一行**,直接按天汇总会重复 N 倍。
                #   ⇒ 只取第一个维度那一桶(即卡上默认打开的那个选项卡)。
                r0 = rows[0]
                dim_col = ("dimension" if "dimension" in r0 else
                           ("dim_name" if "dim_name" in r0 else None))
                if not dim_col: continue
                have = []
                for r in rows:
                    k = str(r.get(dim_col))
                    if k not in have: have.append(k)
                if not have: continue
                first = next((k for k in (p.get("dimorder") or []) if k in have), have[0])
                rows = [r for r in rows if str(r.get(dim_col)) == first]
            if p.get("agg") in skip_agg: continue               # 口径 ③(中位数卡同均值卡)
            num, den = p["rate"] if p.get("rate") else (None, None)
            col = num or p.get("val")
            if not col: continue
            dc = _dc(rows)
            acc = defaultdict(lambda: [0.0, 0.0])              # 日 → [分子, 分母]
            for r in rows:
                d = r.get(dc)
                if d is None: continue
                a = acc[_nd(d)]
                a[0] += _num(r.get(col))
                if den: a[1] += _num(r.get(den))
            days = sorted(d for d in acc
                          if not (cfg["only_complete_days"] and run_date) or d < run_date)  # 口径 ①
            if len(days) < 2: continue
            d0, d1 = days[-2], days[-1]
            n0, n1 = acc[d0][0], acc[d1][0]
            if n0 < min_n or n1 < min_n: continue                           # 口径 ②
            if den:
                q0, q1 = acc[d0][1], acc[d1][1]
                if q0 <= 0 or q1 <= 0: continue
                # 🛑 「有分母」≠「是百分比」。`人均 Tab 打开次数`、`当天人均消息数`
                #   都是 rate 卡,但它们是**每人多少次**,fmt 写的是 d1。
                #   不看 fmt 一律按百分比显示,会把 1.82 次/人 印成 181.7%(第一版就是这样)。
                v0, v1 = n0 / q0, n1 / q1
                unit = "d1" if p.get("fmt") == "d1" else "pct"
            else:
                v0, v1, unit = n0, n1, p.get("fmt") or "int"
            if v0 == 0: continue
            cand.append(dict(key=mid, title=title, d0=d0, d1=d1, v0=v0, v1=v1, unit=unit,
                             n1=n1, delta=v1 - v0, rel=abs(v1 - v0) / v0,
                             cut=CUTOVERS.get(d1) or CUTOVERS.get(d0)))
    cand.sort(key=lambda m: m["rel"], reverse=True)
    return _suppress(cand, top, cfg.get("suppress") or {}, history, run_date)


def _suppress(cand, top, rules, history, run_date):
    """按相对变化从大到小取 top 条,中途跳过被压制的。

    🛑 压制 = **让位给下一名**,不是少显示一行 —— 榜上始终 top 行,
       否则「今天变化最大的 5 个数」会变成 3 个,读的人不知道少了什么。
    🛑 被压制的要能查:返回第二个列表,榜底列出来。悄悄藏起来比霸榜更糟。
    """
    max_per_cut = rules.get("max_per_cutover") or 0
    repeat_days = rules.get("repeat_days") or 0
    history = history if history is not None else _load_history()

    # 连续上榜几天了。按**有记录的日期**往回数,不按自然日 ——
    # 哪天没跑(周末、Actions 挂了)不该把连续计数打断。
    streak = {}
    if repeat_days and run_date:
        past = sorted((d for d in history if d < run_date), reverse=True)
        for k in {k for d in past for k in history[d]}:
            n = 0
            for d in past:
                if k not in history[d]:
                    break
                n += 1
            streak[k] = n

    picked, dropped, per_cut = [], [], defaultdict(int)
    for m in cand:
        if len(picked) >= top:
            break
        if max_per_cut and m["cut"] and per_cut[m["cut"]] >= max_per_cut:
            dropped.append(dict(m, why="same_cutover"))
            continue
        if repeat_days and streak.get(m["key"], 0) >= repeat_days:
            dropped.append(dict(m, why="repeat", streak=streak[m["key"]]))
            continue
        if m["cut"]:
            per_cut[m["cut"]] += 1
        picked.append(m)

    # 🛑 压制只在**有替补**时才算数。今天所有候选都跨同一个切点的时候(2026-11-19 就是),
    #    按规则压完榜上只剩 2 行 —— 「变化最大的 5 个数」给 3 个数更难读。
    #    ⇒ 补不满就按原顺序补回来,榜底说明为什么它们跨的是同一个切点。
    # 🛑 补回来的顺序:先补 same_cutover,repeat 的放最后。
    #    same_cutover 是「今天没得选」,repeat 是「它已经霸榜好几天了,故意让位」——
    #    反过来补会让连上三天的那张卡又回到榜上,压制等于白做。
    dropped.sort(key=lambda m: (m.get("why") == "repeat", m["rel"] * -1))
    refilled = []
    while len(picked) < top and dropped:
        m = dropped.pop(0)
        refilled.append(m)
        picked.append(m)
    picked.sort(key=lambda m: m["rel"], reverse=True)
    for m in refilled:
        m["refilled"] = True
    return picked, dropped


def _mvnum(v):
    return f"{int(round(v)):,}"


def _mvval(v, unit):
    if unit == "pct": return f"{v * 100:.1f}%"
    if unit == "d1":  return f"{v:.1f}"          # 每人多少次 / 多少条,不是百分比
    return _mvnum(v)


def _mvdelta(m):
    """百分比给 pp(百分点),每人多少次给 1 位小数,绝对数给整数差;括号里统一是相对变化。"""
    d = abs(m["delta"]); u = m["unit"]
    core = f"{d * 100:.1f}pp" if u == "pct" else (f"{d:.1f}" if u == "d1" else _mvnum(d))
    return f'{"▲" if m["delta"] > 0 else "▼"} {core} ({m["rel"] * 100:.0f}%)'


def _redline_block(metrics, run_date):
    """页头的红线区块(render_redline.py)。导入或计算失败都只少这一块,不影响主看板。"""
    try:
        import render_redline
        return render_redline.block_for_dashboard(metrics, run_date or "")
    except Exception as e:
        print(f"[redline] 跳过:{e!r}")
        return ""


def _changelog_html():
    """页头「最近改了什么」。纯常量渲染,不读数据 —— 它记的是别人告诉我们的改动,
    不是我们从库里算出来的东西,所以不该有任何查询逻辑。"""
    head = ('<div class="mv-h">' + 'Change log' + '</div>'
            '<div class="mv-sub">' + i18n.bi(
                f'最近 {CHANGELOG_DAYS} 天、<b>挑出影响读数的</b>,不是全量;一屏约 10 条,上下滑动看其余 '
                '｜ <b>🛑 上线时间 ≠ 生效时间</b> —— 带「代码在生产·未生效」「开关关着」的项'
                '现在读不出数,<b>那不是漏数</b> ｜ <b>⚑</b> = 读数切点,'
                '跨这个时刻的前后对比要当成两段读',
                f'Last {CHANGELOG_DAYS} days, <b>only changes that affect how numbers read</b> — not the '
                'full list; about 10 rows show at a time, scroll for the rest ｜ <b>🛑 Shipped is not the same as live</b>: items marked "in production, not '
                'enabled" or "switch off" produce no data yet, and <b>that is not missing data</b> '
                '｜ <b>⚑</b> = measurement cutover; comparisons across that moment must be read as two '
                'separate stretches') + '</div>')
    rows = []
    for when, team, what, status, is_cut in _changelog_recent(CHANGELOG):
        off = "" if status == "已生效" else " off"
        cut = '<span class="chg-cut">⚑</span>' if is_cut else ''
        rows.append(f'<div class="chg-row"><div class="chg-d">{when}</div>'
                    f'<div class="chg-w">{i18n.team_en(team)}</div>'
                    f'<div class="chg-x">{cut}{i18n.changelog_en(what)}</div>'
                    f'<div class="chg-s{off}">{i18n.status_en(status)}</div></div>')
    src = ('<div class="chg-src">'
           + i18n.bi(f'全量清单:{CHANGELOG_SRC}', f'Full list: {CHANGELOG_SRC}') + '</div>')
    return ('<div class="movers">' + head + '<div class="chg-list">' + "".join(rows)
            + '</div>' + src + '</div>')


def _movers_html(movers, dropped=(), run_date=None, write_history=False):
    _k = len(movers) or MOVERS_CFG["top"]
    _min_n = MOVERS_CFG["min_numerator"]
    head = ('<div class="mv-h">'
            + i18n.bi(f'今天变化最大的 {_k} 个数 · Biggest Movers', f'{_k} Biggest Movers Today')
            + '</div><div class="mv-sub">' + i18n.bi(
                '口径:只比<b>已过完的整天</b>'
                '(当天那条服务端只有半天、埋点还没入库)'
                f' ｜ 分子两天都要 ≥ {_min_n} ｜ 均值卡 / 表格卡 / 漏斗卡不进榜'
                ' ｜ 一张卡只出一行,取整卡总体'
                ' ｜ ⚠ = 比较窗口跨了切点,这一跳可能不是业务变化',
                'Method: only <b>complete days</b> are compared (today is half a day on the server side '
                f'and client telemetry has not landed) ｜ the numerator must be ≥ {_min_n} on both '
                'days ｜ median, table and funnel cards are excluded ｜ one row per card, taken at the '
                'card total ｜ ⚠ = the comparison window crosses a cutover, so the jump may not be a '
                'business change') + '</div>')
    if not movers:
        return ('<div class="movers">' + head +
                '<div class="mv-empty">' + i18n.bi(
                    f'今天没有分子两天都 ≥ {_min_n} 的指标 —— 是门槛拦住了,不是没有变化。',
                    f'No metric had a numerator ≥ {_min_n} on both days — that is the threshold '
                    'filtering them out, not an absence of change.') + '</div></div>')
    # 切点落在窗口里的时候,**五行往往全中同一个切点**(比如 AN 关停那天)。
    # 逐行重复五遍只会把真正的差异盖掉 ⇒ 全员相同就提到表头说一次。
    cuts = {m["cut"] for m in movers}
    shared = cuts.pop() if len(cuts) == 1 and all(m["cut"] for m in movers) else None
    refilled = [m for m in movers if m.get("refilled")]
    if shared:
        # 🛑 全员同切点时,下面那条「本榜有 N 行本该让位」就是重复 —— 并进来说一次。
        tail_zh = ('。今天没有别的指标够门槛,所以没让位' if refilled else '')
        tail_en = (' — no other metric cleared the threshold today, so none gave up its slot'
                   if refilled else '')
        head += ('<div class="mv-all-cut">' + i18n.bi(
            f'⚠ 本榜全部 {len(movers)} 行都跨了同一个切点:{shared}{tail_zh}',
            f'⚠ All {len(movers)} rows cross the same cutover: '
            + i18n.CUTOVERS_EN.get(shared, shared) + tail_en) + '</div>')
    rows = []
    for m in movers:
        rows.append(
            '<div class="mv-row">'
            f'<div class="mv-t">{m["title"]}</div>'
            f'<div class="mv-dt">{m["d0"][5:]} → {m["d1"][5:]}</div>'
            f'<div class="mv-n">{_mvval(m["v0"], m["unit"])} <span class="mv-ar">→</span> '
            f'<b>{_mvval(m["v1"], m["unit"])}</b>'
            + (('<span class="mv-s"> ' + i18n.bi(f'分子 {_mvnum(m["n1"])}',
                                                   f'numerator {_mvnum(m["n1"])}') + '</span>')
               if m["unit"] != "int" else "")
            + '</div>'
            f'<div class="mv-d">{_mvdelta(m)}</div>'
            + ('<div class="mv-c">⚠ ' + i18n.cutover_html(m["cut"]) + '</div>'
               if (m["cut"] and not shared) else '<div class="mv-c"></div>')
            + '</div>')
    # 被压制的要列出来 —— 压制是「让位给下一名」,不是把数藏起来。
    # 不写具体数值(那是让位的理由,不是今天要看的),只说是谁、为什么。
    foot = ''
    if refilled and not shared:
        cut = refilled[0]["cut"]
        foot += ('<div class="mv-drop">' + i18n.bi(
            f'本榜有 {len(refilled)} 行和上面某行跨的是同一个切点,按规则本该让位,'
            '但今天没有别的指标够门槛 —— 补回来凑满榜,读的时候当成同一件事的几个侧面。',
            f'{len(refilled)} of these rows cross the same cutover as a row above. They would '
            'normally give up their slot, but no other metric cleared the threshold today — '
            'read them as several facets of one change.') + '</div>')
    # 🛑 一旦发生过 refill,剩下这些让位就不是「被压制」了,是榜装满了 ——
    #    两条一起说会自相矛盾(既然补了 3 个,为什么还有 2 个让位?)。
    if dropped and not refilled:
        same = [m for m in dropped if m.get("why") == "same_cutover"]
        rep  = [m for m in dropped if m.get("why") == "repeat"]
        bits_zh, bits_en = [], []
        if same:
            names = " · ".join(i18n.split_title(m["title"])[0] for m in same)
            bits_zh.append(f'{len(same)} 项和榜上某行跨的是同一个切点({names})')
            bits_en.append(f'{len(same)} cross the same cutover as a row above')
        if rep:
            names = " · ".join(i18n.split_title(m["title"])[0] for m in rep)
            _rd = MOVERS_CFG["suppress"].get("repeat_days")
            bits_zh.append(f'{len(rep)} 项已连续上榜 {_rd} 天({names})')
            bits_en.append(f'{len(rep)} have been on the list for several days running')
        foot += ('<div class="mv-drop">' + i18n.bi(
            '另有 ' + " ｜ ".join(bits_zh) + ',已让位给下一名',
            'Also suppressed: ' + " ｜ ".join(bits_en) + ' — their slots went to the next rows')
            + '</div>')
    # 🛑 只在 --history 时写。本地随手渲染一次不该污染连续上榜的计数。
    if write_history and run_date:
        _save_history(_load_history(), run_date, [m["key"] for m in movers])
    return '<div class="movers">' + head + "".join(rows) + foot + '</div>'


def render(raw_path: Path, out_path: Path, write_history: bool = False,
           page: str | None = None, prev_path: Path | None = None):
    page_cfg = EXTRA_PAGES.get(page) if page else None
    if page:
        write_history = False      # 异常榜历史只由主看板那轮写,专题页不碰
    D = json.loads(raw_path.read_text(encoding="utf-8"))
    meta = D.get("_meta", {}); metrics = D.get("metrics", D)
    for a, c in ALIAS.items():          # 现卡名 → 权威 metric_id,两种都能认
        if a in metrics and c not in metrics: metrics[c] = metrics[a]
    # 专题页首次渲染时自己还没有上一版,沿用源指向主看板,
    # 否则本轮没刷到的卡会直接显示 unavailable。
    prev_cards, prev_date = _load_prev(Path(prev_path) if prev_path else out_path)
    direct = meta.get("sql_direct") or {}
    requested = set(direct.get("requested_keys") or [])
    refreshed = set(direct.get("cards") or [])
    last_success = direct.get("last_success") or {}
    missed = requested - refreshed
    fresh_metrics = {key: rows for key, rows in metrics.items() if key not in missed}
    sections, carried = [], []
    for sec, cards in _sections_for(page):
        built = []
        for spec in cards:
            key, title, _, settings = spec
            if key in missed:
                # 保留上一次的列和口径说明，避免把旧数贴上刚改的口径。
                card = _carry(prev_cards, key, last_success.get(key) or prev_date)
                if card:
                    carried.append(title)
                else:
                    card = dict(id=key, title=title, kind="unavailable", note=settings.get("note"))
            else:
                card = build_card(fresh_metrics, *spec)
                if card and key in refreshed:
                    card["fetched_at"] = last_success.get(key)
            if card is None:                       # 无数据 → 沿用上一次
                card = _carry(prev_cards, spec[0], prev_date,
                              title=spec[1],
                              note=(spec[3].get("note") if len(spec) > 3
                                    and isinstance(spec[3], dict) else None))
                if card: carried.append(card["title"])
            if card: built.append(card)
        if built: sections.append({"title": sec, "cards": built})
    chartjs = (HERE / "lib" / "chart.umd.min.js").read_text(encoding="utf-8")
    payload = json.dumps({"sections": sections, "pal": PAL, "wkpal": WKPAL,
                          "run_date": meta.get("run_date")}, ensure_ascii=False)
    failed = meta.get("failed") or []
    # 副标题第二行:说明埋点类图表的固有延迟。服务端库(留存/对话)不走这条链路,实时。
    #
    # 2026-09-07 重测(host.firebase_event.created_date,近 8 天):ETL 已提前到 SGT
    # 10:02 前后,不再是原先连续 5 天一分不差的 13:00。实测每个 event_date 的落库时点:
    #   20260906→09-07 09:02   20260905→09-06 10:02   20260904→09-05 10:01
    #   20260903→09-04 10:03   20260902→09-03 11:03   20260901→09-02 10:01
    #   20260831→09-01 10:02   20260830→08-31 10:03
    # 灌数本身只花 ~20 秒,但时点在 09:02~11:03 之间浮动 ⇒ 对外只能说"11:00 之后",
    # 说 10:00 会在 ETL 迟到那天(如 09-03 的 11:03)变成谎话。
    # 2026-10-20 扩写。原来只说了客户端埋点的延迟,但本页从 10-20 起同时抓看板 18 和 24,
    # 服务端表的卡(额度墙/付费墙/邀请/回传对账/参考照)是**实时**的,和客户端埋点表差一天。
    # 🛑 看板上没有任何手动导入的数据 —— 全是 Metabase 跑 SQL 查生产库。
    #   385/386 的漏斗来自 soulmap_app_launch 归因。376/386 的 Meta 指标及卡 485
    #   来自 host.meta_ad_cost_daily，使用广告账户报表日。
    # 不说清楚的话,同一页上把「服务端今天的数」和「客户端昨天的数」并排读会误判。
    lag_note = i18n.bi(
        '每天自动刷新 12 次(新加坡时间每两小时一轮,偶数点 :15)。'
        '客户端埋点表要等 11:00 的 ETL ⇒ <b>12:15 之前那几轮,埋点卡的最后一天是前天</b>',
        'Auto-refreshed 12x daily (every 2 hours, even hours at :15 SGT). '
        'Client-side event tables wait for the 11:00 ETL, so on runs before 12:15 '
        '<b>those cards end one day earlier</b>')
    source_note = i18n.bi(
        '🛑 本页全部来自生产库,但两类表的新鲜度差一天:'
        '<b>服务端表</b>(额度墙 / 付费墙 / 邀请 / 回传对账 / 参考照 / 推送发送)= <b>实时</b>;'
        '<b>客户端埋点表</b> host.firebase_event(版本覆盖 / 语音 / 回忆页 / 各国首日深度)= <b>T+1</b>,'
        '每天 11:00(SGT) 前入库前一天的数据 ⇒ <b>这些卡最后一天偏低或为 0,是没入库不是业务为 0</b>。'
        '🛑 埋点表有两个坏日子:<b>11-30</b> 次数虚高约 37 倍;<b>12-04</b> 只入库 18% 的设备,'
        '次数虚高约 11 倍、而且<b>分母完整分子塌陷</b>(如「渠道启动成功率」12-04 那行的 2.7%),'
        '这两天的埋点卡一律不作数。',
        '🛑 Every card queries the production database, but the two kinds of tables are a day apart: '
        '<b>server tables</b> (quota wall, paywall, invites, postback reconciliation, reference photos, '
        'push sends) are <b>live</b>; the <b>client telemetry table</b> host.firebase_event (version '
        'adoption, voice, memories page, day-0 depth by country) is <b>T+1</b>, landing the previous '
        'day before 11:00 SGT ⇒ <b>a low or zero last day on those cards means not yet loaded, '
        'not zero business</b>. '
        '🛑 Two bad days in the telemetry table: on <b>Nov 30</b> event counts are inflated ~37x; '
        'on <b>Dec 4</b> only 18% of devices were loaded, so counts are inflated ~11x and '
        '<b>denominators stay intact while numerators collapse</b> (e.g. the 2.7% on Dec 4 in '
        'Channel Start Success). Telemetry cards do not count on these two days.')
    _boards = ",".join(str(x) for x in (meta.get("dashboard_ids") or [meta.get("dashboard_id","?")]))
    _n = sum(len(s["cards"]) for s in sections)
    _meta_zh = (f'数据 {meta.get("run_date","?")} · Metabase 看板 {_boards} · {_n} 卡'
                + (f' · 本轮未更新 {len(failed)}' if failed else '')
                + (f' · 沿用旧值 {len(carried)}' if carried else ''))
    _meta_en = (f'Data {meta.get("run_date","?")} · Metabase dashboards {_boards} · {_n} cards'
                + (f' · {len(failed)} not refreshed' if failed else '')
                + (f' · {len(carried)} carried over' if carried else ''))
    _h1 = page_cfg["h1"] if page_cfg else 'SoulMap 看板 · SoulMap Dashboard'
    hdr = (f'<header><h1>{_h1}</h1><div class="meta">'
           + i18n.bi(_meta_zh, _meta_en) +
           f'</div><div class="meta lag">{lag_note}</div>'
           f'<div class="meta src">{source_note}</div></header>'
           + (f'<div class="banner">{BANNER}</div>' if BANNER else '')
           # 2026-12-21:红线区块放在最前面。算不出来时返回空串,页头照常。
           # 专题页关掉:它们是全看板口径,会列出本页没有的卡,点不过去。
           + ('' if page_cfg else _redline_block(metrics, meta.get("run_date")))     # 用全量:每行自带日期,本轮没刷到的卡沿用上次的数
           # 2026-10-28:「今天变化最大的 5 个数」放在横幅之后、卡片之前 ——
           # Michael 要的是「看板顶部」,但它不能盖住上面那条新鲜度说明,
           # 因为这张榜的第一条口径(只比完整的天)正是从那条说明来的。
           + ('' if page_cfg else _movers_html(*_movers(fresh_metrics, meta.get("run_date")),
                          run_date=meta.get("run_date"), write_history=write_history))
           # 2026-10-30:changelog 放在 Movers **之后** —— Movers 是「今天的数怎么变的」,
           # changelog 是「为什么会这么变」,先看现象再看原因。
           + _changelog_html())
    # 中英切换:把页面上每条中文文案映射到英文,JS 按文本节点替换(见 i18n.py)
    lang_table = json.dumps(i18n.build(sections), ensure_ascii=False)
    doc = f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SoulMap 看板 · SoulMap Dashboard</title>
<style>{CSS}{i18n.CSS}</style></head><body>{i18n.BUTTON}{hdr}<div id="root"></div>
<script>{chartjs}</script>
<script>const DATA={payload};</script>
<script>const I18N={lang_table};</script>
<script>{APP_JS}</script>
<script>{i18n.JS}</script></body></html>"""
    # 一张卡都没有就不要写 —— 写出去等于把上一版好页面覆盖成空白,而且下次连沿用的来源都没了。
    # workflow 的 guard 正常会先拦住(抓不满 25 张就不 render),这里是第二道,防手工误跑。
    if not sections:
        raise SystemExit("✗ 一张卡都没建出来,拒绝写出 —— 保留上一版页面。"
                         "检查 raw_metrics.json 是否为空,或上一版数据是否已超过 "
                         f"STALE_MAX_DAYS={STALE_MAX_DAYS} 天。")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    print(f"写出 {out_path} ({len(sections)} 板块, {sum(len(s['cards']) for s in sections)} 卡"
          + (f", 沿用旧值 {len(carried)}: {carried}" if carried else "") + ")")

APP_JS = r"""
const $=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e;};
// Metabase query/json 把 >=1000 的数返回成带千分位逗号的字符串("1,184"),
// 直接 +v 会得到 NaN。Python 侧 _num() 早就处理了,JS 侧 2026-08-20 之前一直没处理 ——
// 后果是所有 table 卡里 >=1000 的整数列全显示 NaN(<1000 的正常,所以很容易漏掉)。
function toNum(v){return typeof v==='string'?+v.replace(/,/g,''):+v;}
function fmtV(v,fmt){if(v==null)return'';v=toNum(v);if(!isFinite(v))return'';
  // 按模式匹配,不再逐个列举 —— 2026-08-18 踩过:注册表用了 pct1,这里没实现,
  // 于是掉到末尾的 Math.round,0.2027 显示成 0、0.5137 显示成 1,三张卡静默显示错值。
  // pct/pct0/pct1/pct2… 与 d1/d2… 现在一律走通用分支,加新格式不必改这里。
  const mp=/^pct(\d*)$/.exec(fmt); if(mp)return(v*100).toFixed(mp[1]===''?1:+mp[1])+'%';
  const md=/^d(\d+)$/.exec(fmt);   if(md)return(+v).toFixed(+md[1]);
  return Math.round(v).toLocaleString();}
const STEPMAP={'打开':'打开 Open','Welcome':'Welcome','进入onboarding':'进入 Onboarding',
 '完成onboarding':'完成 Onboarding','用户首条':'用户首条 First Msg','activated(3+)':'激活 Activated ≥3',
 'deep(5+)':'深度 Deep ≥5','deep(10+)':'深度 Deep ≥10',
  '开始onboarding':'开始 Onboarding','选topic':'选 Topic',
  '看到角色目录':'看到角色目录 Catalog Shown','选择角色':'选择角色 Character Picked',
  '收到通知':'收到通知 Received','有反应':'有反应 Reacted',
  '点开通知':'点开通知 Opened','点开后聊天':'点开后聊天 Chatted (30min)',
  '弹出权限窗':'弹出权限窗 Prompt Shown','授权通过':'授权通过 Granted',
  '拿到token':'拿到 Token','服务端注册':'服务端注册 Registered',
  '看到目录':'看到目录 Catalog Shown','看到角色卡':'看到角色卡 Cards Seen',
  '点击角色':'点击角色 Character Tapped','发出首条':'发出首条 First Msg',
  '冷启动展示':'冷启动展示 Cold Shown','种子星点击':'种子星点击 Seed Tap','转成实心星':'转成实心星 Owned',
  // 2026-09-21 补:激活两张漏斗卡 2026-09-15 由轮数改为累计句数后,这六级一直没进 STEPMAP,
  //   图上显示的是中文裸名。句数口径为服务端全历史累计,见对应 SQL 头部。
  '累计1句':'累计1句 ≥1 msg','累计3句':'累计3句 ≥3 msgs','累计5句':'累计5句 ≥5 msgs',
  '累计10句':'累计10句 ≥10 msgs','累计20句':'累计20句 ≥20 msgs',
  '单host累计20句':'单host 20句 ≥20 w/ one host',
  // 2026-09-21 新增:两张付费漏斗卡(by country / by version)的环节
  '装机':'装机 Install','开口':'开口 First Msg','点击角色卡':'点击角色卡 Card Tap',
  '撞墙':'撞墙 Quota Wall','点订阅':'点订阅 Subscribe Tap',
  '试用生效':'试用生效 Trial','真实付费':'真实付费 Paid',
  // 分组值(不是步骤):付费漏斗分国家的三组 / 分版本的长尾合计。
  //   check_cards.py 按 `数字_中文` 的格式识别,分组值与步骤同格式,所以一并登记;
  //   登记后图例也会显示英文,与其余卡一致。
  '英美加澳':'英美加澳 US/UK/CA/AU','南亚':'南亚 South Asia','其它':'其它 Other',
  'zz_其它版本合计':'其它版本合计 Other versions'};
function drawTable(el,card){
  el.innerHTML='';
  const cols=card.cols||[],all=card.rows||[];let expanded=false;
  const wrap=$('div','tblwrap'),t=document.createElement('table');t.className='tbl';
  wrap.appendChild(t);el.appendChild(wrap);
  const more=$('div','tblmore');el.appendChild(more);
  function paint(){
    const rows=expanded?all:all.slice(0,card.top||20);
    let h='<thead><tr>'+cols.map(c=>'<th class="'+(c.fmt&&c.fmt!=='text'?'num':'')+'">'+c.label+'</th>').join('')+'</tr></thead><tbody>';
    rows.forEach(r=>{h+='<tr>'+cols.map(c=>{
      const v=r[c.k],isNum=c.fmt&&c.fmt!=='text';
      const nv=isNum?toNum(v):null;
      const txt=isNum?fmtV(v,c.fmt):(v==null?'':String(v));
      const safe=String(txt).replace(/"/g,'&quot;');
      if(c.max){const w=(c.max>0&&isFinite(nv))?Math.max(0,Math.min(100,nv/c.max*100)):0;
        return '<td class="num bar" title="'+safe+'"><i style="width:'+w.toFixed(1)+'%"></i>'+txt+'</td>';}
      return '<td class="'+(isNum?'num':'')+'" title="'+safe+'">'+txt+'</td>';
    }).join('')+'</tr>';});
    t.innerHTML=h+'</tbody>';
    if(all.length>(card.top||20)){
      more.textContent=expanded?('收起 · 只看前 '+(card.top||20)+' 行'):('展开全部 '+all.length+' 行 ↓');
      more.style.display='block';
    } else more.style.display='none';
  }
  more.onclick=()=>{expanded=!expanded;paint();wrap.scrollTop=0;};
  paint();
}
function drawFunnel(el,card,wk){
  el.innerHTML='';const steps=card.steps||[],mx=card.matrix||{};
  const vals=steps.map(s=>+((mx[s]||{})[wk])||0);const top=vals[0]||1;
  steps.forEach((s,i)=>{
    if(i>0){const conv=vals[i-1]?vals[i]/vals[i-1]*100:0;   // 环比:写在两条之间的连接处,只写数字
      const c=$('div','fconn');c.innerHTML='<span>↓ '+conv.toFixed(0)+'%</span>';el.appendChild(c);}
    const v=vals[i],w=Math.max(2,v/top*100),tot=top?v/top*100:0;   // 整体:写右侧
    const raw=s.replace(/^[0-9]+_/,''),lab=STEPMAP[raw]||raw;
    const row=$('div','frow');
    row.innerHTML='<span class="flab">'+lab+'</span>'+
      '<div class="fbarwrap"><div class="fbar" style="width:'+w.toFixed(1)+'%">'+v.toLocaleString()+'</div></div>'+
      '<span class="fpc">'+tot.toFixed(0)+'%</span>';
    el.appendChild(row);});}
function latestOf(dd,fmt){const ds=allDates(dd);if(!ds.length)return'';const d=ds[ds.length-1];
  let v;if(dd['Overall']){const p=dd['Overall'].find(x=>x[0]===d);v=p?p[1]:0;}
  else{v=0;for(const k in dd){const p=dd[k].find(x=>x[0]===d);if(p)v+=p[1];}}
  return fmtV(v,fmt);}   // 右上角只显示最新值,不带日期
const modal=$('div','modal');
modal.innerHTML='<div class="modalbox"><button class="mclose">✕</button><div class="mtitle"></div><div class="mbody"></div></div>';
document.body.appendChild(modal);
modal.addEventListener('click',e=>{if(e.target===modal||e.target.className==='mclose'){
  modal.style.display='none';modal.querySelector('.modalbox').classList.remove('wide');}});
let modalChart=null;
function openLineDetail(card,data){modal.querySelector('.mtitle').textContent=card.title;
  const mb=modal.querySelector('.mbody');mb.style.height='64vh';mb.innerHTML='';
  const cv=document.createElement('canvas');mb.appendChild(cv);
  if(modalChart)modalChart.destroy();modalChart=new Chart(cv,lineCfg(data,card.fmt));modalChart.$fmt=card.fmt;
  modal.style.display='flex';}
function openFunnelDetail(card,wk){modal.querySelector('.mtitle').textContent=card.title+(wk?'  ·  '+wk:'');
  const mb=modal.querySelector('.mbody');mb.style.height='auto';mb.innerHTML='';
  const box=$('div');mb.appendChild(box);drawFunnel(box,card,wk);modal.style.display='flex';}
function openTableDetail(card){modal.querySelector('.mtitle').textContent=card.title;
  modal.querySelector('.modalbox').classList.add('wide');
  const mb=modal.querySelector('.mbody');mb.style.height='auto';mb.innerHTML='';
  const box=$('div','tbldetail');mb.appendChild(box);
  // 详情里默认铺开全部行:把 top 抬到行数,drawTable 的「展开全部」链接自然不出现
  drawTable(box,Object.assign({},card,{top:(card.rows||[]).length}));
  modal.style.display='flex';}
const valueLabels={id:'vlab',afterDatasetsDraw(chart){const ctx=chart.ctx,fmt=chart.$fmt||'int',bar=chart.config.type==='bar';
  const ic=ink();ctx.save();ctx.font='600 9px -apple-system,BlinkMacSystemFont,sans-serif';ctx.textAlign='center';
  chart.data.datasets.forEach((ds,di)=>{const m=chart.getDatasetMeta(di);if(m.hidden)return;
    m.data.forEach((pt,idx)=>{const v=ds.data[idx];if(v==null)return;
      ctx.fillStyle=bar?ic.ts:(ds.borderColor||ic.ts);ctx.fillText(fmtV(+v,fmt),pt.x,pt.y-5);});});
  ctx.restore();}};
function isDark(){const r=document.documentElement.getAttribute('data-theme');
  return r?r==='dark':matchMedia('(prefers-color-scheme:dark)').matches;}
function ink(){const s=getComputedStyle(document.documentElement);
  return {ts:s.getPropertyValue('--ts').trim(),mut:s.getPropertyValue('--mut').trim(),grid:s.getPropertyValue('--grid').trim()};}
const charts=[];
function allDates(data){const s=new Set();for(const k in data)data[k].forEach(p=>s.add(p[0]));return[...s].sort();}
function lineCfg(dimData,fmt){
  const labels=allDates(dimData);const names=Object.keys(dimData);const P=DATA.pal;
  const ds=names.map((nm,i)=>{const m=Object.fromEntries(dimData[nm]);
    return{label:nm,data:labels.map(d=>d in m?m[d]:null),borderColor:P[i%P.length],
      backgroundColor:P[i%P.length],borderWidth:2,tension:.3,cubicInterpolationMode:'monotone',
      pointRadius:0,pointHoverRadius:4,spanGaps:true};});
  const c=ink();
  return{type:'line',data:{labels,datasets:ds},plugins:[valueLabels],options:{responsive:true,maintainAspectRatio:false,
    layout:{padding:{top:16,right:52,left:4}},interaction:{mode:'index',intersect:false},
    plugins:{legend:{display:names.length>1,position:'top',align:'start',
      labels:{boxWidth:10,boxHeight:10,usePointStyle:true,pointStyle:'circle',color:c.ts,font:{size:11}}},
      tooltip:{callbacks:{label:x=>x.dataset.label+': '+fmtV(x.parsed.y,fmt)}}},
    scales:{x:{grid:{display:false},ticks:{color:c.mut,font:{size:9},maxRotation:55,autoSkip:true,autoSkipPadding:4,
        callback:function(v){return this.getLabelForValue(v).slice(5);}},border:{color:c.grid}},
      y:{beginAtZero:true,grid:{color:c.grid},border:{display:false},ticks:{color:c.mut,font:{size:10},
        callback:v=>fmtV(v,fmt)}}}}};
}
function funnelCfg(card){const c=ink();const W=DATA.wkpal;
  const ds=card.weeks.map((w,i)=>({label:w,data:card.steps.map(s=>card.matrix[s][w]||0),
    backgroundColor:W[i%W.length],borderRadius:4,borderSkipped:false}));
  return{type:'bar',data:{labels:card.steps.map(s=>s.replace(/^[0-9]+_/,'')),datasets:ds},plugins:[valueLabels],
    options:{responsive:true,maintainAspectRatio:false,layout:{padding:{top:14}},
      plugins:{legend:{position:'top',align:'start',labels:{boxWidth:10,boxHeight:10,usePointStyle:true,pointStyle:'rect',color:c.ts,font:{size:11}}}},
      scales:{x:{grid:{display:false},ticks:{color:c.mut,font:{size:10}},border:{color:c.grid}},
        y:{beginAtZero:true,grid:{color:c.grid},border:{display:false},ticks:{color:c.mut,font:{size:10},callback:v=>(+v).toLocaleString()}}}}};
}
function build(){
  charts.forEach(c=>c.destroy());charts.length=0;
  const root=document.getElementById('root');root.innerHTML='';
  const nav=$('div','nav');root.appendChild(nav);const navbtns=[],secEls=[];
  DATA.sections.forEach((sec,si)=>{
    const wrap=document.createElement('section');wrap.id='sec-'+si;
    wrap.appendChild($('h2',null,sec.title));
    const g=$('div','grid-cards');wrap.appendChild(g);root.appendChild(wrap);secEls.push(wrap);
    const nb=$('button','nb',sec.title.replace(/^[①-⑳\s]+/,''));
    nb.onclick=()=>wrap.scrollIntoView({behavior:'smooth',block:'start'});nav.appendChild(nb);navbtns.push(nb);
    sec.cards.forEach(card=>{
      const el=$('div','card');
      const hd=$('div','chead');hd.appendChild($('h3',null,card.title));
      const lv=$('span','latest');hd.appendChild(lv);el.appendChild(hd);
      // 这次没抓到 → 沿用旧值,标在卡片左下角(挂在 el 末尾,三种卡型都落在图下方)
      const staleFoot=card.stale
        ? $('div','stalefoot','沿用 '+card.stale.replace('T',' ').slice(0,16)+' 抓取的数据 ｜ Carried over from '+card.stale.replace('T',' ').slice(0,16))
        : null;
      const markStale=()=>{if(staleFoot)el.appendChild(staleFoot);};
      if(card.note)el.appendChild($('div','cnote',card.note));
      if(card.kind==='unavailable'){el.appendChild($('div','empty','暂无数据 ｜ No data yet'));g.appendChild(el);return;}
      if(card.error){el.appendChild($('div','empty','渲染失败: '+card.error));g.appendChild(el);return;}

      if(card.kind==='table'){
        const body=$('div');el.appendChild(body);g.appendChild(el);
        drawTable(body,card);lv.textContent=(card.rows||[]).length+' 行';
        // 卡片是半屏宽,列多的表在这里要横向滚;点这里用宽弹窗一屏读全
        const vd=$('div','vlink','View details ↗');vd.onclick=()=>openTableDetail(card);el.appendChild(vd);
        markStale();
        return;}
      if(card.kind==='funnel'){
        const wks=card.weeks||[];const defi=(card.defwk==='first')?0:wks.length-1;let curw=wks.length?wks[defi]:null;
        const tb=$('div','toolbar');const body=$('div');
        wks.forEach((w,i)=>{const b=$('button','tbtn'+(i===defi?' on':''),w);
          b.onclick=()=>{curw=w;drawFunnel(body,card,w);lv.textContent='最新 '+w;tb.querySelectorAll('.tbtn').forEach(x=>x.classList.remove('on'));b.classList.add('on');};
          tb.appendChild(b);});
        if(wks.length>1)el.appendChild(tb);el.appendChild(body);
        const vd=$('div','vlink','View details ↗');vd.onclick=()=>openFunnelDetail(card,curw);el.appendChild(vd);
        g.appendChild(el);
        if(curw){drawFunnel(body,card,curw);lv.textContent='最新 '+curw;}
        markStale();
        return;}
      const dims=card.dims||[];let cur=0,vis=new Set();
      const cw=$('div','cw');const cv=document.createElement('canvas');cw.appendChild(cv);
      const chipbar=$('div','chips');
      if(dims.length>1){const tb=$('div','toolbar');
        dims.forEach((dm,i)=>{const b=$('button','tbtn'+(i===0?' on':''),dm.label);
          b.onclick=()=>{tb.querySelectorAll('.tbtn').forEach(x=>x.classList.remove('on'));b.classList.add('on');applyDim(i);};
          tb.appendChild(b);});el.appendChild(tb);}
      el.appendChild(chipbar);el.appendChild(cw);
      const vd=$('div','vlink','View details ↗');vd.onclick=()=>openLineDetail(card,curData());el.appendChild(vd);
      g.appendChild(el);
      const ch=new Chart(cv,lineCfg({},card.fmt));ch.$fmt=card.fmt;cw._chart=ch;charts.push(ch);
      function curData(){const dd=(dims[cur]||{data:{}}).data,o={};for(const k in dd)if(vis.has(k))o[k]=dd[k];return o;}
      function redraw(){const fd=curData(),cfg=lineCfg(fd,card.fmt),c2=cw._chart;c2.data=cfg.data;c2.options=cfg.options;c2.update();lv.textContent=latestOf(fd,card.fmt);}
      function chips(){chipbar.innerHTML='';const names=Object.keys((dims[cur]||{data:{}}).data);
        if(names.length<=1){chipbar.style.display='none';return;}chipbar.style.display='flex';
        const all=$('button','chip'+(vis.size===names.length?' on':''),'All');
        all.onclick=()=>{vis=new Set(names);chips();redraw();};chipbar.appendChild(all);
        names.forEach(n=>{const b=$('button','chip'+(vis.has(n)?' on':''),n);
          b.onclick=()=>{if(vis.size===names.length){vis=new Set([n]);}      // 全开时点一个=只看它(单选)
            else if(vis.has(n)){vis.delete(n);if(!vis.size)vis=new Set(names);}// 关到空则复位
            else{vis.add(n);}                                                 // 否则加选(多选)
            chips();redraw();};chipbar.appendChild(b);});}
      function applyDim(i){cur=i;vis=new Set(Object.keys((dims[i]||{data:{}}).data));chips();redraw();}
      applyDim(0);
      markStale();
    });
  });
  nav.appendChild($('div','sp'));
  const tg=$('button','nb','◐ 主题 Theme');tg.onclick=()=>{document.documentElement.setAttribute('data-theme',isDark()?'light':'dark');build();};
  nav.appendChild(tg);
  if(window.__io)window.__io.disconnect();
  window.__io=new IntersectionObserver(es=>{es.forEach(e=>{if(e.isIntersecting){
    const i=secEls.indexOf(e.target);navbtns.forEach((b,j)=>b.classList.toggle('on',j===i));}});},
    {rootMargin:'-45% 0px -50% 0px'});
  secEls.forEach(s=>window.__io.observe(s));
  if(navbtns[0])navbtns[0].classList.add('on');
}
build();
"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=str(HERE / "raw_metrics.json"))
    ap.add_argument("--out", default=str(HERE / "soulmap-online.html"))
    ap.add_argument("--history", action="store_true",
                    help="把今天上榜的卡记进 anomaly_history.json(连续上榜的压制规则靠它)。"
                         "只有每天那一轮正式渲染才加,本地试渲染不要加。")
    ap.add_argument("--page", default=None,
                    help="渲染专题页而不是主看板。可选:" + ", ".join(EXTRA_PAGES))
    ap.add_argument("--prev", default=None,
                    help="沿用旧值的来源 HTML。专题页首次渲染要指向主看板 site/index.html。")
    a = ap.parse_args()
    render(Path(a.raw), Path(a.out), write_history=a.history,
           page=a.page, prev_path=Path(a.prev) if a.prev else None)

if __name__ == "__main__":
    main()
