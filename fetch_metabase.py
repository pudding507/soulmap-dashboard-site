#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SoulMap 看板 · 从 Metabase 抓卡片结果 → raw_metrics.json

参考 kix daily-report/src/metabase_client.py 的三步:
  ① login          POST /api/session            拿 session token
  ② list cards     GET  /api/dashboard/{id}     取每张卡 card_id + name
  ③ run card       POST /api/card/{id}/query/json  让 Metabase 跑 SQL、返回 JSON 行

产物:{metric_id: [row, ...]},每张卡一个 key(metric_id = 卡名转 ASCII)。
用法:
  python3 fetch_metabase.py                 # 抓 dashboard 24+25 全部卡 → raw_metrics.json
  python3 fetch_metabase.py --limit 3       # 只抓前 3 张(冒烟测试)
  python3 fetch_metabase.py --dashboard-ids 24,25 --out raw_metrics.json

2026-10-19 改两处:
  ① 支持多看板。18 是 Report raw(基础监控),24 是 experiment(0.99/付费墙/额度墙/邀请/语音)。
     10-15 玩法改成 0.99 直购之后,新玩法的卡全在 24,只抓 18 的话看板上一张都看不到。
     两边有 15 张重叠卡(DAU/新用户/留存等),按 card_id 去重,只抓一次。
  ② 加 KEY_OVERRIDE。safe_metric_id 不转 ASCII(原 docstring 写了但没实现),
     24 的卡名带中文和 ·—,直接转出来是「现状_各国新用户与聊天深度_·_snapshot_—_...」,
     没法在 render 的 SECTIONS 里用。给这 22 张新卡显式指定英文 key。

⚠️ 凭据只从环境变量读,没有就报错退出(见 login())。**任何情况下都不要把密码写进代码。**
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error as E
import urllib.request as U
from datetime import date
from pathlib import Path

BASE_URL = os.environ.get("METABASE_URL", "https://metabase.stylepedia.co")
USERNAME = os.environ.get("METABASE_USER", "")      # 本地跑:export METABASE_USER=...
PASSWORD = os.environ.get("METABASE_PASSWORD", "")  # 线上:放 GitHub Actions secrets(勿写进代码)
# 🔴 2026-11-19 看板 18 与 24 合并:18「Report raw」的 17 张独有卡并入 24,
#    24 改名「SoulMap 看板 · SoulMap Dashboard」(80 张卡),**18 已归档**。
#    合并前两边重叠 21 张,每轮要按 card_id 去重;合并后不需要了,但去重逻辑留着无害。
#    想还原:Metabase 归档区还原看板 18,再把这里改回 "18,24,25"。
# 24 = SoulMap 看板(全部常规卡) · 25 = 能量定价实验
DASHBOARD_IDS = [int(x) for x in
                 os.environ.get("SOULMAP_DASHBOARD_IDS", "24,25").split(",") if x.strip()]

