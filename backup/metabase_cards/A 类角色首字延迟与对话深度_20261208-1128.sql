-- ── 2026-12-02 之三:整卡改服务端口径 ──────────────────────────────────────
--   需求文档:Hannah《给数据同学-A类首字延迟与对话深度表-服务端口径-v3-20261202》。
--   **当天第三版**,前两版都已作废,沿革见文件末尾。
--
--   【为什么又改】埋点口径(同日之二那版)和「角色类型 A/B 漏斗」分毫不差,
--   但继承了它最大的毛病:**埋点最多延迟两天**,最后一天分母为 0、比率不可读。
--   ⇒ 改成全部走服务端,**数据实时**。代价是和漏斗不再分毫不差(差 0~3 台设备,
--     个别天更多,见下面「和漏斗的差异」)。这个取舍是需求方定的。
--
--   【口径逐条照需求文档实现,五处为适配看板做了调整】
--   | # | 文档写法 | 本卡 | 为什么 |
--   |---|---|---|---|
--   | 1 | `{D}`/`{ID_LO}`/`{ID_HI}` 三个参数,一次一天 | `created_at >= CURDATE() - INTERVAL 30 DAY`,一条静态 SQL 出 30 天 | 看板的卡塞不了参数,也没地方跑二分 |
--   | 2 | `wall`/`paid` 用 `EXISTS` 相关子查询 | 先按日聚合成集合再 join | 单天没问题,30 天 × 上千设备会退化 |
--   | 3 | A 类只判 `character_type='realistic'` | 补 `AND enabled=1` | 实测 792 张 realistic 里 2 张是停用的 |
--   | 4 | 比率输出 0~1 | 输出百分数、一位小数 | 和看板其它卡的 `pct1` 对齐 |
--   | 5 | 另出 `ge6` 只为核对 | 保留在 SQL 里,**不渲染** | 照文档说的 |
--
--   🛑 **第 1 条顺带纠正文档第二节的一个说法。** 文档写「按主键二分,找到
--      `occurred_at >= {D}-1 16:00 UTC` 的第一个 id」。**`occurred_at` 是设备时钟,
--      不是服务器时间** —— 实测近 14 天 92.8 万行里,超前 >1 分钟的 764 行、
--      落后 >1 天的 679 行,最大值是 **2026-12-07**(未来五天)。
--      ⇒ 「找 occurred_at 的 id 边界」这个说法不成立。
--      ⇒ 但**结论是对的**:`id` 范围实际筛的是插入顺序,等价于按 `created_at` 分天,
--        而那正是正确做法。本卡直接用 `created_at`,实测 10.5 秒,
--        比光算 id 边界的 22.3 秒还快。
--      🛑 **以后不要把这里"优化"成 `occurred_at`**,那会按设备时钟分天。
--
--   【和需求文档对数】分母和首字延迟**完全一致**:
--     日期    分组          进过聊天页 文档/本卡   首字p50 文档/本卡
--     11-29  A_仅真实            33 / 33          3.28 / 3.28
--     11-29  AB_两类都进过        44 / 44          2.79 / 2.79
--     11-30  A_仅真实            29 / 29
--     11-30  AB_两类都进过        38 / 38
--   ⚠️ `≥6句`/`≥20句` 比文档大 1~2,**不是实现不一致** —— 句数是终身累计到计算时,
--      文档是当天早些时候跑的,之后那批人又聊了。见下面 🛑 二。
--
-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║ 🛑 用这张卡之前必须知道的四件事                                            ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--
--   🔴 **一、和「角色类型 A/B 漏斗」不再分毫不差。** 两边判「进过聊天页」的数据源不同:
--      漏斗用埋点 `chat_entry_shown`,本卡用服务端 `screen_view`。
--      需求文档第四节实测大多数格子差 0~3 台设备,**但 11-30 的 A_仅真实 差 17%**
--      (漏斗 35 / 本卡 29),而同一天 AB 组反而多 2 台(36 / 38)——
--      形态像是**有几台设备被分到了另一组**(服务端看到它也进过 B 类,埋点没看到),
--      不是随机误差。🛑 **要拿两张卡对数,先看这个。**
--
--   🔴 **二、历史行会随时间往上走。** 句数是**终身累计到计算时**,只增不减 ——
--      同一个 11-30 的行,需求文档跑出来 `≥6句` 是 20,几小时后再跑是 21。
--      ⇒ **不能拿旧截图和今天的数对**;「这个月比上个月好」可能只是时间过去了。
--      ⇒ 要验两张卡等价,必须**同一时刻**各跑一次。
--      🛑 这条是从漏斗那套算法继承来的,不是本次改口径引入的。
--
--   🔴 **三、这张卡答不了「当天聊了多深」。** 深度各档读作
--      「今天来的人里有多少是**曾经**聊到 N 句的」,不是「今天聊了多少」。
--      要看当天深度得另起口径。**只有首字延迟那两列是当天的。**
--
--   🔴 **四、历史只到 2026-10-27。** `screen_view` 实测 10-27 起才有
--      (10-27 ~ 12-02 共 294,645 行)。30 天窗口现在刚好够,**再往前看不到**。
--
-- 【展示形式】**表格**,一天两行(A_仅真实 / AB_两类都进过)。四个理由:
--   ① 23 列,图放不下;
--   ② 首字延迟的分母是**当天 A 类回复条数**、深度各档的分母是**当天进过聊天页的设备数**、
--      撞墙和付费的分母也是后者 —— 三组列的底不一样,必须摆在同一行才看得出;
--   ③ 每天每组分母只有 16~45 台设备,画成折线会让人读出不存在的差异;
--   ④ 两组要并排比,折线会把分组藏起来。
--   🛑 不要改成折线 —— 叠加上面「历史行会变」那一条,折线会把「过去的点在往上移」
--      画成一条漂亮的上升趋势。
--
-- ═══ ✅ 已核过的前提 ═══
--   ① A 类判据:`character_type='realistic' AND enabled=1`。实测 792 张 realistic
--      全是 `ai_companion` + `approved`,其中 2 张 `enabled=0`。
--      用户自建角色是 `fictional`(算 B)、`ai_expert` 的 `character_type` 为空(算 U),
--      都进不来 ⇒ **这张卡不需要再写 `host_type` / `review_status`**。
--   ② 判「进过聊天页」用 `screen_view` + `payload.screen='__root_host_chat'`,
--      **不用聊天记录** —— 角色主动发的问候也会留下记录,用户没打开也会被算进去。
--   ③ 时区逐表不同,已在 SQL 里分别处理:
--      `subscription_event_log.event_at` 是 **UTC**(已 CONVERT_TZ);
--      `chat_history.add_on` / `energy_txn.created_at` / `energy_order.created_at`
--      / `interaction_event.created_at` 都是 **新加坡时间**。
--   ④ 排序规则:`soulmap_interaction_event` 是 `utf8mb4_0900_ai_ci`,其余表是
--      `utf8mb4_unicode_ci`,直接关联报 1267,SQL 里已显式 `COLLATE`。
--   ⑤ 🛑 **不剔测试号 / CityPLX** —— 漏斗也没剔,保持两张卡可比(需求文档同此)。
--
-- ═══ 🛑 口径 ═══
--   ① 分母 = 当天打开过角色聊天页的**设备**(`user_stable_device` 映射,
--      没有稳定设备号的按用户算)。同一台设备当天只进一组:
--      同时打开过 A 和 B → `AB_两类都进过`;只打开过 A → `A_仅真实`。
--      🛑 **要和漏斗的 A 类总量对,得把两组相加**,只看 `A_仅真实` 是一半。
--      🛑 跨天不要把分母相加当人数:同一台设备每天来都算一次。
--   ② 深度分子 = 这台设备上的用户发给**任意角色卡**(`host_id` 以 `original:` 开头)
--      的 `role='user'` 消息条数,**终身累计到计算时**。
--   ③ `回复数` / `首字中位` = **当天** A 类角色发给这组设备、`first_token_latency_ms`
--      非空的回复。只算有首字延迟记录的。
--   ④ `撞付费墙`(当天)= 能量扣到 0 或以下(`energy_txn.op='consume' AND
--      balance_after<=0`)**或** 被聊天墙拦下(`interaction_event.chat_wall_blocked`)。
--   ⑤ `付费`(当天)= 正式环境付费订阅(`INITIAL_PURCHASE`/`RENEWAL`/
--      `NON_RENEWING_PURCHASE` 且 `price_usd>0`)**或** 当天到账的能量订单。
--      🛑 **和漏斗的「付费 Paid」口径不同,不要对数** —— 需求文档试过「终身付过费」
--         和「当天付过费」两种,都不等于漏斗的数;这里明确取「当天」,
--         和 A Host 每日看板一致。
--   ⑥ `≥25 / ≥30 / ≥40` 三档分子常是个位数,按分子 <10 读不出的规矩**不给比率**,
--      只给设备数。
--
-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║ 🔴 2026-11-27 17:07~17:41 之间 A 类首字延迟有一个切点,跨它不可比           ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--   实测:17:07:31 那条还是 34.38 秒,17:41:28 那条已经是 3.26 秒,
--   同时 `release_id` 从 `snap:1cc0a610a2123884398201e523514432`
--   换成 `snap:6b277227b78c308fd1db91fe3cd5872c`。
--   按天看:11-20 p50 12.35s  →  11-30 p50 2.42s。
--   🔴 **只有 A 类慢**。同期 B 类(fictional)p50 一直是 2.1~2.6 秒,一天都没慢过。
--   🛑 拿 11-27 之前和之后的首字延迟直接比 = 比两套配置,不是比优化效果。
--
--   🔴 **2026-12-02 补:这个切点到底是哪一条改动造成的。**
--   那个时刻 Lark 变更登记表里有**两条**,**不要归因错**:
--     17:40  **Type A 儿童保护检查改为先用快模型** ← **就是这条**
--            原文:「先用快模型判,拿不准才上 pro 复查。检查耗时从约 7.8 秒降到
--            2.4~3.1 秒。**这一条没有开关,所有 Type A 聊天都生效**,
--            所以 Type A 的回复速度从这里切,按 `build_sha='8a3854328'` 读。」
--     17:41  A Host v2 新回复链路上线 —— **实测只覆盖约 2%,不是原因**
--            11-28 实测:新链路 `a2_lane_v1` 共 180 轮,
--            同期主链路 `a_host_rollout_v1` 有 9,096 轮。
--   🛑 登记表 Notes 原话:「跨 11-27 比 Type A 指标,
--      **不能说成「换了回复链路之后」**」。
--      ⇒ 延迟改善要归给**儿童保护检查换快模型**,不是 v2 新链路。
--
-- ── 沿革(同日前两版,都已作废)─────────────────────────────────────────────
--   2026-12-02 之二:换成埋点口径,与 A/B 漏斗分毫不差(同时刻实跑四个数逐行一致)。
--     作废原因:埋点 T+1,最后一天分母为 0、比率不可读 —— 正是改服务端要解决的问题。
--   2026-12-02 之一:分母统一成「当天进过 A 类聊天页的账号」(服务端)、分子改当天条数、
--     并掉卡 483 改成 `group_name` 两行(按对话 / 按用户)。
--     作废原因:和 A/B 漏斗差三处,对不上。
--   2026-12-01 建卡(需求方 Hannah):只看 A 类角色,按天一行,把首字延迟和对话深度
--     放在同一行,是需求方的原意。
WITH opened AS (                       -- 日 × 用户 × 角色:当天打开过的角色聊天页
  SELECT DISTINCT DATE(e.created_at)                                   AS d,
         e.user_id COLLATE utf8mb4_unicode_ci                          AS user_id,
         IF(e.hid LIKE 'original:%', SUBSTRING(e.hid,10), e.hid)
           COLLATE utf8mb4_unicode_ci                                  AS host_key
  FROM (
    SELECT created_at, user_id,
           COALESCE(host_id, JSON_UNQUOTE(JSON_EXTRACT(payload,'$.host_id'))) AS hid
      FROM soul_map.soulmap_interaction_event
     WHERE event_name = 'screen_view'
       AND created_at >= CURDATE() - INTERVAL 30 DAY
       AND JSON_VALID(payload)
       AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.screen')) = '__root_host_chat'
  ) e
  WHERE e.hid IS NOT NULL AND e.user_id IS NOT NULL AND e.user_id <> ''
),
typed AS (
  SELECT o.d, o.user_id, o.host_key,
         CASE WHEN hi.character_type = 'realistic' AND hi.enabled = 1 THEN 'A'
              WHEN hi.host_key IS NOT NULL                            THEN 'B'
              ELSE 'U' END                                            AS t
    FROM opened o
    LEFT JOIN soul_map.soulmap_host_info hi ON hi.host_key = o.host_key
),
dev AS (
  SELECT t.d, t.user_id, t.host_key, t.t,
         COALESCE(sd.stable_device_id, CONCAT('u:', t.user_id))        AS device
    FROM typed t
    LEFT JOIN soul_map.user_stable_device sd
           ON sd.user_id = CAST(t.user_id AS UNSIGNED)
),
grp AS (                               -- 每台设备每天只进一组
  SELECT d, device,
         CASE WHEN SUM(t='A')>0 AND SUM(t='B')>0 THEN 'AB_两类都进过'
              WHEN SUM(t='A')>0                  THEN 'A_仅真实'
              WHEN SUM(t='B')>0                  THEN 'B_仅幻想'
              ELSE '未知类型' END                                      AS g,
         COUNT(DISTINCT IF(t='A', host_key, NULL))                     AS a_hosts
    FROM dev GROUP BY d, device
),
dev_user_day AS (SELECT DISTINCT d, device, user_id FROM dev),
dev_user     AS (SELECT DISTINCT device, user_id    FROM dev),
sent AS (                              -- 终身累计句数,按设备(与日无关)
  SELECT du.device, COUNT(*) AS n
    FROM dev_user du
    JOIN soul_map.soulmap_chat_history c ON c.user_id = du.user_id
   WHERE c.role = 'user' AND c.host_id LIKE 'original:%'
   GROUP BY du.device
),
wall_day AS (                          -- 当天撞墙的(用户 × 日),集合运算不用相关子查询
  SELECT DATE(created_at) AS d, user_id COLLATE utf8mb4_unicode_ci AS user_id
    FROM soul_map.soulmap_energy_txn
   WHERE op='consume' AND balance_after <= 0
     AND created_at >= CURDATE() - INTERVAL 30 DAY
  UNION
  SELECT DATE(created_at), user_id COLLATE utf8mb4_unicode_ci
    FROM soul_map.soulmap_interaction_event
   WHERE event_name = 'chat_wall_blocked'
     AND created_at >= CURDATE() - INTERVAL 30 DAY
),
paid_day AS (                          -- 当天付费的(用户 × 日)
  SELECT DATE(CONVERT_TZ(event_at,'+00:00','+08:00')) AS d,
         CAST(user_id AS CHAR) COLLATE utf8mb4_unicode_ci AS user_id
    FROM soul_map.subscription_event_log
   WHERE environment = 'PRODUCTION' AND price_usd > 0
     AND event_type IN ('INITIAL_PURCHASE','RENEWAL','NON_RENEWING_PURCHASE')
     AND event_at >= CONVERT_TZ(CURDATE() - INTERVAL 30 DAY,'+08:00','+00:00')
  UNION
  SELECT DATE(created_at), user_id COLLATE utf8mb4_unicode_ci
    FROM soul_map.soulmap_energy_order
   WHERE credited_at IS NOT NULL AND created_at >= CURDATE() - INTERVAL 30 DAY
),
wall AS (SELECT DISTINCT du.d, du.device FROM dev_user_day du
           JOIN wall_day w ON w.d = du.d AND w.user_id = du.user_id),
