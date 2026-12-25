#!/bin/bash
# SoulMap 看板 · 定时抓数 → 渲染 → 推 GitHub(Cloudflare Pages 监听仓库自动部署)
#
# 2026-11-19 新建。此前这条管线跑在 GitHub Actions 上,账号 billing 限制后跑不了,
# 改成跑在公司常开的那台机器(地址见本地 CLAUDE.md,**本仓库公开所以不写在这里**)。
#
# 🔴 2026-12-05 由一天 4 次(12:20/14:20/17:20/21:20)改成 **每两小时一轮,偶数点 :15**,
#    00:15 ~ 22:15 共 12 轮。原来夜里空 15 小时。
#    🛑 换日后第一轮是 12:15,排在 firebase ETL(实测 11:02 上下)之后;
#       **00:15 ~ 10:15 那 6 轮拿到的是前天的埋点数** —— 页面 lag_note 里已写明这一点,
#       改时刻表时别把那句话漏掉。
#
# 手动跑:bash scheduled_refresh.sh
#
# 凭据放在 ~/.soulmap_env 和 ~/.lark_env(chmod 600),不写进代码:
#   ~/.soulmap_env : METABASE_USER / METABASE_PASSWORD
#   ~/.lark_env    : 拉变更登记表用;缺了不致命,changes.json 会沿用上一次
#
# 推送用 SSH deploy key(~/.ssh/id_ed25519_soulmap),只对这一个仓库有写权限。
set -uo pipefail
cd "$(dirname "$0")"

# 🛑 launchd 不带语言环境。系统自带的 Python 3.9 在 LANG 未设时,
#    读「超过 1024 字节且含中文」的行会报 Non-UTF-8 语法错误 ——
#    本项目几乎每个文件都是中文注释,不设这两行必炸(CityPLX 11-18 踩过)。
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
[ -f "$HOME/.soulmap_env" ] && . "$HOME/.soulmap_env"
[ -f "$HOME/.lark_env" ]    && . "$HOME/.lark_env"

# 推哪个远程:必须是 GitHub —— Cloudflare Pages 监听的是它。
# 本机的远程叫 github / gitlab,别处可能叫 origin,这里自动认。
REMOTE=$(git remote | grep -x github || git remote | grep -x origin || git remote | head -1)
RUN_START=$(date +%s)                 # 整轮耗时,发布成功时播报要用

mkdir -p logs; LOG="logs/refresh.log"
# 🔴 2026-11-20 加轮转。此前 refresh.log 只追加不清理,一天四轮一直长下去。
#    超过 2MB 就转存成 .1(只留一份),旧的那份下次轮转时被覆盖。
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 2000000 ]; then
  mv -f "$LOG" "$LOG.1"