# 抓了也不渲染的卡 —— 2026-10-19 从 render 的 SECTIONS 里删掉了这三张,
# 但它们还挂在 Metabase 看板 18 上。不跳过的话每轮白抓三张(其中撞墙那张要扫 firebase_event)。
# 🛑 想重新显示,先在 render_dashboard.py 的 SECTIONS 里加回来,再从这里删掉 ——
#    只改一边的话会静默不显示。
# 🛑 2026-10-21:其中 353 / 396 / 398 / 344 / 370 五张**已在 Metabase 归档**,
#    不会再出现在看板的 dashcards 里 ⇒ 这里的条目已是冗余,留着只为记录原因。
# 🛑 2026-10-28:341 / 354 / 394 三张**已从看板 18 摘牌**(摘 dashcard,卡没归档)——
#    它们停抓之后还挂在看板 18 上,每次打开 Metabase 看板都在那儿、还显示着旧值,
#    容易被当成当前数据读。摘牌后这三条也变成冗余配置,同样只留作记录。
#    看板 18 摘牌前的备份:scratchpad/dashboard_18.bak_20261028.json
#    🛑 **恢复的话:先把 dashcard 加回看板 18,再从这里删掉对应条目。**
#    ⚠️ 2026-11-19 看板 18 已并入 24 并归档,上面这几条讲的是当时的情形,保留作记录;
#       现在要恢复某张卡,是加回**看板 24**。
#    ⇒ 现在只剩 **404** 一张是「挂在看板上但停抓」的(等 firebase_event 加索引后恢复)。
SKIP_CARDS = {
    396: "Monetize_free quota wall daily —— 已被看板 24 的 424 替代(那张用真正的 chat_wall_blocked 事件)",
    398: "Monetize_trial cohort —— 10-15 起免费试用被 0.99 替代,分母持续萎缩",
    353: "Chat_voice text ratio —— 已被看板 24 的 418 替代(那张分国家分天)",
    341: "Activation_first msg latency —— 依赖的两个埋点从 3.1.1 起基本停发,近 30 天只剩 20 条和 6 条",
    # ↓ 2026-10-21 停抓。前两张是「均值类卡」,Michael 10-21 反馈明确归为「用处不大:
    #   均值会被长尾带偏,和人·天≥10条的聊深对不上,没有决策用途」⇒ 不值得为它们优化 60 秒的慢查询。
    354: "Chat_AI latency —— 均值类,无决策用途;且 turn_log 近 14 天 1,163 万行,查询 60 秒超时,自 10-10 起一直沿用旧值",
    394: "Model_provider daily —— 同上,自 10-10 起一直沿用旧值",
    # ↓ 瓶颈是 firebase_event(1,077 万行/5.5GB)缺 (uid,event_date) 复合索引,SQL 改不动,等 DDL。
    #   在那之前每天被抓 5 次 × 3 轮 = 15 次注定 60 秒超时的重查询,是压 Metabase 的那类负载。
    #   (🔴 2026-11-05 起定时改为一天 1 次,这类负载同步降到五分之一。)
    404: "付费墙实验_分臂漏斗 —— day0 62.8s + events_day0 82s,必定超时;等 firebase_event 加 (uid,event_date) 索引后恢复",
    # 2026-11-19 发现:它既不在 SECTIONS 也不在这里,每轮被抓一次再扔掉,是纯白抓。
    384: "Monetize_usage distribution 30d —— 挂在看板上但 SECTIONS 里没有,不渲染",
    # ↓ 🔴 2026-12-01:这 5 张改由 fetch_sql.py 直连数据库抓,Metabase 这边不再抓。
    #   它们单张就要 65~140 秒,**全部超过 nginx 的 60 秒上限**,走 Metabase 永远跑不完 ——
    #   实测直连 5 并发 4.1 分钟全部成功,而走这边是每轮 ×3 轮注定失败、白耗近 19 分钟。
    #   🛑 换抓法不是下线。(其中 399、442 已于 2026-12-11 下线,见本块末尾。)
    399: "付费漏斗分国家 —— 2026-12-01 改走 fetch_sql.py 直连;2026-12-11 下线(见本块末尾)",
    386: "装机日素材漏斗 —— 改走 fetch_sql.py 直连(单张 65~140 秒)",
    442: "新用户首日行为交叉 —— 2026-12-01 改走 fetch_sql.py 直连;2026-12-11 下线(见本块末尾)",
    447: "四种模式入口三层 —— 2026-12-01 改走 fetch_sql.py 直连;2026-12-11 下线(见本块末尾)",
    385: "素材汇总漏斗 —— 改走 fetch_sql.py 直连(单张 65~140 秒)",
    # ↓ 2026-11-24 下线。两张卡的**源表在 11-02 同时停写**,之后 22 天一行没有:
    #   soulmap_energy_recall 最后写入 11-02 15:43(总 512 行)
    #   soulmap_user_media    最后写入 11-02 15:25(总 164 行)
    #   停写时刻落在能量系统那轮改动里(15:11 免费能量改 15、15:13 同设备防刷)。
    #   🛑 下线是因为「挂着只会让人把三周前的数读成现在」,**不代表停写这件事已经查清** ——
    #      还要问 liwen 是有意停的还是掉了;要恢复见 old/下线的卡/README.md 的四步。
    # ↓ 2026-11-24 下线。和 404 同类:**瓶颈是缺索引,SQL 改不动,等 DDL**。
    #   soulmap_chat_history(212 万行)**没有任何以 add_on 开头的索引**
    #   (现有:session_id / user_id / episode_id / (session_id,add_on) / (user_id,host_id,id)),
    #   所以 first_touch 即使只要 21 天也得扫满全表,整条 73.4 秒、超 Metabase 60 秒上限。
    #   11-24 试过把 day0 的两个关联子查询改成单次扫描 + 条件聚合:**等价(101 行逐行一致)
    #   但不提速**(冷启动 72.4s vs 73.4s)—— 瓶颈不在那两个子查询,已回退。
    #   ⇒ 留着只会每轮白跑一次 60 秒以上的重查询,页面还一直是「沿用旧值」。
    # ↓ 2026-11-26 下线。能量定价实验(D-594)的七张按 arm 分组的卡。
    #   实验 11-24 14:10 已整体停止(Javier 决定,理由是公平性不是数据),
    #   但**卡的取数窗口没有上界** —— 写的是「11-20 以后注册的人」。
    #   ⇒ A / B / out 三行冻在 11-24,`unassigned` 那行每天还涨 900+(11-26 已 1,881 人),
    #     和冻住的 A 722 / B 735 并排显示,很容易被读成「实验的第三组」。
    #   🛑 实验结论在文档里(台账 2026-11-26 + 口径 24.3x),不在这些卡上。
    #   🛑 看板 25 下线这七张后只剩 473 / 475 / 476 三张通用成本卡,SECTIONS 里
    #      ⑬ 区已改名「能量成本与毛利」。要恢复见 old/下线的卡/README.md 的四步。
    467: "能量定价实验_分组概况 —— 实验 11-24 停,卡没有取数上界,unassigned 每天还在涨",
    468: "能量定价实验_首购与再购 —— 同上",
    469: "能量定价实验_每新用户 14 天净收入 —— 同上;且 14 天队列凑不齐,已返回 0 行",
    470: "能量定价实验_分条数段的每条毛利 —— 同上",
    471: "能量定价实验_参与度与留存 —— 同上",
    472: "能量定价实验_对话长度分布 —— 同上",
    474: "能量定价实验_分国家每能量到手 —— 同上",
    # ↓ 🔴 2026-12-05 补登。这三张 **12-03 就下线了**(SECTIONS 已删、Lark 指标表已删行),
    #   但当时漏了「Metabase 上摘掉」这一步 ⇒ 它们仍挂在看板 24 上,
    #   `tools/refresh_cards_map.py` 照样把它们写进 cards_map.json,
    #   **fetch_sql.py 每轮直连库照抓**,抓回来没有 SECTION 接收,整份扔掉。
    #   实测一轮的白抓代价(12-05 17:49 那轮):印度软墙转化 101.6s + 退订时点 48.1s
    #   + 付款页 3.7s = **153.4 秒卡内时间**,按一天 12 轮算每天白跑约 31 分钟。
    #   12-05 已在 Metabase 上摘掉 dashcard 并 archived=true,cards_map.json 81 → 78。
    #   这里再登记一次是**防御性的**:万一有人把卡从归档区还原并挂回看板,
    #   至少 fetch_metabase.py 这一侧不会立刻又开始抓。
    433: "付款页成功率与真实失败 —— 2026-12-03 下线,12-05 已摘下看板 24 并归档",
    436: "退订时点分讲话前后 —— 2026-12-03 下线,12-05 已摘下看板 24 并归档",
    440: "印度软墙转化 —— 2026-12-03 下线,12-05 已摘下看板 24 并归档",
    # ↓ 2026-12-02 下线(用户决定)。两张卡的「那件事」都已经结束,不是性能问题。
    #   459 能量实验两臂对照:experiment_assignment_v1 里 energy_v1 **最后一次分组
    #     2026-11-16**,近 7 天 0 人 ⇒ 队列已冻结。但卡的队列写的是
    #     「energy_v1 且 create_time >= 2026-10-26」**没有上界**,而「开口 / ≥5 条」
    #     是全历史累计 ⇒ **数字还在慢慢往上爬**,读者会以为实验还在跑。
    #     🛑 和 11-26 下线能量定价七张卡是同一条理由(冻住的行和还在涨的行并排显示)。
    #   429 0.99 首月到期逐人结果:subscription_event_log 里 INTRO(=0.99 首购)
    #     **最后一笔 2026-11-10**,近 7 天 0 笔(同期 TRIAL 2 笔、NORMAL 5 笔)。
    #     卡的数据停在 11-17(= 最后一笔 + 7 天到期),150 行全是历史,**不会再有新行**。
    #   🛑 两张的结论都在文档里,不在卡上。要恢复见 old/下线的卡/README.md 的四步。
    # ↓ 2026-12-02 下线(用户决定)。**源表停写**,和 11-24 下线的两张同一类。
    #   `soulmap_silence_nudge_log` 最后写入 2026-11-23(全表 124,875 行,8-04 起)。
    #   逐日实测:11-18 70 · 11-19 70 · 11-20 89 · 11-21 105 · 11-22 97 · 11-23 57,
    #   **11-24 起一行都没有** —— 不是逐渐减少,是突然停。
    #   🛑 下线是因为「挂着会让人把 9 天前的数读成现在」,**不代表停写这件事已经查清** ——
    #      还要问服务端是有意关的还是掉了。要恢复见 old/下线的卡/README.md 的四步。
    439: "沉默提醒按档位与角色类型 —— 源表 soulmap_silence_nudge_log 自 2026-11-23 停止写入",
    # ↓ 2026-12-02 并卡(用户决定)。不是废弃:483 并进姊妹卡 482。
    #   两张卡的分母 12-02 统一成「当天进过 A 类聊天页」之后,只差粒度(对话 / 用户),
    #   改成 482 里的 `group_name` 一列两行即可 ⇒ 内容仍在线上。
    483: "A 类角色对话深度按用户 —— 已并进卡 482 的 group_name 分组,不再单独占一张卡",
    459: "能量实验两臂对照 —— energy_v1 最后分组 2026-11-16,队列冻结但卡没有取数上界,累计列还在涨",
    429: "0.99 首月到期逐人结果 —— INTRO 首购最后一笔 2026-11-10,数据停在 11-17,不会再有新行",
    437: "角色的参与深度回访 —— chat_history 缺 add_on 索引,73.4s 必定超时;等 DDL 后恢复",
    453: "付费流失召回 —— 源表 soulmap_energy_recall 自 2026-11-02 15:43 停止写入",
    426: "合照参考图在库量 —— 源表 soulmap_user_media 自 2026-11-02 15:25 停止写入",
    # ↓ 2026-10-21 下线(用户决定)。不是性能问题,是这两张本身已经没用了。
    344: "Module_locked tab tap —— 锁定 Tab 点击率,数据停在 10-17,且不服务「聊深·回来·不退订」",
    # ↓ 2026-11-19 下线(用户决定的一轮瘦身)。看板从 14 区 91 卡压到 13 区 78 卡。
    #   🛑 **这 13 张已于同日在 Metabase 归档**(archived=true),不再出现在看板 18 / 24 上
    #      ⇒ fetch 拿 dashcards 时根本看不到它们,下面这些条目已是冗余,留着只为记原因。
    #      想恢复:先在 Metabase 的归档区还原这张卡并挂回看板,再在 render_dashboard.py 的
    #      SECTIONS 里加回那一行,最后从这里删掉对应条目 —— 三步缺一张卡就显示不出来。
    #   附录区 9 张(原本就是 10-21 按「不服务聊深 / 回来 / 不退订」挪进附录的那批):
    445: "搜索零结果×词长 —— 记的是旧搜索的毛病(打得越完整越找不到),语义搜索上线后使命已完成",
    446: "搜索结果相关性 —— 只有 12 行,搜索三张里保留了「使用与结果质量」那张(带渗透率分母)",
    331: "Growth_Deep New Users —— 仍用「≥5 轮」口径,与其余卡按句数的口径对不上",
    380: "Discover_character by tile —— 角色卡漏斗分场景,做界面时才用",
    362: "Discover_click destination —— 点击去向,同上,且只有 2 条线",
    391: "Discover_preference distribution —— 用户偏好分布,做界面时才用",
    350: "Chat_turns distribution —— 均值/中位数类,被长尾带偏,无决策用途",
    355: "Chat_msg length —— 同上;且它是全看板最慢的一张(近 30 天 29.7 万行,单张 14 秒)",
    348: "Activation_AI first latency —— 同上,中位数类",
    #   历史队列整区 4 张(⑭ 区已删):
    411: "邀请_邀请人侧 —— 旧邀请链路,11-13 新链路上线后数据源停更",
    413: "邀请_奖励发放 —— 同上,全表只剩 4 行",
    409: "付费墙实验_试用付费取消 by 国家 —— 10-15 起免费试用被 0.99 替代,试用模式已废",
    410: "付费墙实验_试用付费取消 by 素材 —— 同上",
    370: "Chat_engaged user focus —— 投入用户数,purpose 字段来自**旧版 onboarding 表单**,已废",
    # ↓ 2026-11-20 下线(用户决定)。paywall_placement_v1 实验 11-17 14:45:56 结束,
    #   所有人统一走 C 臂,此后不再有分臂。这张是**实验数据本身的质量卡**
    #   (「回写率低的版本,它的分臂结果就不可信」),而它要服务的那几张分臂卡
    #   早就摘完了(404/409/410 都在上面)⇒ 没有服务对象了。
    407: "付费墙实验_分臂回写率(数据质量) —— 实验 11-17 结束,它要护的分臂卡已全部下线",
    # ↓ 2026-12-11 下线(用户决定)。四张卡的共同点:**每两小时重算一遍,但两小时内结论不会变**。
    #   合计约 2,800 秒卡内时间,是整轮撞 2,400 秒上限的主要来源;其中 414 单张就占关键路径六成。
    #   🛑 下线的理由是刷新频率和信息增量不匹配,**不是口径错了**。
    #      SQL 收在 soulmap_dashboard/old/下线的卡/,要恢复见该目录 README 的六步。
    414: "语音随机分桶对照 —— EXPLAIN 显示 <derived5> 扫 96 亿行(metrics 里 20 个标量子查询,MySQL 不物化 CTE,每个子查询重算整条链路);该实验 12-11 查证仍在分臂,但每天只有个位数新用户,两小时的增量读不出(实验名见 SQL 卡头)",
    447: "四种模式入口三层(Super Power 入口三层漏斗) —— 窗口下界写死 2026-10-23 且无上界,到 12-11 已 49 天且每天变长,13:15 那轮 53 行耗时 1,177.9 秒、全看板最慢。源 host.firebase_event 的 sp_step,叠 PARTITION BY app_version 的 7 天滚动窗",
    378: "推送权限与注册 —— 按 app_version 分组,版本不会两小时一换;它要回答的问题已量化(授权=0 却拿到 token 的设备占有 token 总数 64%),结论记在 SQL 卡头",
}

