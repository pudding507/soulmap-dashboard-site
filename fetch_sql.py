#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直连 MySQL 跑看板卡的 SQL,绕过 Metabase。产出并进 raw_metrics.json,渲染层不用改。

为什么要绕过(2026-12-01):
  ① Metabase 前面的 nginx 有 60 秒硬超时,5 张卡常年 504,靠 _carry 显示几天前的旧值。
     实测数据库本身**没有**语句超时(max_execution_time=0,一条全表扫 5 分钟不被杀)
     ⇒ 这 5 张卡不改一个字就能跑完。
  ② 直连才谈得上增量:只算最近几天、旧的从缓存取。走 Metabase 时拿不到这个口子。
  增量的做法照搬 invader-dashboard/fetch_db.py(那套已经跑了一个月),含重叠一天校验。

🛑 凭据只从 ~/.soulmap_env 读(定时脚本会先 source),不写进任何会提交的文件。
🛑 卡名 → metric key 的映射在 cards_map.json,由 tools/refresh_cards_map.py 从 Metabase 生成。
   卡名改了、加了新卡,要重新生成这个文件。

SQL 从哪来(2026-12-02 定):**默认从 Metabase 读卡片原文**(--sql-from metabase)。
  为什么不是本地 .sql 文件:那些文件在 soulmap_dashboard 库里,**只在本机、没有远程**,
  刷新主机上根本没有这个目录 ⇒ 12-02 10:34 主机第一次跑直连,84 张卡全报
  「No such file or directory」,0.2 秒整轮失败。
  绕开 Metabase 的理由自始至终只是它前面 nginx 那道 60 秒超时,跟「能不能读一段 SQL 文本」
  无关 —— 读卡是 /api/card/<id> 的小请求,几秒钟就回来,**查询仍然直连数据库跑**。
  这样本机和主机跑的是同一份 SQL,不会分叉。
  🛑 所以在本地改了 .sql 之后,必须 push_card.py --push 推回 Metabase,否则管线跑的还是旧的。
  读回来的原文顺手存一份到 data/sql_cache/,Metabase 挂了就用缓存并大声警告。
  --sql-from local 可以改回读本地文件(只在本机、调试时用)。
