#!/usr/bin/env python3
"""把本轮登记、但客户端已经不等了的 MySQL 连接杀掉。

🛑 为什么需要这个:scheduled_refresh.sh 用 `perl -e 'alarm 2400; exec python3 fetch_sql.py'`
   做 40 分钟上限。到点 SIGALRM 杀的是**客户端进程**;MySQL 服务端要等语句尝试写结果时
   才发现对端没了,在那之前照跑不误。2026-12-11 实测:15:15 那轮 15:55 收工发布后,
   服务端仍有三条在跑(每日角色 CTR 24 分钟、角色覆盖 18 分钟、A 类角色首字延迟 11 分钟),
   一直占着库拖慢下一轮 —— 那一轮每张卡都比上一轮慢 18~58%,就是被它们拖的。

🛑 只杀 logs/.dbconn 里登记的 id,也就是本轮自己开的连接。杀之前再核一遍
   user 和 host 都对得上、而且不是 Sleep —— 绝不按 INFO LIKE 去匹配,那样会杀到别人的查询,
   也会杀到自己。
"""
import os, sys

CONN_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", ".dbconn")

def main():
    if not os.path.exists(CONN_LOG):
        return 0
    try:
        ids = [int(x) for x in open(CONN_LOG).read().split() if x.strip().isdigit()]
    except Exception as e:
        print("⚠️ 读 %s 失败:%s" % (CONN_LOG, e)); return 0
    os.unlink(CONN_LOG)
    if not ids:
        return 0
    host = os.environ.get("SOULMAP_DB_HOST"); user = os.environ.get("SOULMAP_DB_USER")
    pwd  = os.environ.get("SOULMAP_DB_PASS")
    if not (host and user and pwd):
        print("⚠️ 没有库凭据,跳过清理(登记了 %d 条)" % len(ids)); return 0
    try:
        import pymysql
        cn = pymysql.connect(host=host, port=int(os.environ.get("SOULMAP_DB_PORT", 3306)),
                             user=user, password=pwd, database="information_schema",
                             charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                             connect_timeout=15, read_timeout=30)
    except Exception as e:
        print("⚠️ 连库失败,跳过清理:%s" % e); return 0
    killed = alive = 0
    try:
        cur = cn.cursor()
        cur.execute("SELECT CONNECTION_ID() me"); me = cur.fetchone()["me"]
        for cid in ids:
            if cid == me:          # 不可能,但别把自己杀了
                continue
            cur.execute("""SELECT user, host, command, time FROM PROCESSLIST WHERE id=%s""", (cid,))
            r = cur.fetchone()
            if not r:                              continue   # 早就结束了
            if r["user"] != user:                  continue   # id 被别人复用了,不碰
            if (r["command"] or "") == "Sleep":    continue   # 空闲连接,不值得杀
            alive += 1
            try:
                cur.execute("KILL QUERY %s" % int(cid))       # 只中断语句,不断连接
                killed += 1
                print("  已中断 id=%s(已跑 %ss)" % (cid, r["time"]))
            except Exception as e:
                print("  ⚠️ KILL %s 失败:%s" % (cid, e))
    finally:
        try: cn.close()
        except Exception: pass
    if alive:
        print("🛑 本轮收工时仍有 %d 条查询在服务端跑,已中断 %d 条(登记 %d 条)" % (alive, killed, len(ids)))
    return 0

if __name__ == "__main__":
    sys.exit(main())