# 看板 24 的卡名是中文,safe_metric_id 转出来没法用。这里显式给 key。
# 🛑 改 key 要同步改 render_dashboard.py 的 SECTIONS,否则那张卡会静默不显示。
KEY_OVERRIDE = {
    # 🔴 2026-12-10 建卡当天漏登,补上。漏登的后果:fetch 不会去抓它,
    #    raw_metrics.json 里没有这个 key,页面上那张卡一直是空的,而且不报错。
    488: "newuser_pay_within_7d",
    492: "retention_push_permission_new_device",  # 2026-12-22 新建:新装设备通知授权,软提示和系统弹窗两层
    494: "revenue_repeat_within_72h",       # 2026-12-23 新建:首购后 72 小时复购,一行一个首购日
    495: "energy_refill_followup_24h",      # 2026-12-23 新建:补给到账后 24 小时的消耗和归零,一行一个到账日
    491: "ad_newuser_pay_48h",              # 2026-12-22 新建:广告新用户 48 小时付费,按广告组分行,带赢家 / 实验分组和花费
    # 🔴 2026-12-11 建卡当天漏登,当轮测试就报了出来(test_every_card_registered_in_key_override)。
    #    和 488 同一个错。key 是中文卡名,与 cards_map.json 逐字相同。
    489: "渠道分开漏斗",
    417: "snapshot_country_depth",      418: "snapshot_voice_text_share",
    420: "intro_by_client_version",     421: "intro_by_country",
    422: "intro_rollout_coverage",
    409: "paywall_tpc_by_country",   # 406 试用结局分臂 2026-11-04 归档(A/B/C 自 10-05 起只剩 C)
    410: "paywall_tpc_by_creative",     404: "paywall_arm_funnel",
    407: "paywall_writeback_by_version", 403: "paywall_free_quota_line",
    402: "paywall_arm_split_hourly",    408: "paywall_retention_by_arm",
    424: "quota_wall_blocked_next",
    411: "invite_inviter_side",         412: "invite_invitee_side",
    413: "invite_reward_grants",        419: "invite_redeem_by_source",
    423: "invite_bonus_30msg",
    466: "invite_funnel_guards",      # 2026-11-17 新建;新链路(11-13 起)六步漏斗 + 四项防刷

    # 🔴 2026-11-19 把**当前在用的 88 张卡**全部显式登记。
    #    原因:key 本来是从卡名算的(safe_metric_id),一改卡名 key 就变、SECTIONS 立刻对不上。
    #    这次要把 Metabase 卡名统一成看板上的中文名,所以先在这里把 card_id → key 钉死,
    #    之后改卡名随便改,管线只认 card_id。
    #    🛑 新增卡时**必须**在这里加一行,不能再依赖卡名自动算。
    324: "growth_dau",                    # 日活跃用户数
    325: "retention_d1",                  # 留存 D1(设备)
    326: "growth_new_user",               # 新用户数
    327: "retention_d7",                  # 留存 D7
    328: "retention_d3",                  # 留存 D3
    349: "chat_daily_msgs_per_user",      # 当天人均消息数
    351: "chat_session_duration",         # 对话时长
    363: "discover_click_position_distribution",# 点击位次分布
    368: "activation_funnel_by_adgroup",  # 激活漏斗分广告组
    369: "activation_guardrail_funnel",   # 护栏漏斗分版本
    373: "chat_engaged_new_user_rate",    # 新用户投入率
    374: "retention_d1_effective",        # 有效留存 D1(账号)
    375: "growth_version_adoption",       # 版本覆盖率
    376: "growth_adgroup_d0_comparison",  # 广告组首日对照
    487: "growth_type_a_ad_d0_talk",      # A 类广告首日开口
    485: "growth_meta_ad_cost_daily",     # Meta 广告花费
    377: "discover_character_coverage",   # 角色覆盖
    378: "retention_push_funnel",         # 推送权限与注册
    379: "retention_push_delivery",       # 推送发送与送达
    381: "discover_character_leaderboard",# 角色表现榜
    382: "discover_character_daily_ctr",  # 每日角色 CTR
    385: "growth_meta_funnel_by_creative",# 素材汇总漏斗
    386: "growth_meta_daily_qcd_by_creative",# 装机日素材漏斗
    387: "discover_character_qcd_and_retention",# 角色 QCD 与回访
    388: "capability_funnel_daily_health",# 能力链路日度健康
    392: "capability_funnel_by_capability",# 各能力可读性
    393: "discover_search_usage",         # 搜索使用与结果质量
    395: "monetize_payment_funnel_daily", # 付费漏斗
    397: "chat_character_type_ab_funnel", # 角色类型 A/B 漏斗
    482: "host_a_latency_and_depth",       # 2026-12-01 新建;A 类首字延迟 + 对话深度(按对话)
    483: "host_a_depth_per_user",          # 2026-12-01 新建;A 类对话深度(按用户)
    399: "monetize_payment_funnel_by_country",# 付费漏斗分国家
    400: "monetize_full_funnel_by_version",# 全链路付费漏斗分版本
    # 2026-11-18 新建:Metabase 看板 **25**(能量定价实验)。这十张**不进主看板** ——
    # 它们由 render_energy_ab.py 渲染成单独的一页 site/energy-ab.html,
    # 抓数也走单独一轮(`--dashboard-ids 25 --out raw_energy_ab.json`),和 18/24 完全隔离。
    # 🛑 混进主看板的 raw_metrics.json 会让页头「今天变化最大的 5 个数」把实验卡也算进去。
    # 2026-11-23 新建。数据源 soulmap_energy_order(服务端 11-16 上线),此前没有卡用它。
    477: "checkout_chain_server",      # 结账链路(服务端):一天一行 × 弹窗实验臂
    478: "checkout_by_tier",           # 结账档位对比:整段 × 档位
    # 2026-12-02 新建。出处《产品玩法》§15.5 激励视频,此前看板零覆盖。
    484: "energy_ad_reward_chain",   # 激励视频到账链路:看完 → 回调 → 到账
    467: "energy_ab_arms",             468: "energy_ab_purchase",
    469: "energy_ab_net_revenue",      470: "energy_ab_margin_band",
    471: "energy_ab_engagement",       472: "energy_ab_conversation_length",
    473: "energy_voice_per_charge",    474: "energy_ab_country",
    475: "energy_company_margin",      476: "energy_top_spenders",
    # 2026-12-07 新建。W52 北极星:净利润 = 到手收入 − 服务成本 − 广告费,A/B 分开。
    486: "energy_net_profit_weekly",
    414: "voice_arm_comparison",        415: "voice_latency_miss",
    416: "voice_playback_reasons",
    425: "paywall_triggers_side_by_side",   # 2026-10-20 新建
    426: "risk_ref_photo_uploads",          # 2026-10-20 新建
    427: "attribution_adjust_recon",        # 2026-10-20 新建
    428: "sp_memories_usage",               # 2026-10-20 新建
    429: "intro_expiry_per_user",           # 2026-10-21 新建
    430: "revenue_first_time_payers",       # 2026-10-21 新建
    431: "revenue_renewals",                # 2026-10-21 新建
    432: "retention_d1_drop_diagnosis",     # 2026-10-22 新建
    433: "billing_sheet_success",           # 2026-10-22 新建
    434: "india_intro_and_return",          # 2026-10-22 新建;🛑 10-27 已从看板 24 摘牌(保留剔除版 435),key 留着是为了加回时不用再查
    435: "india_intro_and_return_excl",     # 2026-10-22 新建(与 434 成对)
    436: "churn_before_after_speaking",     # 2026-10-22 新建
    437: "host_three_metrics",              # 2026-10-22 新建
    438: "price_by_market",                  # 2026-10-22 新建(需求 ① 分市场实收价)
    439: "silence_nudge_by_tier",            # 2026-10-22 新建(需求 ② 沉默提醒按档位)
    440: "india_soft_wall",                  # 2026-10-22 新建(需求 ④ 软墙转化)
    441: "churn_winback",                    # 2026-10-22 新建(需求 ⑤ 退订与挽回)
    442: "activation_first_day_crosstab",     # 2026-10-26 新建(WW46 D-456 新用户第一天)
    443: "channel_start_success",             # 2026-10-27 新建(需求 ① AN 渠道启动)
    444: "energy_waterfall",                  # 2026-10-27 新建(需求 ② 能量系统,壳)
    445: "search_zero_result_by_length",      # 2026-10-27 新建(需求 ③ 搜索零结果×词长)
    446: "search_result_relevance",           # 2026-10-27 新建(需求 ③ 配套,结果相关性)
    447: "power_modes_entry_funnel",          # 2026-10-27 新建(需求 ④ 四种模式入口三层)
    448: "foryou_community_share",            # 2026-10-27 新建(需求 ⑤ For You 社区角色占比)
    # 2026-10-28 新建两张,出处:埋点需求(TO-Chris-埋点需求-全链路追踪-20261028)§7 对话质量。
    #   §7 七条里标「System A」的,有四条库里直接能算 —— 隐私泄漏 / 兜底与空回复 /
    #   阿语模板残留落在 449,语言错配落在 450。
    #   🛑 拆两张不是为了多一张卡:**两张的分母不是同一个**(449 是 host 回复条数,
    #      450 是「用户问—host 答」的配对数),口径清单 ⑥ 规定分母不同必须拆卡。
    #   🛑 两张卡的**剔除规则完全一致**(开场白 / 主动问候 / CityPLX / 四个测试号),
    #      改一张必须同步改另一张,否则两卡的数会悄悄不可比。
    449: "chat_quality_daily_alerts",         # 2026-10-28 新建(埋点需求 §7 隐私/兜底/阿语)
    450: "chat_quality_lang_mismatch",        # 2026-10-28 新建(埋点需求 §7 语言错配)
    # 2026-10-29 新建四张,出处:埋点需求 §3「能量从哪来、花到哪」+ 产品玩法 §15。
    #   能量系统 2026-10-28 14:32:20 上线,此前九张 soulmap_energy_* 表除影子计费外全是 0 行。
    #   🛑 四张共用同一套剔除:CityPLX + **9 个测试 / 沙盒号**(2026-11-02 统一,见下)。
    #   🛑 451 的 chat_msgs_equiv 按**当时**的聊天单价折算(2 → 4 → 1 三段),
    #      🔴 2026-11-02:第三段已于 **10-30 18:43** 切换并补进 SQL。补之前切换后的
    #      聊天流水仍按 4 折算,条数被低估到四分之一(11-01 显示 1,704.5,真值 6,818)。
    451: "energy_daily_in_out",               # 2026-11-04 重做成一行一天(原「能量流水」)
    452: "energy_daily_grants",               # 2026-11-04 重做成一行一天(原「钱包三层」的流量那半)
    460: "energy_wallet_snapshot",            # 2026-11-04 新建(原「钱包三层」的存量那半,3 行)
    453: "energy_winback_list",               # 2026-10-29 新建(倡议书 §四 付费流失召回)
    454: "energy_free_voice_trial",           # 2026-10-29 新建(产品玩法 §15.5 免费语音体验)
    # 🔴 2026-11-02:内部测试 / 沙盒号名单统一为 9 个 —— 62412 / 72048 / 72382 / 72462 / 74640
    #    (184)+ 74377 / 74592 / 71693 / 71826(康 247 自报的商店沙盒号)。
    #    后两个在 subscription_event_log 里全是 SANDBOX,收入卡本来就排掉了;
    #    但在 soulmap_interaction_event 里有数(含 8 次 paywall_shown),读那张表的卡必须显式剔。
    455: "ad_register_to_paywall",            # 2026-11-02 新建(WW47 团队包 T12 广告/host 主指标)
    # 🔴 2026-11-04 新建四张,对照《产品玩法》§15 逐条补的缺口:
    456: "energy_legacy_migration",          # §15.7 老订阅迁移(11-05 起切,无限 → 每月 950)
    457: "revenue_daily_by_type",           # 每天付费四类拆分(与现用表逐日逐格对齐)
    458: "energy_ladder_progression",        # §15.4 ② 聊天内阶梯优惠 L1→L5 的推进
    459: "energy_arm_comparison",            # §15.6/§十一 energy_v1 两臂,此前没卡在比
    # 🔴 2026-11-12 新建(需求文档 §4.4 团队包看板 5):
    461: "legacy_unlimited_status",         # 老的不限量订阅:还在不在卖 / 过渡月开没开 / 服务成本
    462: "energy_repeat_and_monthly",       # §4.5 复购次序 / 月卡占比 / 月卡到手后逐日消耗
    # 🔴 2026-11-13 新建三张:
    463: "attribution_ad_source_coverage",  # §4.3 归因覆盖率,设备口径 + D-565 账号口径对照
    464: "acceptance_ad_host_landing",      # WW48 待办 1:广告用户第一条消息有没有发给广告里那个角色
    465: "acceptance_power_charges",        # WW48 待办 8:Super Power 三档扣费上没上
    # 🔴 2026-11-26 新建两张:接替随实验下线的 470 / 474,去掉 arm 维度
    479: "energy_margin_band",             # 分条数段的每条毛利(14 天窗口,只看窗口内注册的人)
    480: "energy_per_energy_country",
    481: "energy_start_arm",
    # 🔴 2026-12-17 新建:4.0.1 起的新手流程漏斗(埋点 first_run_step)
    490: "first_run_funnel",              # 新手流程漏斗      # 分国家每能量到手(14 天窗口,全部活跃用户)
    # 🔴 2026-12-23 新建:iOS 投放监控
    493: "ios_install_and_attribution",   # iOS 装机与归因
}

