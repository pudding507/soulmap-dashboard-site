#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""比对两份 raw_metrics.json,逐卡逐行看数字有没有变。

用途:把抓数从 Metabase 换成直连之前,必须确认「同一张卡、同一段 SQL,两条路跑出的数一样」。
排序规则、类型转换、日期格式这些差异都不会报错,只会让数字悄悄变 —— 只能靠对数发现。

用法:  python3 tools/compare_raw.py 旧.json 新.json [--key 某张卡]
"""
import argparse, json, sys
from datetime import datetime
from pathlib import Path

def norm(v):
    """两条路的类型/格式不同,先归一化再比。
    Metabase 给 '4,672' / 'Nov 28, 2026';直连给 4672 / date。不归一化会 100% 报差异。"""
    if v is None: return None
    s = str(v).strip()
    if s == "": return None
    try:
        return round(float(s.replace(",", "")), 4)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%Y/%m/%d", "%d %b %Y"):
        try:
            return datetime.strptime(s[:19].split("T")[0].split(" 0")[0].strip()
                                     if fmt == "%Y-%m-%d" else s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return s


def rows_of(blob, key):
    v = blob.get("metrics", {}).get(key)
    if v is None: return None
    return v.get("rows") if isinstance(v, dict) else v

def sig(rows):
    """把一张卡的结果压成可比的集合:每行是「排好序的 键=值」。"""
    out = []
    for r in rows:
        out.append(tuple(sorted(((k, norm(v)) for k, v in r.items()), key=lambda kv: kv[0])))
    return sorted(out, key=repr)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("old"); ap.add_argument("new")
    ap.add_argument("--key", help="只比这一张")
    ap.add_argument("--show", type=int, default=3, help="每张卡最多打几行差异")
    a = ap.parse_args()
    o = json.loads(Path(a.old).read_text(encoding="utf-8"))
    n = json.loads(Path(a.new).read_text(encoding="utf-8"))
    keys = [a.key] if a.key else sorted(set(o.get("metrics", {})) | set(n.get("metrics", {})))

    same = only_old = only_new = 0
    diffs = []
    for k in keys:
        ro, rn = rows_of(o, k), rows_of(n, k)
        if ro is None: only_new += 1; continue
        if rn is None: only_old += 1; print("⚠️ 新的里没有:", k); continue
        so, sn = sig(ro), sig(rn)
        if so == sn:
            same += 1; continue
        a_, b_ = set(so), set(sn)
        diffs.append((k, len(ro), len(rn), sorted(a_ - b_, key=repr), sorted(b_ - a_, key=repr)))

    print("\n完全一致 %d 张 · 有差异 %d 张 · 旧有新无 %d 张 · 新有旧无 %d 张"
          % (same, len(diffs), only_old, only_new))
    for k, lo, ln, miss, extra in diffs:
        print("\n── %s ── 旧 %d 行 / 新 %d 行,少 %d 行、多 %d 行" % (k, lo, ln, len(miss), len(extra)))
        for r in miss[:a.show]:  print("   旧有新无:", dict(r))
        for r in extra[:a.show]: print("   新有旧无:", dict(r))
    return 1 if diffs else 0

if __name__ == "__main__":
    sys.exit(main())