fi
log(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
# 🔴 2026-11-20 新增告警。此前**八个会让整轮停下的地方一个告警都没有**,
#    只写日志文件 ⇒ 看板静默停更,除非有人主动点开页面看日期才会发现。
# 🛑 notify.py 自己永远返回 0(webhook 没配、网络不通都只打印),
#    所以这里不加 `|| true` 也不会把流水线带下去。
alert(){ python3 notify.py --project SoulMap "$1" "$2" >> "$LOG" 2>&1; }

# 🔴 2026-12-25 新增:发布成功也播报一条,不再只在出错时响。
#    此前八处告警全是出错时的,正常更新时群里没有任何声音 ——
#    读看板的人无从知道手上这版是几点的数,只能自己点开页面看日期。
# 🛑 看板地址不写进代码(本仓库公开):优先读 SOULMAP_DASHBOARD_URL,
#    没配就从 remote 推(Pages 项目与仓库同名)。remote 在 .git/config,不随提交走。
notify_done(){
  local mins=$(( ( $(date +%s) - RUN_START + 30 ) / 60 ))
  local kind="增量轮"
  [ -n "${SOULMAP_FULL_INC:-}" ] && kind="全量轮(含每日一次的卡)"
  local body
  body=$(python3 - "$n" "$mins" "$kind" <<'PY' 2>/dev/null
import json, sys
n, mins, kind = sys.argv[1], sys.argv[2], sys.argv[3]
m = json.load(open("raw_metrics.json"))["_meta"]
lines = [f"数据日期 {m.get('run_date','?')} · {kind}",
         f"抓到 {n} / {m.get('n_asked','?')} 张卡,整轮 {mins} 分钟"]
bad = m.get("failed") or []
if bad:
    lines.append(f"{len(bad)} 张没抓到:" + "、".join(str(x) for x in bad[:5])
                 + ("…" if len(bad) > 5 else ""))
print("\n".join(lines))
PY
)
  [ -n "$body" ] || body="抓到 $n 张卡,整轮 $mins 分钟"
  # 🛑 firebase ETL 实测 11:02 上下。在它之前跑的轮次,埋点类数字还是前一天的。
  if [ "$(date +%H)" -lt 11 ]; then
    body="$body
埋点类数字还是前一天的(firebase ETL 约 11:00,这轮跑在它之前)"
  fi
  local url="${SOULMAP_DASHBOARD_URL:-}"
  if [ -z "$url" ]; then
    local repo
    repo=$(git remote get-url "$REMOTE" 2>/dev/null \
             | sed -E 's#.*[/:][^/]+/([^/]+)$#\1#; s#\.git$##')
    [ -n "$repo" ] && url="https://$repo.pages.dev/"
  fi
  [ -n "$url" ] && body="$body
$url"
  alert "已更新" "$body"
}

# 旧锁清理:一次完整抓数约 25 分钟,超过 70 分钟还占着锁就是上次卡死了
if [ -d logs/.lock ] && [ $(( $(date +%s) - $(stat -f %m logs/.lock) )) -gt 4200 ]; then
  log "锁已超过 70 分钟,当成旧锁清掉"; rmdir logs/.lock 2>/dev/null
fi
if ! mkdir logs/.lock 2>/dev/null; then
  # 🔴 2026-12-17:mkdir 失败有两种原因,必须分开报。
  #    2026-12-16 21:27 ~ 12-17 11:15 主机磁盘 100%,mkdir 根本建不出目录,
  #    却一律记成「上一次还在跑」—— 两个项目的看板连停 13 小时(各 6 轮),
  #    日志上完全看不出是磁盘的事,排查时一直在找根本不存在的锁。
  if [ -d logs/.lock ]; then
    log "上一次还在跑,跳过"
    exit 0
  fi
  avail=$(df -h . 2>/dev/null | tail -1 | awk '{print $4}')
  log "❌ 建不出锁目录,而锁并不存在 —— 多半是磁盘满(可用 ${avail:-未知}),这一轮没跑"
  alert "没跑起来:建不出锁目录" "mkdir logs/.lock 失败,但锁目录并不存在,多半是磁盘满。当前可用空间 ${avail:-未知}。这一轮没抓数。"
  exit 4
fi
stage_dir=""
trap 'if [ -n "$stage_dir" ]; then rm -f "$stage_dir/result.json" "$stage_dir/result.json.tmp"; rmdir "$stage_dir"; fi; rmdir logs/.lock 2>/dev/null; if [ -s logs/.dbconn ]; then python3 kill_stale_conns.py >> "$LOG" 2>&1; fi' EXIT

log "===== 开始 ====="
for v in METABASE_USER METABASE_PASSWORD; do
  if [ -z "${!v:-}" ]; then log "缺少 $v(写进 ~/.soulmap_env),退出"
    alert "没跑起来:缺凭据" "缺少环境变量 $v,应该写在 ~/.soulmap_env 里。这一轮没抓数。"
    exit 3; fi
done

# 机器刚唤醒时网络可能还没好,先等(最多 2 分钟)
for i in 1 2 3 4 5 6; do
  curl -s -o /dev/null --max-time 10 https://metabase.stylepedia.co/ && break
  log "网络还没好(第 $i 次),20 秒后再看"; sleep 20
done

# 取最新代码。有本地改动就不动 —— 主机上不改代码,改了说明有人手工动过,先弄清楚再说
# 🔴 2026-12-02 往排除清单里补了 changes.json 和 anomaly_history.json。
#    它们**每轮都会被重写**(前者 fetch_changes.py、后者 render --history),
#    但只在最后「发布成功」那一步才被 commit ⇒ **只要有一轮没发布成功,它们就一直脏着**,
#    之后每一轮都会判成「有人手工改过代码」而跳过 git pull,主机就永远停在失败那天的代码上。
#    12-01 实测:17:20 那轮失败 → changes.json 脏 → 21:20 不再 pull → 拿不到直连那版,
#    又按老的 Metabase 抓法跑了一遍、再次失败。它们是生成出来的状态,不是代码,不该挡 pull。
if [ -n "$(git status --porcelain -- ':!site/' ':!logs/' ':!raw_metrics.json' ':!raw_energy_ab.json' ':!changes.json' ':!anomaly_history.json' ':!backup/')" ]; then
  log "⚠️ 主机上有未提交的代码改动,跳过 git pull(代码只在本机改)"
else
  git pull -q --rebase --autostash "$REMOTE" main >> "$LOG" 2>&1 || log "⚠️ git pull 失败,用本地这版继续"
fi

# 🛑 测试在抓数**之前**跑。卡没登记、fmt 写错、列名拆不出英文这类
#    等渲染完才发现,一整轮卡就白抓了(约 25 分钟)。
# 🛑 测试输出单独写一个文件,**不要并进 refresh.log** ——
#    test_log_run 会故意喂坏文件、用假的「抓到 71/88 卡」做夹具,
#    混进运行日志里,以后排查的人会把夹具数据当成真的抓数结果(2026-11-20 踩过)。
# 🔴 2026-11-20 改:测试**不再拦截**,红了也照常抓数发布,只推 Lark。
#    原来是 `exit 1`,等于 55 条测试里那 51 条「顶多显示得丑一点」的
#    (movers 榜单 20 条、日志 7 条、中英拆分那批)握着「停掉整个看板」的权力。
#    实测踩过:自己写的规则太严,把 fallback_pct 最大值 0.01 判成「忘了乘 100」
#    (SQL 里 ROUND(100.0 * …) 已经乘过,兜底率真就是万分之一)——
#    那种误报要是留在拦截位上,看板白停一整天而且没人知道。
# 🛑 **代价要认**:真会显示错数的那 4 条(百分比量纲 / 格式名没实现 /
#    卡 ID 重复 / 翻译表重复 key)现在也不拦了,错数会上线。
#    靠的是告警 + 这几种错大多很显眼(7540% 一眼就不对)。
#    🔴 唯一不显眼的是「格式名没实现」—— $97.43 会显示成 97,看着像个正常的数。
if ! python3 -m unittest discover -s tests > logs/tests.log 2>&1; then
  log "⚠️ 单元测试没过(**不拦截**,照常抓数发布);详见 logs/tests.log"
  tail -15 logs/tests.log >> "$LOG"
  alert "测试没过(已照常发布)" "$(grep -E '^(FAIL|ERROR):' logs/tests.log | head -8)

不拦截是 11-20 定的:51/55 条测试顶多让页面难看,不值得停掉整个看板。
但真会显示错数的那 4 条也在里面,看到这条告警请去 logs/tests.log 确认是哪一条。"
else
  log "测试通过($(grep -c . logs/tests.log) 行输出在 logs/tests.log)"
fi

# 变更登记表(页头的改动日志和读数切点)。拉不到不致命:changes.json 会沿用上一次
python3 fetch_changes.py >> "$LOG" 2>&1 || log "⚠️ 拉 Lark 变更失败,沿用上一次的 changes.json"

# ╔════════════════════════════════════════════════════════════════════════╗
# ║ 🔴 2026-12-01:抓数从 Metabase 换成直连数据库(fetch_sql.py)            ║
# ╚════════════════════════════════════════════════════════════════════════╝
#   【为什么换】Metabase 前面的 nginx 有 60 秒硬超时,是整条管线的天花板:
#     · 5 张卡单张就要 65~140 秒,**永远跑不完**,长期靠沿用旧值撑着;
#     · 4 并发会把本来 45 秒的卡拖过 60 秒 ⇒ 第 1 轮只抓到 56/82,
#       要靠第 2、3 轮降并发重试,那两轮花掉 19 分钟,占整轮墙上时间的六成;
#     · 整轮 30.7 分钟,已经贴着本脚本 40 分钟的上限 —— 库稍微慢一点就整轮不发布。
#   【换了之后】数据库本身没有语句超时(实测 max_execution_time=0,全表扫 5 分钟不被杀)
#     ⇒ 不需要多轮重试,一轮跑完。实测 84 张全部成功、0 失败、19.3 分钟。
#   【数对不对】同一段 SQL 两条路背靠背各跑一次,跑成的逐字一致(2026-12-01 实测 5 张)。
#     直连的连接排序规则已显式设成和 Metabase 一样的 utf8mb4_unicode_ci,
#     不对齐的话隐式字符串比较会悄悄给出不同的数且不报错。
#   【SQL 从哪来】🔴 2026-12-02 更正:**仍然从 Metabase 读卡片原文**(--sql-from metabase,默认)。
#     12-01 这里写的是「读本地 soulmap_dashboard/Metabase/*.sql」,那是错的 —— 那个库只在本机、
#     没有远程,主机上没有这个目录。12-02 10:34 主机第一次跑直连,84 张卡全报
#     No such file or directory,0.2 秒整轮失败(护栏拦住了,线上保留上一版)。
#     读卡是 /api/card/<id> 的小请求(84 张约 1 秒),不碰 60 秒那道墙;**查询仍然直连库跑**。
#     🛑 所以在本地改完 .sql 要 push_card.py --push 推回 Metabase,**否则管线跑的还是旧那版**。
#     🛑 加卡 / 改卡名之后要跑 tools/refresh_cards_map.py 重新生成 cards_map.json。
#   【退回去怎么退】把下面这段换回 `python3 fetch_metabase.py --out raw_metrics.json`。
#     fetch_metabase.py 原样保留,没有删。
stage_dir=$(mktemp -d logs/.fetch.XXXXXXXX) || exit 1
stage_result="$stage_dir/result.json"
fetch(){ perl -e 'alarm shift; exec @ARGV' "$FETCH_ALARM" python3 fetch_sql.py --workers 6 \
           $FETCH_SKIP_SLOW --raw raw_metrics.json --out "$stage_result" --checkpoint >> "$LOG" 2>&1; }
# 🔴 2026-12-10:05 点那轮完整重抓,其余轮次走增量(INC_CARDS 里的卡只重抓最近 4 天)。
#   `SOULMAP_FULL_INC` 是 fetch_sql.py 里现成的开关,不是新写的。
#   周一本来就强制完整重抓(inc_ok 里判 weekday()==0),这里只多加一个每天的全量点。
#   🛑 全量轮比增量轮慢得多,05:15 这个点是为了落在库最闲的时段。改点要同步改 plist。
#
# 🔴 2026-12-14:两种轮次的参数分开。起因是 12-10 起每轮只抓到 50~61 张、
#   常常到不了 35 张的发布门槛,线上连着几天停在上一版。
#   实测最慢的那十几张占掉 71% 的总时长,而它们全是按天或更长周期的指标 ——
#   每两小时刷一次本来也读不出新东西(名单和入选条件见 fetch_sql.py 的 SLOW_CARDS)。
#   · 05 点轮:跑全部 78 张,alarm 放到 7200(全量约需 47 分钟),单卡读超时沿用 1800。
#     05:15 到下一轮 07:15 有两小时,不会重叠。
#   · 其余 11 轮:--skip-slow 只跑 66 张,alarm 仍 2400,单卡读超时压到 600 ——
#     撞墙的卡 10 分钟就放弃、把线程还回去,不再一张卡吃掉整轮四分之三的预算。
#   🛑 改 05 这个点要同步改三处:本行、plist 的 StartCalendarInterval、上面那段注释。
FETCH_ALARM=2400
FETCH_SKIP_SLOW="--skip-slow"
export SOULMAP_READ_TIMEOUT=600
if [ "$(date +%H)" = "05" ]; then
  export SOULMAP_FULL_INC=1
  FETCH_ALARM=7200
  FETCH_SKIP_SLOW=""
  unset SOULMAP_READ_TIMEOUT
  log "05 点整轮:完整重抓 + 跑全部卡(含每日一次的那几张),上限 2 小时"
else
  log "常规轮:跳过每日一次的卡,单卡读超时 600 秒"
fi
log "开始抓数(直连)"
fetch_rc=0
fetch || fetch_rc=$?
# Perl 的 SIGALRM 退出码是 128+14。它可能在最后几张卡尚未返回时截断进程，
# 这时读取本轮最后一个原子快照。其他异常按整轮失败处理。
if [ "$fetch_rc" -ne 0 ] && [ "$fetch_rc" -ne 142 ]; then
  log "抓数出错($fetch_rc),不发布"; python3 log_run.py --fetch-failed >> "$LOG" 2>&1
  alert "抓数失败,这一轮没发布" "直连抓数出错($fetch_rc)。线上保留上一版。"
  exit 1; fi

# 只数本轮成功的卡；累计保留的旧数据不能算进 35 张发布门槛。
n=$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1]))["_meta"]; print(m["n_cards"])' "$stage_result" 2>/dev/null) || n=0
if [ "$n" -lt 35 ]; then
  log "只抓到 $n 张新卡(门槛 35),不发布,线上保留上一版"
  python3 log_run.py --fetch-failed >> "$LOG" 2>&1
  alert "抓到的卡太少,这一轮没发布" "本轮只抓到 $n 张(门槛 35)，线上保留上一版。"
  exit 1; fi