"""
from __future__ import annotations
import argparse, json, os, socket, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
SQL_DIR = Path.home() / "DataGripProjects/soulmap_dashboard/Metabase"
CACHE_DIR = HERE / "data" / "cache"
SQL_CACHE_DIR = HERE / "data" / "sql_cache"   # 从 Metabase 读回的卡 SQL,断网时的兜底
MAP_FILE = HERE / "cards_map.json"

# ── 每日一次的卡 ──────────────────────────────────────────────────────────
# 🔴 2026-12-14 新增。这些卡只在 05 点那一轮抓,其余轮次用 --skip-slow 跳过。
#   【为什么】12-10 起每轮只抓到 50~61 张、经常整轮不到发布门槛。实测 12-10 起 48 轮:
#   最慢的 16 张占掉 71% 的总时长,其余 66 张加起来只占 29%(串行 81 分钟,6 并发约 14 分钟)。
#   把这几张挪走,主轮次 40 分钟的预算就从紧巴巴变成绰绰有余。
#   【入选条件】两个都要满足,少一个都不能加:
#     ① 近期中位耗时 ≥ 400 秒(拿 logs/runs.jsonl 的 timings 算,别凭印象)
#     ② **指标本身是按天或更长周期的** —— 留存、按装机日的漏斗、14 天累计排行榜这种。
#        每两小时刷一次本来就读不出新东西。按小时会变的卡再慢也不能放进来,
#        宁可去优化它的 SQL。
#   🛑 放进来的代价:非 05 点轮次里,这些卡显示的是当天 05 点的数据。页面上的
#      「最后更新」仍是整轮时间,不会单独标注 —— 要标得改 render_dashboard.py。
SLOW_CARDS = {
    "角色表现榜",                  # 1215s · 14 天累计排行榜
    "渠道启动成功率",              # 1048s · 按装机日
    "角色覆盖",                    #  916s · 按天
    "每日角色 CTR",                #  863s · 按天
    "回忆页使用情况",              #  737s · 按天
    "A 类角色首字延迟与对话深度",  #  632s · 按天
    "护栏漏斗分版本",              #  580s · 按版本
    "点击位次分布",                #  562s · 按天
    "装机日素材漏斗",              #  518s · 按装机日
    "素材汇总漏斗",                #  510s · 按素材
    "留存 D7",                     #  407s · 按天,还要等 7 天成熟
    "有效留存 D1(账号)",           #  403s · 按天
}

# ── 增量配置 ──────────────────────────────────────────────────────────────
# window   卡 SQL 里自己的窗口天数(必须和 SQL 里的 `INTERVAL <window> DAY` 逐字对上)
# date_col 结果里的日期列
# measure  校验用的数值列(重叠那天两边的合计要对得上)
# 没列在这里的卡一律完整重跑。
INC_RECENT_DAYS = 4        # 平时只重抓最近几天(覆盖晚到的记录和未成熟的窗口)
INC_MAX_DAYS    = 10       # 缓存截至日超过这么多天就完整重抓
# 🔴 2026-12-10:名单由 2 张扩到 13 张。入选的四个条件,少一个都不能加 ——
#   ① 有 `date` 列(按天,老日期的值不随时间变:留存 / 回访 / QCD / 7 天内付费一律不收)
#   ② 卡自己那个窗口的 `INTERVAL N DAY` 在 SQL 里**只出现一次**(inc_sql 会 assert,
#      多一次就整轮挂掉。`A 类角色首字延迟`30 出现 5 次、`装机日素材漏斗`14 出现 3 次,都因此没收)
#   ③ `measure` 必须是**可相加的计数量**(对账靠它两边求和比)。不要用序号、比率或单价:
#      `每天续费` 用 renewals 不用 pay_seq、`分市场实收价` 用 purchases 不用 price_local
#   ④ window 要大于 INC_RECENT_DAYS(4),否则省不下什么。`免费额度线`window=3,因此没收
INC_CARDS = {
    "日活跃用户数":        {"window": 30, "date_col": "date", "measure": "value",       "cache": "dau.json"},
    "每日角色 CTR":        {"window": 14, "date_col": "date", "measure": "denominator", "cache": "host_ctr.json"},
    "点击位次分布":        {"window": 30, "date_col": "date", "measure": "numerator",   "cache": "click_position.json"},
    "角色覆盖":            {"window": 14, "date_col": "date", "measure": "characters",  "cache": "host_coverage.json"},
    "版本覆盖率":          {"window": 30, "date_col": "date", "measure": "devices",     "cache": "version_adoption.json"},
    # 🛑 window 是 21 不是 30:这张卡有两个时间条件,`add_on >= 30 天`只圈启动表,
    #    真正决定输出天数的是 `u.create_time >= CURRENT_DATE - INTERVAL 21 DAY`。
    #    12-10 配成 30 时实测:recent 返回了全部 21 天,和缓存里的旧行重复叠加,78 行变 127 行。
    "广告用户落地角色":    {"window": 21, "date_col": "date", "measure": "ad_users",    "cache": "ad_landing.json"},
}
# ── 2026-12-10 实测:哪些卡不该配增量 ─────────────────────────────────────
# 🛑 **加卡前必须单独跑两轮实测,不能凭耗时猜,更不能在并发里测。**
#    同一张日活卡:6 张并发时测出 24.7s → 109.9s(像是慢了 3 倍),单独跑是 57.2s → 19.1s(省 67%)。
#    并发时各卡抢库,耗时互相干扰,结论会完全反过来。
# 🛑 **判据是「瓶颈在不在窗口」,不是耗时的绝对值。** 2026-12-10 单独实测(全量 → 增量):
#      日活跃用户数 57.2s → 19.1s 省 67% ✅ 查 4 天比查 30 天少扫 7.5 倍的行
#      当天人均消息数 34.8s → 33.5s 省 3.7% ❌ 只查 4 天还是 33 秒,瓶颈在 JOIN/聚合不在窗口
#      语音与文字使用占比 25.8s → 24.8s 省 3.9% ❌ 同上
#      每天续费 2.7s · 每天新首付 3.0s ❌ 全量就两三秒,省不出东西
#    ⇒ 经验线:**单独测下来省不到 30% 就别配** —— 配了也只是多一层出错的地方。
# 🛑 **数据稀疏的卡,曾经配了也会每轮退回完整。** inc_merge 原本固定取 day0 做重叠日对账,
#    那天两边都是 0 行就判不出来,只能退回。12-10 实测退回的三张:
#      四种模式入口三层(55 行/28 天,已于 12-11 下线) · 回忆页使用情况(28 行/29 天) · 分市场实收价(24 行/21 天)
#    🔴 2026-12-11:inc_merge 已改成挑「第一个缓存侧有行的重叠日」,**这条限制解除**。
#       改动对每天都有数据的卡行为不变(cand[0] 就是 day0),6 张在用的卡回归过,逐行一致。
#       🛑 限制解除不等于可以直接配 —— 仍须按上面的规矩单独实测两轮,省不到 30% 就别配。
# 🛑 **卡里有多个时间条件时,window 要填决定输出天数的那个。** 填错不报错,
#    会让缓存旧行和新抓的行重复叠加(广告用户落地角色填 30 时 78 行变 127 行)。

def _log(m): print(m, flush=True)


def write_json_atomic(path, data):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)

# ── 连接 ──────────────────────────────────────────────────────────────────
def creds():
    need = ("SOULMAP_DB_HOST", "SOULMAP_DB_USER", "SOULMAP_DB_PASS")
    v = {k: os.environ.get(k) for k in need}
    missing = [k for k, x in v.items() if not x]
    if missing:
        raise SystemExit("缺少数据库凭据(%s):先 source ~/.soulmap_env" % ",".join(missing))
    return v

# 🛑 本轮开出去的服务端连接 id 登记在这里。客户端被 alarm 杀掉时 Python 来不及做任何清理,
#    所以善后交给 scheduled_refresh.sh 的 trap(调 kill_stale_conns.py)。正常跑完会自己删掉,
#    文件还在就说明这一轮是被打断的。
CONN_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", ".dbconn")

def _conn_log_reset():
    try:
        os.makedirs(os.path.dirname(CONN_LOG), exist_ok=True)
        open(CONN_LOG, "w").close()
    except Exception:
        pass

def _conn_log_clear():
    try:
        os.unlink(CONN_LOG)
    except Exception:
        pass

def _conn_log_add(cn):
    """记下这条连接在服务端的 id。失败不影响抓数。"""
    try:
        with cn.cursor() as c:
            c.execute("SELECT CONNECTION_ID() AS id")
            cid = c.fetchone()["id"]
        with open(CONN_LOG, "a") as f:
            f.write("%d\n" % cid)
    except Exception:
        pass

def connect():
    import pymysql
    c = creds()
    cn = pymysql.connect(host=c["SOULMAP_DB_HOST"], port=int(os.environ.get("SOULMAP_DB_PORT", 3306)),
                         user=c["SOULMAP_DB_USER"], password=c["SOULMAP_DB_PASS"],
                         database="soul_map", charset="utf8mb4",
                         # 🔴 必须和 Metabase 的连接排序规则一致(实测它是 utf8mb4_unicode_ci,
                         #    本机默认是 utf8mb4_0900_ai_ci)。不对齐的话,任何隐式字符串比较
                         #    都可能和现在页面上的数不一样 —— 而且不报错,只是数字悄悄变了。
                         #    见 DASHBOARD_RULES 9.2。
                         collation="utf8mb4_unicode_ci",
                         cursorclass=__import__("pymysql").cursors.DictCursor,
                         connect_timeout=20, write_timeout=60,
                         # 🔴 2026-12-14:单卡读超时改成可配。主轮次设 600,
                         #   撞墙的卡 10 分钟就放弃、把线程还回去;05 点全量轮不设,
                         #   沿用 1800 让慢卡有机会跑完。整轮 alarm 才 2400 秒,
                         #   一张卡吃掉 1800 等于吃掉整轮四分之三的预算。
                         read_timeout=int(os.environ.get("SOULMAP_READ_TIMEOUT", 1800)))
    # 🔴 大查询在库里算的那几分钟连接上没有数据往来,会被网络当成空闲连接切断。
    #    invader 那边 2026-11-11 踩过(Connection reset by peer),这里照抄它的保活设置。
    try:
        s = cn._sock
        s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        idle = getattr(socket, "TCP_KEEPIDLE", None) or getattr(socket, "TCP_KEEPALIVE", None) \
               or (0x10 if sys.platform == "darwin" else None)
        for opt, val in ((idle, 30), (getattr(socket, "TCP_KEEPINTVL", None), 15),
                         (getattr(socket, "TCP_KEEPCNT", None), 6)):
            if opt is not None:
                s.setsockopt(socket.IPPROTO_TCP, opt, val)
    except Exception as e:
        _log("⚠️ 设 TCP 保活失败,继续(长查询可能被掐断):%s" % e)
    _conn_log_add(cn)
    return cn

def jsonable(v):
    if isinstance(v, Decimal):  return float(v)
    if isinstance(v, datetime): return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):     return v.isoformat()
    if isinstance(v, (bytes, bytearray)): return v.decode("utf-8", "replace")
    return v

def run_sql(cn, sql):
    with cn.cursor() as cur:
        cur.execute(sql)
        return [{k: jsonable(v) for k, v in r.items()} for r in (cur.fetchall() or [])]

# ── 增量 ──────────────────────────────────────────────────────────────────
def cache_path(card): return CACHE_DIR / INC_CARDS[card]["cache"]

def inc_ok(card):
    """能不能走增量。返回 (可以, 缓存, 原因)。"""
    if card not in INC_CARDS:                   return False, None, "没配增量"
    if os.environ.get("SOULMAP_FULL_INC") == "1": return False, None, "要求完整重抓"
    if date.today().weekday() == 0:             return False, None, "周一完整重抓"
    f = cache_path(card)
    if not f.exists():                          return False, None, "没有缓存"
    c = json.loads(f.read_text(encoding="utf-8"))
    if not c.get("through") or c["through"] < (date.today() - timedelta(days=INC_MAX_DAYS)).isoformat():
        return False, None, "缓存截至 %s,太旧" % c.get("through")
    return True, c, ""

def inc_days(cache):
    """重抓几天:近 INC_RECENT_DAYS 天,和「缓存截至日」里更早的那个,保证和缓存重叠一天能校验。"""
    return max(INC_RECENT_DAYS, (date.today() - date.fromisoformat(cache["through"])).days)

def inc_sql(card, sql, days):
    """只把卡自己那个窗口换小。🛑 精确匹配 + assert —— 有的卡里有好几个 INTERVAL N DAY,
    正则乱替会把别的逻辑(比如留存的 7 天)一起改掉。"""
    old = "INTERVAL %d DAY" % INC_CARDS[card]["window"]
    n = sql.count(old)
    assert n == 1, "%s 的 SQL 里 %r 出现 %d 次,不能安全替换" % (card, old, n)
    return sql.replace(old, "INTERVAL %d DAY" % days)

def inc_merge(card, cache, recent, days):
    """缓存里重抓窗口之前的行 + 重抓的行。先校验重叠那天两边对得上。返回 (合并行, 问题)。"""
    cfg = INC_CARDS[card]; dc, ms = cfg["date_col"], cfg["measure"]
    day0 = (date.today() - timedelta(days=days)).isoformat()
    lo   = (date.today() - timedelta(days=cfg["window"])).isoformat()
    g = lambda rows, d: [r for r in rows if str(r[dc])[:10] == d]
    # 🛑 2026-12-11:对账日不再固定取 day0。数据稀疏的卡 day0 那天常常两边都是 0 行,
    #    `not a[0]` 会把它们判成「对不上」而每轮退回完整(12-10 实测三张:四种模式入口三层、
    #    回忆页使用情况、分市场实收价)。⇒ 在重叠区里挑第一个「缓存侧有行」的日子对账。
    #    🛑 挑的只是**对账日**;合并的切分点仍然是 day0,动了会漏行或重复。
    #    对每天都有数据的卡,cand[0] 就是 day0,行为和改之前逐行一致。
    cand = sorted({str(r[dc])[:10] for r in cache["rows"] if str(r[dc])[:10] >= day0})
    if not cand:
        return None, "重叠区 %s 起缓存里一行都没有,无法对账" % day0
    probe = cand[0]
    o, n = g(cache["rows"], probe), g(recent, probe)
    a = (len(o), sum(float(r[ms] or 0) for r in o))
    b = (len(n), sum(float(r[ms] or 0) for r in n))
    if abs(a[0]-b[0]) > 0.005*a[0] or abs(a[1]-b[1]) > 0.005*max(abs(a[1]), 1):
        return None, "%s 缓存 %d 行/合计 %.0f,重抓 %d 行/合计 %.0f,对不上" % (probe, a[0], a[1], b[0], b[1])
    keep = [r for r in cache["rows"] if lo <= str(r[dc])[:10] < day0]
    # 🔴 2026-12-16:合并后按日期倒序重排。原来是 `keep + recent`(旧行在前、新行在后),
    #   和 SQL 的 `ORDER BY date DESC` 反了。渲染层按 top=N 截前几行,截到的全是旧数据——
    #   「广告用户落地角色」(top=60)从 12-11 配增量那天起就冻在 12-11,每天照抓照存、
    #   日志显示成功,页面就是不动,不报错也不缺行。「版本覆盖率」(top=40)同理。
    #   sorted 是稳定排序,同一天内的次序(如 ad_users DESC)原样保留。
    return sorted(keep + recent, key=lambda r: str(r[dc])[:10], reverse=True), ""

def save_cache(card, rows, mode):
    cfg = INC_CARDS[card]; f = cache_path(card); f.parent.mkdir(parents=True, exist_ok=True)
    through = max((str(r[cfg["date_col"]])[:10] for r in rows), default=date.today().isoformat())
    write_json_atomic(f, {"through": through, "mode": mode,
                          "saved_at": datetime.now().isoformat(timespec="seconds"),
                          "rows": rows})

# ── SQL 从哪来 ────────────────────────────────────────────────────────────
def _sql_cache_path(card_id):
    return SQL_CACHE_DIR / ("%s.sql" % card_id)

def load_sql_local(want, mp):
    """读本地 soulmap_dashboard/Metabase/*.sql。只在本机调试用。"""
    if not SQL_DIR.is_dir():
        raise SystemExit("SQL 目录不存在:%s\n"
                         "   这个目录只在本机有(soulmap_dashboard 库没有远程)。\n"
                         "   主机上请用默认的 --sql-from metabase。" % SQL_DIR)
    out = {}
    for c in want:
        f = SQL_DIR / mp[c]["sql"]
        if f.is_file():
            out[c] = f.read_text(encoding="utf-8")
        else:
            _log("   ❌ %s 没有本地 SQL 文件:%s" % (c, f))
    return out

def load_sql_metabase(want, mp, workers=6):
    """从 Metabase 读卡片原文。单张读失败就退回 data/sql_cache/ 里的上一份。"""
    sys.path.insert(0, str(HERE))
    import fetch_metabase as fm
    SQL_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def from_cache(card, why):
        f = _sql_cache_path(mp[card]["card_id"])
        if f.is_file():
            _log("   ⚠️ %s 从 Metabase 读不到(%s),用缓存那份(存于 %s)"
                 % (card, why, datetime.fromtimestamp(f.stat().st_mtime)
                    .isoformat(timespec="minutes")))
            return f.read_text(encoding="utf-8")
        _log("   ❌ %s 从 Metabase 读不到(%s),本地也没有缓存" % (card, why))
        return None

    try:
        tok = fm.login()
    except Exception as e:
        # 🛑 Metabase 整个连不上:全部退回缓存。一张都没有就让整轮当场失败,
        #    不要抓一半发布出去 —— 页面会静默显示大片旧值。
        _log("⚠️ Metabase 登录失败(%s),整批改用 data/sql_cache/ 里的缓存" % e)
        out = {c: v for c in want if (v := from_cache(c, "登录失败")) is not None}
        return out

    out, lock = {}, threading.Lock()
    def one(card):
        cid = mp[card]["card_id"]
        try:
            card_json = fm._req_retry("/api/card/%s" % cid, tok=tok, label="get card")
            q = (card_json.get("dataset_query") or {}).get("native") or {}
            if "query" not in q:
                return card, from_cache(card, "不是原生 SQL 卡")
            sql = q["query"]
            _sql_cache_path(cid).write_text(sql, encoding="utf-8")
            return card, sql
        except Exception as e:
            return card, from_cache(card, "%s: %s" % (type(e).__name__, str(e)[:80]))

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(want)))) as pool:
        for f in as_completed([pool.submit(one, c) for c in want]):
            card, sql = f.result()
            if sql is not None:
                with lock:
                    out[card] = sql
    return out

def load_sql(source, want, mp):
    t = time.time()
    sql = load_sql_local(want, mp) if source == "local" else load_sql_metabase(want, mp)
    missing = [c for c in want if c not in sql]
    if not sql:
        raise SystemExit("一张卡的 SQL 都没拿到(来源:%s)。这一轮不往下跑。" % source)
    _log("✅ SQL 来源:%s —— 拿到 %d/%d 张 %.1fs%s"
         % (source, len(sql), len(want), time.time() - t,
            ";缺 %s" % missing if missing else ""))
    return sql

# ── 主流程 ────────────────────────────────────────────────────────────────
def fetch_card(cn, card, info, sql):
    ok, cache, why = inc_ok(card)
    t = time.time()
    if ok:
        days = inc_days(cache)
        try:
            rows = run_sql(cn, inc_sql(card, sql, days))
            merged, problem = inc_merge(card, cache, rows, days)
        except Exception as e:
            # 🛑 增量出任何岔子(窗口替换对不上、校验列名写错、缓存坏了)都只能退回完整重抓,
            #    绝不能让一张卡整个失败 —— 2026-12-01 踩过:INC_CARDS 里 measure 列名写错,
            #    inc_merge 抛 KeyError,整张卡没抓到。
            merged, problem = None, "%s: %s" % (type(e).__name__, e)
        if merged is not None:
            save_cache(card, merged, "增量")
            return merged, "增量(近 %d 天,%d 行) %.1fs" % (days, len(rows), time.time()-t)
        _log("   ⚠️ %s 增量作废(%s),改完整重抓" % (card, problem))
    rows = run_sql(cn, sql)
    if card in INC_CARDS:
        save_cache(card, rows, "完整")
    return rows, "完整(%d 行) %.1fs%s" % (len(rows), time.time()-t, "" if ok else " [%s]" % why)

_local = threading.local()

def thread_conn():
    """每个线程一条自己的连接 —— pymysql 的连接不是线程安全的。

    🔴 2026-12-14:连接坏了要重建。此前建好就一直用,一张卡超时把连接打坏后,
       同一线程后面排队的卡全拿这条死连接,瞬间报 (0, '')。日志实测:
       23 个真故障(读超时 14 · 表定义变更 8 · Errno 60 一次)连带 324 张卡失败,
       一个真故障平均拖垮 14 张。ping 过不去就关掉重建,真超时的那张仍会失败,
       但不再牵连后面的。
    """
    cn = getattr(_local, "cn", None)
    if cn is not None:
        try:
            cn.ping(reconnect=True)
            return cn
        except Exception:
            try:
                cn.close()
            except Exception:
                pass
            _local.cn = None
    _local.cn = connect()
    return _local.cn

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", help="逗号分隔的卡名;不给就跑 cards_map.json 里全部")
    ap.add_argument("--raw", default="raw_metrics.json", help="并进这个文件(不存在就新建)")
    ap.add_argument("--out", help="写到哪;默认原地改 --raw")
    ap.add_argument("--dry-run", action="store_true", help="只跑不写")
    ap.add_argument("--checkpoint", action="store_true",
                    help="每张卡完成后保存到本轮 --out，由调用方决定是否发布")
    ap.add_argument("--workers", type=int, default=4,
                    help="并发条数。直连没有 60 秒超时,并发只会让每张慢一点,不会让它失败")
    ap.add_argument("--skip-slow", action="store_true",
                    help="跳过 SLOW_CARDS 里的卡(它们只在 05 点那轮抓)")
    ap.add_argument("--sql-from", choices=("metabase", "local"), default="metabase",
                    help="卡的 SQL 从哪读。默认 metabase(主机上只有这条路走得通);"
                         "local 读 soulmap_dashboard/Metabase/*.sql,只在本机调试用")
    a = ap.parse_args()
    if a.checkpoint and (a.dry_run or not a.out or Path(a.out).resolve() == Path(a.raw).resolve()):
        ap.error("--checkpoint 需要独立的 --out，并且不能与 --dry-run 一起用")

    mp = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    want = [c.strip() for c in a.cards.split(",")] if a.cards else list(mp)
    unknown = [c for c in want if c not in mp]
    if unknown:
        raise SystemExit("cards_map.json 里没有这些卡:%s" % unknown)

    # 🔴 2026-12-14:SLOW_CARDS 靠卡名精确匹配。卡一改名就会静默失效(名字对不上,
    #   跳过不生效,主轮次又被它拖垮,而且不报错)。所以每轮都核一次,对不上就写进日志。
    stale_slow = sorted(SLOW_CARDS - set(mp))
    if stale_slow:
        _log("⚠️ SLOW_CARDS 里这些卡名在 cards_map.json 里找不到,跳过不会生效:%s" % stale_slow)
    if a.skip_slow:
        skipped = [c for c in want if c in SLOW_CARDS]
        want = [c for c in want if c not in SLOW_CARDS]
        _log("跳过 %d 张每日一次的卡(它们在 05 点那轮抓),本轮跑 %d 张" % (len(skipped), len(want)))

    connect().close()          # 先探一次,连不上就当场退出,不要开一堆线程再报错
    # 🛑 SQL 先一次性备齐再开跑。12-02 踩过:SQL 在循环里才读,主机上没有那个目录,
    #    84 张卡各失败一次、整轮白跑,而且告警写的是「出错或超过 40 分钟」,看着像超时。
    sqls = load_sql(a.sql_from, want, mp)
    runnable = [card for card in want if card in sqls]
    workers = max(1, min(a.workers, len(runnable)))
    _log("✅ 直连 OK,要跑 %d 张卡,并发 %d" % (len(runnable), workers))
    started = time.monotonic()
    timings = {}
    completed_at = {}
    raw_path = Path(a.raw)
    if not a.dry_run and raw_path.exists():
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
    else:
        raw = {"_meta": {}, "metrics": {}}
    metrics = raw.setdefault("metrics", {})
    meta = raw.setdefault("_meta", {})
    previous = meta.get("sql_direct") or {}
    last_success = dict(previous.get("last_success") or {})
    for key in previous.get("cards") or []:
        if previous.get("run_at"):
            last_success.setdefault(key, previous["run_at"])
    if not a.cards:
        known = {info["key"] for info in mp.values()}
        for key in metrics.keys() - known:
            del metrics[key]
        last_success = {key: stamp for key, stamp in last_success.items() if key in known}

    def save_result():
        wall = round(time.monotonic() - started, 1)
        meta.update({
            "run_date": date.today().isoformat(),
            "source": "直连 MySQL(fetch_sql.py,SQL 来自 %s)" % a.sql_from,
            "n_asked": len(want), "n_cards": len(timings),
            "seconds": wall, "round_seconds": [wall],
            "failed": [card for card in want if card not in timings],
            "timings": timings, "rounds_taken": {card: 1 for card in timings},
        })
        meta["sql_direct"] = {
            "run_at": datetime.now().isoformat(timespec="seconds"),
            "workers": workers, "cards": sorted(completed_at),
            "last_success": last_success,
            "requested_keys": [mp[card]["key"] for card in want],
        }
        write_json_atomic(Path(a.out or a.raw), raw)

    def one(card):
        start = time.monotonic()
        rows, how = fetch_card(thread_conn(), card, mp[card], sqls[card])
        return rows, how, time.monotonic() - start

    # 外层 40 分钟硬限制可能突然结束进程。只在独立暂存文件原子写入，
    # 每次快照都把尚未成功的卡标记在 failed；主机读取时不依赖进程收尾。
    if a.checkpoint:
        save_result()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, card): card for card in runnable}
        for index, future in enumerate(as_completed(futures), 1):
            card = futures[future]
            try:
                rows, how, seconds = future.result()
            except Exception as error:
                _log("  [%d/%d] %-24s ❌ %s" % (index, len(runnable), card, str(error)[:160]))
                continue
            key = mp[card]["key"]
            stamp = datetime.now().isoformat(timespec="seconds")
            completed_at[key] = stamp
            last_success[key] = stamp
            metrics[key] = rows
            timings[card] = round(seconds, 1)
            if a.checkpoint:
                save_result()
            _log("  [%d/%d] %-24s %s" % (index, len(runnable), card, how))

    failed = [card for card in want if card not in timings]
    _log("\n共 %.1f 分钟,成功 %d 张,失败 %d 张 %s"
         % ((time.monotonic() - started) / 60, len(timings), len(failed), failed or ""))
    if a.dry_run:
        return 0
    save_result()
    _log("已并进 %s" % (a.out or a.raw))
    # 暂存模式的成功仅表示快照可用，实际发布门槛由主机判断。
    return 1 if failed and not a.checkpoint else 0


if __name__ == "__main__":
    _conn_log_reset()
    rc = main()
    _conn_log_clear()   # 🛑 只有正常跑完才会执行到;被 SIGALRM 打断时文件留着,交给 trap 清理
    sys.exit(rc)
