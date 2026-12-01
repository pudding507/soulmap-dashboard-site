#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 Metabase 重新生成 cards_map.json(卡名 → metric key / card_id / SQL 文件名)。

fetch_sql.py 运行时不碰 Metabase,靠这个文件认卡。
🛑 **加了新卡、改了卡名、或者卡挂上/摘下看板之后,必须重跑这个脚本**,
   否则 fetch_sql.py 要么找不到卡,要么用旧 key 写进 raw_metrics —— 两种都不报错,
   只是页面上那张卡悄悄空掉(和 DASHBOARD_RULES 第二节说的是同一类坑)。

用法:  source ~/.soulmap_env && python3 tools/refresh_cards_map.py
"""
import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import fetch_metabase as fm

SQL_DIR = Path.home() / "DataGripProjects/soulmap_dashboard/Metabase"

def main():
    tok = fm.login()
    mp = {}
    for did in (24, 25):
        _, cards = fm.get_dashboard_cards(tok, did)
        for c in cards:
            name = c["card_name"]
            f = name.replace("/", "-")      # 卡名里的 / 归档成文件时换成 -(见 DASHBOARD_RULES 5.1)
            mp[name] = {"key": fm.safe_metric_id(name, c["card_id"]),
                        "card_id": c["card_id"], "sql": f + ".sql",
                        "dashboard": did, "file_ok": (SQL_DIR / (f + ".sql")).exists()}
    bad = [k for k, v in mp.items() if not v["file_ok"]]
    (HERE / "cards_map.json").write_text(json.dumps(mp, ensure_ascii=False, indent=1), encoding="utf-8")
    print("写出 cards_map.json,%d 张卡" % len(mp))
    if bad:
        print("🛑 这些卡本地没有 SQL 文件,fetch_sql.py 跑不了,先 push_card.py --pull:")
        for k in bad: print("   ", k)
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
