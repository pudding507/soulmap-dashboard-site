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
   运行时不碰 Metabase。卡名改了、加了新卡,要重新生成这个文件。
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
MAP_FILE = HERE / "cards_map.json"

# ── 增量配置 ──────────────────────────────────────────────────────────────
# window   卡 SQL 里自己的窗口天数(必须和 SQL 里的 `INTERVAL <window> DAY` 逐字对上)
# date_col 结果里的日期列
# measure  校验用的数值列(重叠那天两边的合计要对得上)
# 没列在这里的卡一律完整重跑。
INC_RECENT_DAYS = 4        # 平时只重抓最近几天(覆盖晚到的记录和未成熟的窗口)
INC_MAX_DAYS    = 10       # 缓存截至日超过这么多天就完整重抓
INC_CARDS = {
    "日活跃用户数":        {"window": 30, "date_col": "date", "measure": "value",      "cache": "dau.json"},
    "每日角色 CTR":        {"window": 14, "date_col": "date", "measure": "denominator", "cache": "host_ctr.json"},
}

def _log(m): print(m, flush=True)

# ── 连接 ──────────────────────────────────────────────────────────────────
def creds():
    need = ("SOULMAP_DB_HOST", "SOULMAP_DB_USER", "SOULMAP_DB_PASS")
    v = {k: os.environ.get(k) for k in need}
    missing = [k for k, x in v.items() if not x]
    if missing:
        raise SystemExit("缺少数据库凭据(%s):先 source ~/.soulmap_env" % ",".join(missing))
    return v

def connect():
    import pymysql
    c = creds()
    cn = pymysql.connect(host=c["SOULMAP_DB_HOST"], port=int(os.environ.get("SOULMAP_DB_PORT", 3306)),
                         user=c["SOULMAP_DB_USER"], password=c["SOULMAP_DB_PASS"],
                         database="soul_map", charset="utf8mb4",
                         # 🔴 必须和 Metabase 的连接排序规则一致(实测它是 utf8mb4_unicode_ci,
                         #    本机默认是 utf8mb4_0900_ai_ci)。不对齐的话,任何隐式字符串比较
                         #    都可能和现在页面上的数不一样 —— 而且不报错,只是数字悄悄变了。
                         #    见 DASHBOARD_RULES 7.2。
                         collation="utf8mb4_unicode_ci",
                         cursorclass=__import__("pymysql").cursors.DictCursor,
                         connect_timeout=20, read_timeout=1800, write_timeout=60)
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
    g = lambda rows: [r for r in rows if str(r[dc])[:10] == day0]
    o, n = g(cache["rows"]), g(recent)
    a = (len(o), sum(float(r[ms] or 0) for r in o))
    b = (len(n), sum(float(r[ms] or 0) for r in n))
    if not a[0] or abs(a[0]-b[0]) > 0.005*a[0] or abs(a[1]-b[1]) > 0.005*max(abs(a[1]), 1):
        return None, "%s 缓存 %d 行/合计 %.0f,重抓 %d 行/合计 %.0f,对不上" % (day0, a[0], a[1], b[0], b[1])
    keep = [r for r in cache["rows"] if lo <= str(r[dc])[:10] < day0]
    return keep + recent, ""

def save_cache(card, rows, mode):
    cfg = INC_CARDS[card]; f = cache_path(card); f.parent.mkdir(parents=True, exist_ok=True)
    through = max((str(r[cfg["date_col"]])[:10] for r in rows), default=date.today().isoformat())
    f.write_text(json.dumps({"through": through, "mode": mode,
                             "saved_at": datetime.now().isoformat(timespec="seconds"),
                             "rows": rows}, ensure_ascii=False), encoding="utf-8")

# ── 主流程 ────────────────────────────────────────────────────────────────
def fetch_card(cn, card, info):
    sql = (SQL_DIR / info["sql"]).read_text(encoding="utf-8")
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
    """每个线程一条自己的连接 —— pymysql 的连接不是线程安全的。"""
    if getattr(_local, "cn", None) is None:
        _local.cn = connect()
    return _local.cn

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", help="逗号分隔的卡名;不给就跑 cards_map.json 里全部")
    ap.add_argument("--raw", default="raw_metrics.json", help="并进这个文件(不存在就新建)")
    ap.add_argument("--out", help="写到哪;默认原地改 --raw")
    ap.add_argument("--dry-run", action="store_true", help="只跑不写")
    ap.add_argument("--workers", type=int, default=4,
                    help="并发条数。直连没有 60 秒超时,并发只会让每张慢一点,不会让它失败")
    a = ap.parse_args()

    mp = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    want = [c.strip() for c in a.cards.split(",")] if a.cards else list(mp)
    unknown = [c for c in want if c not in mp]
    if unknown:
        raise SystemExit("cards_map.json 里没有这些卡:%s" % unknown)

    connect().close()          # 先探一次,连不上就当场退出,不要开一堆线程再报错
    workers = max(1, min(a.workers, len(want)))
    _log("✅ 直连 OK,要跑 %d 张卡,并发 %d" % (len(want), workers))
    out, failed, total, done = {}, [], time.time(), [0]
    lock = threading.Lock()

    timings = {}
    def one(card):
        t0 = time.time()
        rows, how = fetch_card(thread_conn(), card, mp[card])
        return card, rows, how, time.time() - t0

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(one, c): c for c in want}
        for f in as_completed(futs):
            card = futs[f]
            with lock:
                done[0] += 1; i = done[0]
            try:
                _, rows, how, sec = f.result()
                out[mp[card]["key"]] = rows
                timings[card] = round(sec, 1)
                _log("  [%d/%d] %-24s %s" % (i, len(want), card, how))
            except Exception as e:
                failed.append(card)
                _log("  [%d/%d] %-24s ❌ %s" % (i, len(want), card, str(e)[:160]))
    _log("\n共 %.1f 分钟,成功 %d 张,失败 %d 张 %s"
         % ((time.time()-total)/60, len(out), len(failed), failed or ""))

    if a.dry_run:
        return 0
    raw_p = Path(a.raw)
    raw = json.loads(raw_p.read_text(encoding="utf-8")) if raw_p.exists() else {"_meta": {}, "metrics": {}}
    raw.setdefault("metrics", {}).update(out)
    # 🛑 下游 log_run.py / check_stale_cards.py 认的是 Metabase 那套 _meta 字段
    #    (run_date / seconds / failed / timings)。不写这几个,运行日志和陈旧卡告警
    #    不会报错,只是**悄悄记不到东西** —— 2026-12-01 切直连时差点漏掉。
    wall = round(time.time() - total, 1)
    meta = raw.setdefault("_meta", {})
    meta.update({
        "run_date": date.today().isoformat(),
        "source": "直连 MySQL(fetch_sql.py)",
        "n_asked": len(want), "n_cards": len(out),
        "seconds": wall, "round_seconds": [wall],
        "failed": failed, "timings": timings,
        "rounds_taken": {c: 1 for c in timings},
    })
    meta["sql_direct"] = {"run_at": datetime.now().isoformat(timespec="seconds"),
                          "workers": workers, "cards": sorted(out)}
    Path(a.out or a.raw).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    _log("已并进 %s" % (a.out or a.raw))
    return 1 if failed else 0

if __name__ == "__main__":
    sys.exit(main())