HERE = Path(__file__).resolve().parent


def _req(path, method="GET", data=None, tok=None, timeout=180):
    hdr = {"Content-Type": "application/json"}
    if tok:
        hdr["X-Metabase-Session"] = tok
    req = U.Request(BASE_URL + path, method=method, headers=hdr,
                    data=json.dumps(data).encode() if data is not None else None)
    with U.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _req_retry(path, method="GET", data=None, tok=None,
               timeout=90, max_retries=3, backoff=2.0, label=""):
    """给启动阶段(登录/取看板)用的带重试请求。

    2026-09-16 新增。原来这两步是 timeout=30 且无重试,Metabase 一忙就整条挂掉 ——
    实测一次 `/api/session` 读超时就让整个 run 死在第一步,卡片那边的 4 次重试根本没机会跑。
    `/api/health` 不碰应用库所以秒回,但登录要查用户表 + bcrypt + 写 session,
    Metabase 被并发查询压住时这一步会明显变慢。放宽到 90 秒并退避重试 3 次。

    4xx 直接抛(凭据错/看板不存在,重试无意义),5xx 与超时才退避。
    """
    for attempt in range(max_retries + 1):
        try:
            return _req(path, method, data, tok, timeout=timeout)
        except E.HTTPError as ex:
            if 500 <= ex.code < 600 and attempt < max_retries:
                s = backoff ** attempt
                print(f"   ⏳ {label} retry {attempt+1}/{max_retries} (server {ex.code}) sleep={s:.1f}s")
                time.sleep(s); continue
            raise
        except Exception as ex:
            if attempt < max_retries:
                s = backoff ** attempt
                print(f"   ⏳ {label} retry {attempt+1}/{max_retries} ({type(ex).__name__}) sleep={s:.1f}s")
                time.sleep(s); continue
            raise