paid AS (SELECT DISTINCT du.d, du.device FROM dev_user_day du
           JOIN paid_day p ON p.d = du.d AND p.user_id = du.user_id),
reps AS (                              -- 当天 A 类角色给这台设备的回复(有首字延迟的)
  SELECT du.d, du.device, c.first_token_latency_ms AS ms
    FROM dev_user_day du
    JOIN soul_map.soulmap_chat_history c
      ON c.user_id = du.user_id
     AND c.add_on >= du.d AND c.add_on < du.d + INTERVAL 1 DAY
    JOIN soul_map.soulmap_host_info hi
      ON hi.host_key = SUBSTRING(c.host_id, 10)
     AND hi.character_type = 'realistic' AND hi.enabled = 1
   WHERE c.role = 'host' AND c.host_id LIKE 'original:%'
     AND c.first_token_latency_ms IS NOT NULL
),
reps_ranked AS (
  SELECT g.d, g.g, r.ms,
         ROW_NUMBER() OVER (PARTITION BY g.d, g.g ORDER BY r.ms) AS rn,
         COUNT(*)     OVER (PARTITION BY g.d, g.g)               AS cnt
    FROM reps r JOIN grp g ON g.d = r.d AND g.device = r.device
),
ttft AS (
  SELECT d, g, MAX(cnt) AS replies, ROUND(AVG(ms)/1000, 2) AS ttft_p50_s
    FROM reps_ranked
   WHERE rn IN (FLOOR((cnt+1)/2), FLOOR((cnt+2)/2))
   GROUP BY d, g
)
SELECT STR_TO_DATE(DATE_FORMAT(g.d,'%Y-%m-%d'),'%Y-%m-%d')             AS date,
       g.g                                                             AS group_name,
       MAX(tt.replies)                                                 AS host_replies,
       MAX(tt.ttft_p50_s)                                              AS first_token_p50_seconds,
       COUNT(*)                                                        AS entered_users,
       ROUND(AVG(g.a_hosts), 2)                                        AS avg_a_hosts,
       SUM(COALESCE(s.n,0) >=  1) AS ge1_users,  ROUND(SUM(COALESCE(s.n,0)>=1)/COUNT(*),4) AS ge1_rate,
       SUM(COALESCE(s.n,0) >=  5) AS ge5_users,  ROUND(SUM(COALESCE(s.n,0)>=5)/COUNT(*),4) AS ge5_rate,
       SUM(COALESCE(s.n,0) >=  6) AS ge6_users,
       SUM(COALESCE(s.n,0) >= 10) AS ge10_users, ROUND(SUM(COALESCE(s.n,0)>=10)/COUNT(*),4) AS ge10_rate,
       SUM(COALESCE(s.n,0) >= 15) AS ge15_users, ROUND(SUM(COALESCE(s.n,0)>=15)/COUNT(*),4) AS ge15_rate,
       SUM(COALESCE(s.n,0) >= 20) AS ge20_users, ROUND(SUM(COALESCE(s.n,0)>=20)/COUNT(*),4) AS ge20_rate,
       SUM(COALESCE(s.n,0) >= 25) AS ge25_users,
       SUM(COALESCE(s.n,0) >= 30) AS ge30_users,
       SUM(COALESCE(s.n,0) >= 40) AS ge40_users,
       COUNT(w.device)                                                 AS wall_users,
       ROUND(COUNT(w.device)/COUNT(*), 4)                          AS wall_rate,
       COUNT(p.device)                                                 AS paid_users,
       ROUND(COUNT(p.device)/COUNT(*), 4)                          AS paid_rate
  FROM grp g
  LEFT JOIN sent s ON s.device = g.device
  LEFT JOIN wall w ON w.d = g.d AND w.device = g.device
  LEFT JOIN paid p ON p.d = g.d AND p.device = g.device
  LEFT JOIN ttft tt ON tt.d = g.d AND tt.g = g.g
 WHERE g.g IN ('A_仅真实','AB_两类都进过')
 GROUP BY g.d, g.g
 ORDER BY date DESC, group_name

-- ═══ 2026-12-02 验证记录 ═══
--   【和需求文档对数】分母和首字延迟完全一致,见卡头。
--   【需求文档第四节的自查规则】逐档人数单调不增:**62 行全部通过**。
--     另外三项:分子不超过分母 ✅ · 撞墙/付费不超过分母 ✅ · 无全空列 ✅。
--   【输出】2026-11-02 ~ 12-02,31 天 × 2 组 = 62 行 24 列(`ge6_users` 不渲染)。
--   【耗时】本地两次 115.9s / 142.1s。
--     🛑 **这张卡在 Metabase 界面上打不开,会 504**(超 nginx 60 秒硬超时)。
--        看板抓数走直连数据库(2026-12-01 起),没有语句超时,跑得完。
--        要改 SQL 在本地改完用 `push_card.py --push` 推,验证也在本地直连跑。
--        🔴 连带:GitHub Actions 兜底只能走 Metabase ⇒ 兜底接手那天这张卡会从页面消失,
--           已登记进 `.github/workflows/daily.yml` 的降级清单。