if [ "$fetch_rc" -eq 142 ]; then log "触及 40 分钟上限,发布已抓到的 $n 张卡"; fi
mv -f "$stage_result" raw_metrics.json || { log "暂存结果合并失败,不发布"; exit 1; }
log "抓到 $n 张卡"

# 这一轮抓了多久、哪几张慢、哪几张没抓到 → logs/runs.jsonl
python3 log_run.py >> "$LOG" 2>&1 || log "⚠️ 记录运行日志失败(不影响发布)"

# 🔴 2026-11-27 新增:连续几轮抓不到的卡要有人知道。
#    页面上这些卡只是「沿用旧值」,不报错、不缺卡,门槛 35 那条护栏也拦不住 ——
#    实测 11-25~11-27 有四张卡长期抓不到,一直没人发现。
python3 check_stale_cards.py >> "$LOG" 2>&1 || log "⚠️ 陈旧卡检查失败(不影响发布)"

# 抓完数再跑一次:百分比量纲那条要有 raw_metrics.json 才验得了
# 同上:不拦截,只告警。这一轮里**唯一真会显示错数**的是百分比量纲那条
# (pct 列出现 >1.5 的值 ⇒ 页面会显示 7540% 那种数)。
python3 -m unittest discover -s tests > logs/tests-with-data.log 2>&1 \
  || { log "⚠️ 带数据的测试没过(**不拦截**,照常发布);详见 logs/tests-with-data.log"
       tail -15 logs/tests-with-data.log >> "$LOG"
       alert "带数据的测试没过(已照常发布)" "$(grep -E '^(FAIL|ERROR):' logs/tests-with-data.log | head -8)

这一步里真会显示错数的是百分比量纲那条:pct 列出现 >1.5 的值,页面会显示成 7540% 那种。
看到这条请立刻去线上核对相关卡。"; }

# --history:把今天上榜的卡记进 anomaly_history.json,连续上榜的压制规则靠它
python3 render_dashboard.py --raw raw_metrics.json --out site/index.html --history >> "$LOG" 2>&1 \
  || { log "❌ 渲染主页出错,不发布"
       alert "渲染出错,这一轮没发布" "render_dashboard.py 报错,线上保留上一版。\n日志尾部:\n$(tail -8 \"$LOG\")"
       exit 1; }
# 红线页(2026-12-21):复用同一份 raw,失败只记日志,不影响主页发布
python3 render_redline.py --raw raw_metrics.json --out site/redline.html >> "$LOG" 2>&1 \
  || log "⚠️ 红线页渲染出错,这一轮沿用上一版 redline.html"
# 🔴 2026-12-17 停掉能量实验页的每轮渲染。
#   能量定价实验 2026-11-24 14:10 已整体停止,按 arm 分组的七张卡 11-26 从主看板下线,
#   这一页因此只剩三张通用卡 —— 而那三张已经在主看板的「⑦ 收入」和「⑩ 单位经济」里,
#   页面本身也没有任何入口链接得到。每轮渲染只会在日志里刷 7 条「没建出来」。
#   🛑 render_energy_ab.py 保留:手动重出历史快照、重发 artifact 时还要用它
#      (python3 fetch_metabase.py --dashboard-ids 25 --out raw_energy_ab.json
#       && python3 render_energy_ab.py --raw raw_energy_ab.json --out site/energy-ab-artifact.html --artifact)

# ── 专题页(2026-12-22 新增)────────────────────────────────────────────
# Report / 数据与链路健康 / 对话质量三页,复用同一份 raw_metrics.json,**不额外抓数**。
# 它们不走 git:由 wrangler 直接传到公司 Cloudflare 账号的三个 Pages 项目,
# 所以主看板那条「push GitHub → Pages 自动部署」的链路完全不受影响。
# 🛑 任何一步失败都只记日志、继续往下走 —— 专题页没更新不该拖住主看板发布。
# 🛑 三页串行上传约 1.5~2 分钟,排在 git push 之前,会让主看板发布相应延后。
# 前置条件(主机上缺任何一样都会整段跳过,日志里有一行说明):
#   ~/.cloudflare_env          公司账号凭据,600 权限,不进仓库
#   tools/node_modules/wrangler  锁 3.80.0(4.x 要 Node>=22,本机是 v20)
#   ~/.local/node/bin          node 装在这里,不在默认 PATH 上
if [ -r "$HOME/.cloudflare_env" ] && [ -d tools/node_modules/wrangler ]; then
  export PATH="$HOME/.local/node/bin:$PATH"
  . "$HOME/.cloudflare_env"
  for pg in report data-quality chat-quality; do
    mkdir -p "pages/$pg"
    if python3 render_dashboard.py --raw raw_metrics.json \
         --out "pages/$pg/index.html" --page "$pg" --prev site/index.html >> "$LOG" 2>&1; then
      # wrangler 会缓存上次用过的 Account ID 并优先用它,换账号发布会发错地方
      rm -rf tools/node_modules/.cache/wrangler
      if (cd tools && npx wrangler pages deploy "../pages/$pg" \
            --project-name="soulmap-$pg" --branch=main --commit-dirty=true) >> "$LOG" 2>&1; then
        log "专题页 $pg 已发布"
      else
        log "⚠️ 专题页 $pg 上传失败,线上沿用上一版"
      fi
    else
      log "⚠️ 专题页 $pg 渲染出错,跳过上传"
    fi
  done
else
  log "跳过专题页:缺 ~/.cloudflare_env 或 tools/node_modules/wrangler"
fi

# 🛑 要提交的不只是 site/ —— logs/runs.jsonl、anomaly_history.json、changes.json
#    都是跨轮次的状态,漏了它们连续上榜的压制规则会永远读到空历史。
#    (GitHub Actions 那版原来就漏了这三个,2026-11-19 才发现)
git add -A site/ logs/runs.jsonl anomaly_history.json changes.json
if git diff --cached --quiet; then log "没有变化,不提交"; exit 0; fi
git -c user.name=soulmap-bot -c user.email=bot@users.noreply.github.com \
    commit -q -m "dashboard $(date -u +%F_%H%M)" || { log "提交失败"; exit 1; }

# Cloudflare Pages 监听 GitHub 仓库,push 上去就会自动部署
for i in 1 2 3; do
  if git push -q "$REMOTE" main 2>>"$LOG"; then
    log "已推送到 $REMOTE,Pages 会自动部署"
    notify_done
    exit 0
  fi
  log "push 被拒(第 $i 次),拉一下再试"
  git pull -q --rebase --autostash -X ours "$REMOTE" main >> "$LOG" 2>&1
  sleep 5
done
# 🛑 push 失败不删本地提交 —— 下一轮会连着一起推。
#    deploy key 还没配好的时候,这里每轮都会失败,但抓数和渲染的成果都留在本地,
#    钥匙配好后第一轮就会把积攒的提交一起推上去。
log "❌ push 失败三次($REMOTE),本地已提交,下一轮会带上"
alert "推送失败,线上没更新" "数抓到了、页面也渲染好了,但 push 到 $REMOTE 失败三次。\n产物留在主机本地,下一轮会一起推。连着两轮看到这条就要上机器看了。"
exit 1