def login() -> str:
    if not USERNAME or not PASSWORD:
        raise SystemExit("缺少 Metabase 凭据:请设 METABASE_USER / METABASE_PASSWORD 环境变量(线上放 secrets)")
    tok = _req_retry("/api/session", "POST",
                     {"username": USERNAME, "password": PASSWORD},
                     timeout=90, label="login")["id"]
    print(f"✅ login OK ({tok[:8]}…)")
    return tok


def get_dashboard_cards(tok: str, dashboard_id: int):
    d = _req_retry(f"/api/dashboard/{dashboard_id}", tok=tok,
                   timeout=90, label="dashboard")
    name = str(d.get("name") or f"dashboard_{dashboard_id}")
    cards = []
    for dc in (d.get("dashcards") or []):
        cid = dc.get("card_id")
        cname = (dc.get("card") or {}).get("name")
        if cid and cname:
            cards.append({"card_id": cid, "card_name": cname})
    print(f"✅ dashboard {dashboard_id} ({name}) 含 {len(cards)} 卡")
    return name, cards


def safe_metric_id(name: str, card_id: int | None = None) -> str:
    """卡名 → metric_id。KEY_OVERRIDE 里有就用它(24 的中文卡名靠这个)。"""
    if card_id is not None and card_id in KEY_OVERRIDE:
        return KEY_OVERRIDE[card_id]
    return (str(name).strip().lower()
            .replace(" ", "_").replace("-", "_").replace("/", "_"))


