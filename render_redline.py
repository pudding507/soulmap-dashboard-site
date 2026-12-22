#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""红线页 · Red-Line Board —— 核心指标每天一屏,和前几天比,偏离标红。

2026-12-21 新建。独立于主看板的一页(site/redline.html),不新抓数:
直接读主看板那份 raw_metrics.json,按 config/redlines.json 的清单逐行算。

口径:
  ① 只比已过完的整天:date >= run_date 的行一律不用。
  ② 每行取这张卡自己最近的一个完整日(各卡入库延迟不同,所以每行单独写日期)。
  ③ 对照值是那一天之前的 baseline_days 个完整日。比率 = 分子合计 ÷ 分母合计,金额和人数 = 日均。
  ④ 往坏的方向偏离超过 drop_pct 才标红;比率类样本不够写「样本不足」,不标色。

🛑 这一页失败不能拖垮主看板:scheduled_refresh.sh 和 daily.yml 里都是「失败只记日志」。
🛑 单张卡缺数据只影响它自己那几行(显示「无数据」),其余照出。
🛑 页面在公开仓库里,文案不写人名、内部文件名和地址。

用法:
  python3 render_redline.py --raw raw_metrics.json --out site/redline.html
"""
from __future__ import annotations
import argparse, html, json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_JSON = HERE / "config" / "redlines.json"
DEFAULTS = dict(baseline_days=7, drop_pct=20, min_den=30, min_base_num=30)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _rows(metrics, card):
    v = metrics.get(card)
    if isinstance(v, dict):
        v = v.get("rows")
    return v if isinstance(v, list) else []


def _date_of(r):
    d = r.get("date") or r.get("activity_date")
    return str(d)[:10] if d else None


def _daily(rows, where, col, once=False):
    """按天汇总一列。once=True:这一列每行重复同一个值(当日总数),一天只取一次。"""
    out = {}
    for r in rows:
        if where and any(str(r.get(k)) != str(v) for k, v in where.items()):
            continue
        d = _date_of(r)
        if not d:
            continue
        v = _num(r.get(col))
        out[d] = max(out.get(d, 0.0), v) if once else out.get(d, 0.0) + v
    return out


def compute_row(spec, metrics, run_date, cfg):
    """算一行。返回 dict:status 取 red / ok / thin(样本不足)/ info(只显示)/ nodata。"""
    base = dict(id=spec["id"], zh=spec["zh"], en=spec.get("en", ""), unit=spec.get("unit", "int"),
                card=spec["card"], status="nodata")
    rows = _rows(metrics, spec["card"])
    num = _daily(rows, spec.get("where"), spec["num"])
    has_den = bool(spec.get("den") or spec.get("den_card"))
    den = {}
    if spec.get("den_card"):
        den = _daily(_rows(metrics, spec["den_card"]), spec.get("den_where"), spec["den_col"])
    elif spec.get("den"):
        # den_once 的分母是当日总数,不能跟着 where 过滤(否则这个版本没行的日子分母成了 0)
        den = _daily(rows, None if spec.get("den_once") else spec.get("where"),
                     spec["den"], once=bool(spec.get("den_once")))
    days = sorted(d for d in (set(num) | set(den)) if d < run_date)      # 口径 ①
    if has_den:
        days = [d for d in days if den.get(d, 0) > 0]
    if not days:
        return base
    day = days[-1]                                                        # 口径 ②
    prev = days[:-1][-int(cfg["baseline_days"]):]
    scale = float(spec.get("scale", 1))

    def val(ds):
        n = sum(num.get(d, 0.0) for d in ds)
        if has_den:
            dn = sum(den.get(d, 0.0) for d in ds)
            return (n / dn * scale if dn else None), n, dn
        return (n / len(ds) if ds else None), n, None

    cur, cur_n, cur_d = val([day])
    ref, ref_n, ref_d = val(prev) if prev else (None, 0, None)
    series = [val([d])[0] for d in (prev + [day])]
    base.update(day=day, value=cur, num=cur_n, den=cur_d, base=ref, base_days=len(prev),
                series=series, delta=None, status="info")
    if ref:
        base["delta"] = (cur - ref) / ref * 100
    better = spec.get("better", "up")
    if better == "none" or base["delta"] is None:
        return base
    is_rate = has_den and not spec.get("amount_ratio")
    if is_rate and (cur_d < cfg["min_den"] or ref_n < cfg["min_base_num"]):   # 口径 ④
        base["status"] = "thin"
        return base
    bad = -base["delta"] if better == "up" else base["delta"]
    base["status"] = "red" if bad > cfg["drop_pct"] else "ok"
    return base


def load_config(path=CONFIG_JSON):
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    for k, v in DEFAULTS.items():
        cfg.setdefault(k, v)
    return cfg


def compute(metrics, run_date, cfg):
    out = []
    for g in cfg["groups"]:
        rs = []
        for spec in g["rows"]:
            try:
                rs.append(compute_row(spec, metrics, run_date, cfg))
            except Exception as e:                      # 单行出错不拖垮整页
                print(f"[redline] {spec.get('id')} 算不出来,跳过:{e!r}")
                rs.append(dict(id=spec.get("id"), zh=spec.get("zh", ""), en=spec.get("en", ""),
                               card=spec.get("card", ""), status="nodata"))
        out.append((g["title"], rs))
    return out


# ---------- 渲染 ----------
def _fmt(v, unit):
    if v is None:
        return "—"
    if unit == "pct":
        return f"{v * 100:.1f}%"
    if unit == "pct2":
        return f"{v * 100:.2f}%"
    if unit == "usd":
        return f"${v:,.2f}"
    if unit == "usd4":
        return f"${v:,.4f}"
    if unit == "sgd":
        return f"S${v:,.2f}"
    return f"{v:,.0f}"


def _frac(r):
    if r.get("den") is None:
        return ""
    n, d = r["num"], r["den"]
    f = (lambda x: f"{x:,.0f}" if abs(x - round(x)) < 1e-9 else f"{x:,.2f}")
    return f"{f(n)} / {f(d)}"


def _spark(series):
    pts = [v for v in series if v is not None]
    if len(pts) < 2:
        return ""
    lo, hi = min(pts), max(pts)
    span = (hi - lo) or 1.0
    w, h, n = 84, 22, len(series)
    xy = [(i * w / (n - 1), h - 2 - (v - lo) / span * (h - 4)) for i, v in enumerate(series) if v is not None]
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    lx, ly = xy[-1]
    return (f'<svg class="spark" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<polyline points="{path}" fill="none" stroke="currentColor" stroke-width="1.3"/>'
            f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2.2" fill="currentColor"/></svg>')


def _bi(zh, en):
    return f'{zh}<span class="e2"> {en}</span>'


STATUS = {"red": (_bi("偏离", "Off"), "red"), "ok": (_bi("正常", "OK"), "ok"),
          "thin": (_bi("样本不足", "Low sample"), "thin"),
          "info": (_bi("只显示", "Info"), "info"), "nodata": (_bi("无数据", "No data"), "thin")}

CSS = """
.rl{--rl-fg:var(--tp,#1f2430);--rl-mut:var(--ts,#5b6270);--rl-dim:var(--mut,#9aa0ac);--rl-line:var(--bd,#e7e8ec);
  --rl-card:var(--surface,#fcfcfb);--rl-red:#c62828;--rl-redbg:rgba(198,40,40,.09);--rl-ok:#2e7d32;
  margin:10px 26px 2px;padding:11px 14px 9px;border-radius:9px;background:var(--rl-card);border:1px solid var(--rl-line);
  color:var(--rl-fg);font-size:12.5px;line-height:1.45}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]) .rl{--rl-red:#ff8a80;--rl-redbg:rgba(255,138,128,.13);--rl-ok:#81c784}}
:root[data-theme=dark] .rl{--rl-red:#ff8a80;--rl-redbg:rgba(255,138,128,.13);--rl-ok:#81c784}
/* 手机:英文副标题收起,表格横向滑动(试过隐藏列,固定列宽的表会错列,不值得) */
@media (max-width:720px){.rl{margin:10px 14px 2px}.rl td .en{display:none}.rl table{min-width:780px}}
.rl *{box-sizing:border-box}
.rl .rl-h{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;margin-bottom:3px}
.rl .rl-t{font-size:13.5px;font-weight:700}
.rl .cnt{font-size:12px;color:var(--rl-mut)}.rl .cnt b{font-size:13.5px;color:var(--rl-fg)}
.rl .cnt.red b{color:var(--rl-red)}
.rl .sub{font-size:11px;color:var(--rl-dim);margin:0 0 8px}
.rl .wrap{overflow-x:auto}
.rl table{border-collapse:collapse;width:100%;min-width:960px;table-layout:fixed}
.rl th,.rl td{padding:4px 10px;text-align:right;border-top:1px solid var(--rl-line);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rl th{font-size:11px;color:var(--rl-dim);font-weight:600;border-top:0}
.rl th:first-child,.rl td:first-child{text-align:left}
.rl tr.grp td{font-weight:700;font-size:12px;padding-top:9px;border-top:0;color:var(--rl-mut)}
.rl td .en{color:var(--rl-dim);font-size:11px;margin-left:8px}
.rl td.fr{color:var(--rl-dim);font-size:11.5px}
.rl tr.red td{background:var(--rl-redbg)}.rl tr.red .st,.rl tr.red .dl{color:var(--rl-red);font-weight:700}
.rl tr.ok .st{color:var(--rl-ok)}.rl tr.thin .st,.rl tr.info .st,.rl tr.nodata .st{color:var(--rl-dim)}
.rl .spark{color:var(--rl-dim);vertical-align:middle}.rl tr.red .spark{color:var(--rl-red)}
.rl details{margin-top:8px;font-size:11px;color:var(--rl-dim)}
.rl summary{cursor:pointer}.rl details p{margin:4px 0}
"""


def block_html(groups, run_date, cfg, fetched=""):
    """红线区块本体:一个自带样式的 <section class="rl">,独立页和主看板页头共用。

    一张表到底,列宽固定 —— 分组各用各的表时列对不齐(2026-12-21 第一版踩过)。
    配色优先用主看板的变量(--tp / --bd / --surface …),独立页没有这些变量时走后面的兜底值。
    """
    flat = [r for _, rs in groups for r in rs]
    n_red = sum(r["status"] == "red" for r in flat)
    n_ok = sum(r["status"] == "ok" for r in flat)
    n_thin = sum(r["status"] in ("thin", "nodata") for r in flat)
    e = html.escape
    nb = cfg["baseline_days"]
    out = [f'<style>{CSS}</style><section class="rl" id="redline">',
           '<div class="rl-h"><span class="rl-t">红线 · Red Lines</span>'
           f'<span class="cnt red"><b>{n_red}</b> 偏离 Off</span>'
           f'<span class="cnt"><b>{n_ok}</b> 正常 OK</span>'
           f'<span class="cnt"><b>{n_thin}</b> 样本不足或无数据 Low sample</span></div>',
           f'<p class="sub">每行取该指标最近一个完整日,对照此前 {nb} 个完整日;往不利方向偏离超过 {cfg["drop_pct"]}% 标红。'
           f' ｜ Latest complete day vs the prior {nb} complete days; red when more than {cfg["drop_pct"]}% worse.</p>',
           "<div class='wrap'><table><colgroup><col><col style='width:66px'><col style='width:84px'>"
           "<col style='width:114px'><col style='width:88px'><col style='width:92px'><col style='width:104px'><col style='width:152px'>"
           "</colgroup><thead><tr>"
           + "".join(f"<th>{_bi(z, n)}</th>" for z, n in (("指标", "Metric"), ("日期", "Day"), ("当日", "Value"),
                     ("分子 / 分母", "n / d"), (f"前 {nb} 日", "Prior"), ("偏离", "Change"), ("走势", "Trend"), ("状态", "Status")))
           + "</tr></thead><tbody>"]
    for title, rs in groups:
        out.append(f'<tr class="grp"><td colspan="8">{e(title)}</td></tr>')
        for r in rs:
            label, cls = STATUS[r["status"]]
            name = f'{e(r["zh"])}<span class="en">{e(r.get("en", ""))}</span>'
            if r["status"] == "nodata":
                out.append(f'<tr class="nodata"><td>{name}</td><td>—</td><td>—</td><td>—</td><td>—</td><td>—</td>'
                           f'<td></td><td class="st">{label}</td></tr>')
                continue
            dl = "—" if r["delta"] is None else f'{r["delta"]:+.1f}%'
            out.append(f'<tr class="{cls}"><td>{name}</td><td>{e(r["day"][5:])}</td>'
                       f'<td>{_fmt(r["value"], r["unit"])}</td><td class="fr">{_frac(r)}</td>'
                       f'<td>{_fmt(r["base"], r["unit"])}</td><td class="dl">{dl}</td>'
                       f'<td>{_spark(r["series"])}</td><td class="st">{label}</td></tr>')
    out.append(
        "</tbody></table></div><details><summary>口径说明 · Method</summary>"
        f'<p>成本类是上涨算不利,其余是下跌算不利。比率类当日分母不足 {cfg["min_den"]} 或对照期分子合计不足 '
        f'{cfg["min_base_num"]} 时写样本不足,不标色。</p>'
        '<p>对照值:比率是对照期分子合计除以分母合计,金额和人数是对照期日均。各指标入库时间不同,所以每行的日期可能不一样。</p>'
        '<p>除行名写明印度或印度安卓的以外,范围是全部国家和平台。到 20 句率的分母是当天进过聊天页的用户,七天付费率按注册日成熟后才出现,两者都不能和 48 小时口径的数直接比。</p>'
        '<p>通知授权四行只算当天新装的设备在当天发生的事。授权分两层,先是 App 自己的软提示,在软提示上点开启之后才出现系统弹窗。</p>'
        '<p>Cost metrics are worse when they rise; all others when they fall. Ratios use pooled numerators and denominators; '
        'amounts use daily averages. All countries and platforms are included unless a row says India.</p>'
        '</details></section>')
    return "".join(out)


def block_for_dashboard(metrics, run_date, fetched=""):
    """给主看板页头用。任何一步出错都返回空串 —— 红线算不出来不能拖垮主看板。"""
    try:
        cfg = load_config()
        return block_html(compute(metrics, str(run_date)[:10], cfg), str(run_date)[:10], cfg, fetched)
    except Exception as e:
        print(f"[redline] 主看板页头的红线区块没出来,跳过:{e!r}")
        return ""


def render_html(groups, run_date, cfg, fetched=""):
    return ('<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>SoulMap 红线 · Red-Line Board</title>'
            '<style>:root{--surface:#fcfcfb;--plane:#f7f7f5;--tp:#1f2430;--ts:#5b6270;--mut:#9aa0ac;--bd:#e7e8ec}'
            '@media (prefers-color-scheme:dark){:root{--surface:#1b1c1f;--plane:#141517;--tp:#f2f3f5;--ts:#b7bcc7;--mut:#7f8794;--bd:#2f3237}}'
            'body{margin:0;padding:14px 0;background:var(--plane);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Segoe UI",sans-serif}</style>'
            '</head><body>' + block_html(groups, run_date, cfg, fetched) + '</body></html>')


def render(raw_path: Path, out_path: Path, config_path: Path = CONFIG_JSON):
    raw = json.loads(Path(raw_path).read_text(encoding="utf-8"))
    meta, metrics = raw.get("_meta", {}), raw.get("metrics", {})
    run_date = str(meta.get("run_date") or "")[:10]
    if not run_date:
        raise SystemExit("[redline] raw 里没有 run_date,不渲染")
    cfg = load_config(config_path)
    groups = compute(metrics, run_date, cfg)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(groups, run_date, cfg, str(meta.get("fetched_at") or "")), encoding="utf-8")
    flat = [r for _, rs in groups for r in rs]
    print(f"[redline] {len(flat)} 行 · 偏离 {sum(r['status'] == 'red' for r in flat)} · "
          f"无数据 {sum(r['status'] == 'nodata' for r in flat)} → {out_path}")
    return groups


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=str(HERE / "raw_metrics.json"))
    ap.add_argument("--out", default=str(HERE / "site" / "redline.html"))
    a = ap.parse_args()
    render(Path(a.raw), Path(a.out))


if __name__ == "__main__":
    main()