# 🔴 2026-11-03:单卡**总墙上时间**上限。
#    起因:11-03 这一轮抓数里有 4 张卡各自卡了约 **4,228 秒**(70 分钟),
#    把本来 12 分钟的 run 拖成 79 分钟还没跑完第一轮。
#    根因:`urlopen(timeout=)` 是**每次 socket 读**的超时,不是整个请求的总时长 ——
#    Metabase 慢慢往外吐字节时,每次 read 都没超过 180 秒,所以 180 秒的超时**永远不触发**,
#    4 次重试叠起来就是一小时。网关自己 60 秒就该 504,能活过 60 秒的都是这种涓流响应。
#    ⇒ 这里加一个真正的墙上时钟闸门:单张卡(含所有重试)最多 CARD_DEADLINE 秒,到点就跳过。
#    合管线兜底原则:一张卡坏掉只能少一张卡,不能拖垮整条产出。
CARD_DEADLINE = 240


def run_card_with_retry(tok: str, card_id: int, timeout=90, max_retries=4, backoff=1.6):
    """POST /api/card/{id}/query/json,带指数退避重试(治连接抖动/5xx)。

    🔴 2026-11-03:每次尝试都丢进一个一次性线程里跑,用 `future.result(timeout=…)`
    做硬墙上时钟超时 —— 见 CARD_DEADLINE 的说明,socket 超时治不了涓流响应。
    线程 shutdown(wait=False),不等它自己结束,进程退出时一起收。
    """
    path = f"/api/card/{card_id}/query/json"
    t_start = time.time()
    for attempt in range(max_retries + 1):
        left = CARD_DEADLINE - (time.time() - t_start)
        if left <= 5:
            print(f"   ⏱ card={card_id} 超过单卡总时限 {CARD_DEADLINE}s,跳过")
            return None
        try:
            _ex1 = ThreadPoolExecutor(max_workers=1)
            try:
                _fut = _ex1.submit(_req, path, "POST", {}, tok, min(timeout, left))
                rows = _fut.result(timeout=left)
            finally:
                _ex1.shutdown(wait=False)
            # 🛑 2026-10-21:必须检查类型。Metabase 查询出错时会返回 **HTTP 200 + 一个错误
            #    对象(dict)**,不是行数组 —— 例如 {"status":"failed","error":"..."}。
            #    原来直接 return,这种响应会被当成抓取成功存进 raw_metrics.json,
            #    到了 render 那边 `rows[0]` 就抛 KeyError: 0,卡片显示成「渲染失败」,
            #    而且页头的「缺 N」还数不到它(因为 fetch 认为成功了)。
            #    实测 10-21:425 四道墙并排就是这么坏的 —— SQL 本身 0.3 秒跑通。
            if not isinstance(rows, list):
                msg = ""
                if isinstance(rows, dict):
                    msg = str(rows.get("error") or rows.get("message") or rows)[:160]
                print(f"   ⚠️ card={card_id} 返回的不是行数组({type(rows).__name__}): {msg}")
                raise ValueError("not a row list")
            return rows
        except E.HTTPError as ex:
            if 500 <= ex.code < 600 and attempt < max_retries:
                s = backoff ** attempt
                print(f"   ⏳ retry {attempt+1}/{max_retries} (server {ex.code}) sleep={s:.1f}s")
                time.sleep(s); continue
            # 🛑 2026-11-20:原来直接把响应体前 200 字符抄进日志。Metabase / Nginx 超时
            #    返回的是**整页 HTML**,那 200 字符全是 <html><head>…,一点信息都没有,
            #    却把日志撑大 —— 实测 1,381 行里 588 行是这种噪音(43%)。
            #    ⇒ JSON 错误体才记正文(那是 Metabase 自己说的原因),HTML 只记长度。
            body = ex.read().decode('utf-8', 'replace').strip()
            detail = (f"(HTML 错误页 {len(body)} 字节,多半是网关超时)"
                      if body[:1] in ('<',) else body[:200])
            print(f"   ❌ HTTP {ex.code} card={card_id}: {detail}")
            return None
        except Exception as ex:
            if attempt < max_retries:
                s = backoff ** attempt
                print(f"   ⏳ retry {attempt+1}/{max_retries} ({type(ex).__name__}) sleep={s:.1f}s")
                time.sleep(s); continue
            print(f"   ❌ {type(ex).__name__} card={card_id}: {ex}")
            return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dashboard-ids", default=",".join(map(str, DASHBOARD_IDS)),
                    help="逗号分隔,如 18,24。重叠的卡按 card_id 去重")
    ap.add_argument("--out", default=str(HERE / "raw_metrics.json"))
    ap.add_argument("--run-date", default=date.today().isoformat())
    ap.add_argument("--limit", type=int, default=0, help="只抓前 N 张卡(冒烟测试)")
    ap.add_argument("--rounds", type=int, default=3, help="多轮重试,每轮把没抓到的再试一遍")
    ap.add_argument("--gap", type=int, default=15, help="轮间隔秒数")
    ap.add_argument("--workers", type=int, default=4, help="并发抓取的线程数(卡与卡互相独立)")
    args = ap.parse_args()

    tok = login()
    dash_ids = [int(x) for x in str(args.dashboard_ids).split(",") if x.strip()]
    cards, seen = [], set()
    for did in dash_ids:
        _, cs = get_dashboard_cards(tok, did)
        dup = 0
        for c in cs:
            if c["card_id"] in SKIP_CARDS:
                continue
            if c["card_id"] in seen:      # 两个看板共用的卡只抓一次
                dup += 1; continue
            seen.add(c["card_id"]); cards.append(c)
        if dup:
            print(f"   ↳ 其中 {dup} 张与前面的看板重复,已去重")
    print(f"📋 合计待抓 {len(cards)} 张卡(看板 {dash_ids},已跳过 {len(SKIP_CARDS)} 张不渲染的)")
    if args.limit:
        cards = cards[:args.limit]
        print(f"⚠️ --limit {args.limit}:只抓前 {len(cards)} 张")

    # 多轮制:每轮把还没抓到的卡再试一遍,轮间隔一会儿,去碰 RDS 空档(仿 kix"多试几次就成")
    # ⚡ 轮内并发:卡与卡互相独立,串行时墙上时间 = 所有卡耗时之和,其中几张必超时的卡
    #    每轮都要各自空等 60 秒(nginx 网关线)。改成线程池后 ≈ 最慢那张的耗时。
    metrics = {}
    lock = threading.Lock()
    todo = [(c["card_id"], c["card_name"], safe_metric_id(c["card_name"], c["card_id"]))
            for c in cards]

    # 每张卡耗时多少、第几轮才抓到 —— 写进 _meta,再由 log_run.py 落进 logs/runs.jsonl。
    # 没有这个就答不了「这张卡是从哪天开始变慢的」,只能从 Actions 日志里人工拼。
    timings, rounds_taken = {}, {}
    cur_round = [0]

    def fetch_one(item):
        cid, cname, mid = item
        t0 = time.time()
        rows = run_card_with_retry(tok, cid, max_retries=0)   # 每轮 1 次,靠多轮磨
        dt = time.time() - t0
        with lock:
            timings[cname] = round(dt, 1)
        if rows is None:
            print(f"  ✗ {cname}(留待下轮) {dt:.0f}s", flush=True)
            return item
        with lock:
            metrics[mid] = rows
            rounds_taken[cname] = cur_round[0]
        print(f"  ✓ {cname} -> {mid}  {len(rows)}行 {dt:.0f}s", flush=True)
        return None

    t_all = time.time()
    round_seconds = []
    for rd in range(1, args.rounds + 1):
        cur_round[0] = rd
        # 并发递减:第1轮拼吞吐(4),后面几轮只剩硬骨头,降并发让每张卡拿到完整带宽。
        # 实测第3轮 7 张卡开 4 并发时互相拖累、6 张全超时;单跑 41–46 秒的卡本来能过。
        workers = max(1, min(args.workers // (2 ** (rd - 1)), len(todo)))
        print(f"\n===== 第 {rd}/{args.rounds} 轮 · 待抓 {len(todo)} 卡 · 并发 {workers} =====", flush=True)
        t_round = time.time()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            still = [x for x in pool.map(fetch_one, todo) if x is not None]
        round_seconds.append(round(time.time() - t_round, 1))
        print(f"  本轮用时 {time.time()-t_round:.0f}s", flush=True)
        todo = still
        if not todo:
            print("全部抓到 ✅"); break
        if rd < args.rounds:
            print(f"  本轮还差 {len(todo)} 卡,歇 {args.gap}s 再来…"); time.sleep(args.gap)
    failed = [cname for _, cname, _ in todo]

    out = {
        "_meta": {"run_date": args.run_date, "dashboard_ids": dash_ids,
                  "source": BASE_URL, "n_cards": len(metrics), "failed": failed,
                  "n_asked": len(cards),
                  "seconds": round(time.time() - t_all, 1),
                  "round_seconds": round_seconds,
                  "timings": timings,              # 卡名 → 本轮最后一次的耗时(秒)
                  "rounds_taken": rounds_taken},   # 卡名 → 第几轮才抓到
        "metrics": metrics,
    }
    outp = Path(args.out)
    outp.write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\n✅ 写出 {outp}  ({len(metrics)} 卡" + (f", {len(failed)} 失败: {failed}" if failed else "") + ")")
    # 部分卡失败也算成功:有数据就渲染上线,别因为一两张 504 卡住整条流水线
    return 0 if metrics else 1


if __name__ == "__main__":
    raise SystemExit(main())
