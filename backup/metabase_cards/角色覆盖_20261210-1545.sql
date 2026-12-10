-- 角色覆盖 · Character Coverage · 近14天按天
--
-- ═══ 🔴 2026-10-29 窗口 30 天 → 14 天(用户决定)═══
--   为什么:这四张卡压着 60 秒网关超时跑,推 Metabase 后全部 504。
--   🛑 **不是同日加 `foryou` 造成的** —— 直连实测 `coverage` 旧版 69.5s / 新版 63.6s、
--      `daily ctr` 旧版 53.1s / 新版 54.5s,**旧版反而更慢或持平**。
--      这四张在加 foryou 之前就已经超了(10-28 抓数日志里 377/380/381/382 都曾 504)。
--   实测 `coverage` 缩到 14 天后 **63.6s → 16.5s**。
--   🛑 **埋点侧和服务端侧必须一起缩** —— 本卡若同时有
--      `firebase_event.event_date` 和 `soulmap_session.add_on` 两个窗口,
--      只缩一个会让分子分母不同盘,是会静默出错的那种。
--   🛑 **跨 2026-10-29 不要把本卡前后对比**(窗口和曝光白名单同日都变了)。
--   根因仍是索引 / buffer pool,见 `173_TO-Liwen-db-index-and-buffer-pool-20261022`
--   (已发)。那边解决后可以考虑把窗口放回 30 天。
-- ⚠️ 2026-09-08 曝光口径修正:数据起点定为 **2026-09-04**,并把两侧都限制到
--    `sub_tab IN ('all','everyday','fantasy')`。
--    背景:card_impression 与 card_tap 的覆盖面自 2.8.0 起多次变化,分子分母长期不同盘 ——
--      ≤08-21      Discover 单列表,无 sub_tab 字段                    ⇒ 两侧同盘,可用
--      08-22~08-25 拆四子 tab 但 sub_tab 尚未落地(覆盖 0%→8%→70%)      ⇒ 点击无法归回 tab,不可修
--      08-26~09-03 sub_tab 可用,但曝光只在 all 一个 tab 发             ⇒ CTR 虚高到真实值的 6~8 倍
--      09-04 起     曝光改在 all / everyday / fantasy 三个 tab 发       ⇒ 本次口径的起点
--    实测虚高幅度(修正前 vs 只算 All):09-04 55.8% vs 5.8% · 08-30 48.2% vs 5.0%。
--    ⚠️ 客户端若再改 sub_tab 取值,本过滤需同步更新,否则该 tab 的曝光会静默丢失。
--
-- ═══ 🔴 2026-10-29 把 `foryou` 加进白名单。上面 09-08 那段的后半截已经过时 ═══
--   **原文说**:「`foryou` 每天 631~779 次点击但**曝光恒为 0**(服务端 catalogue 曝光
--   接收端 status=server_disabled)⇒ 本卡 CTR 只代表这三个 tab,要算全站得等服务端
--   把 catalogue 曝光打开。」**这两句现在都不成立。**
--
--   ① **`foryou` 客户端曝光早就有了**,而且是最大的一格 —— 实测 10-27 共 10,297 次、
--      10-21 共 17,447 次、10-07 共 16,762 次,**至少三周一直有**。
--   ② 🛑 **更要紧的是 `all` 已经恒为 0** —— 近 21 天只有 10-16 的 7 次、10-09 的 4 次。
--      ⇒ 白名单写死在一个**已经不存在的 tab** 上,本卡实际只算 `everyday` + `fantasy`,
--        10-27 是 2,236 次曝光,**占当天全部角色卡曝光(13,648)的 16.4%**。
--   ③ **不要改成用服务端 `catalogue_host_impression` 算「全站」** ——
--      实测服务端近 7 天只有 `foryou`(98,361)和 `search`(6,789),
--      **没有 `everyday` 和 `fantasy`**。换过去是换一批漏掉的东西,不是变全站。
--      服务端的用处在别处:它带 `slate_id` / `policy_version` / `experiment_arm`,
--      客户端只有 `position` 没有 slate ⇒ **位次配额类分析必须走服务端**。
--
--   **改动影响(实测)**:分母 2,236 → 12,533(10-27,**5.6 倍**);
--   CTR 3.49% → 4.37%,而且**波动由 2.26~5.07% 收窄到 4.12~4.58%**(近 7 天),
--   与服务端独立算出的 foryou CTR **4.58%** 相互印证。
--   🛑 **跨 2026-10-29 不要把本卡的 CTR 前后对比** —— 分母换了盘子。
--
--   **`search` 没有加进来**,有意为之:搜索是带意图的,CTR 与浏览不同质,
--   混进来会把目录浏览的 CTR 顶高。要看搜索另开卡(`搜索使用与结果质量`)。
--   `(无)` 的那少量曝光(10-24 共 26 次)归不到 tab,也不进。
-- 输出形状:date | metric | characters  (每天每个指标一行,长表)
--   metric ∈ impressed(有曝光的角色数) / tapped(被点击过的角色数)
-- 口径:统计**角色个数**,不是用户数 —— 回答「445 个角色里,每天真正被看到 / 被点开的有多少个」
--   ⚠️ 2026-08-17 新建,起因:2.7.0 上线 445 个角色的目录,但实测埋点里 8/14 起累计只有 389 个被曝光过,
--      服务端 soulmap_session.host_id 里只有 132 个真被聊过 —— **三分之二的角色从没被点开**。
--      这是内容供给侧最直接的指标:角色再多,曝光不到就等于不存在。
--   ⚠️ 本卡只用埋点侧(曝光/点击)。「被聊过的角色数」需关联服务端 host_id,
--      为控查询时长未纳入,需要时用临时查询:
--      SELECT COUNT(DISTINCT host_id) FROM soul_map.soulmap_session WHERE add_on>=... AND host_id<>'';
--   ⚠️ 数据自 2.7.0 起(8/14),之前无角色卡曝光。
WITH character_card_events AS (
  SELECT STR_TO_DATE(event_date, '%Y%m%d')        AS date,
         params ->> '$.card_id'                   AS character_id,
         MAX(event_name = 'card_impression')      AS impressed,
         MAX(event_name = 'card_tap')             AS tapped
  FROM host.firebase_event
  WHERE event_name IN ('card_impression','card_tap')
    AND params ->> '$.card_type' = 'character'
    AND params ->> '$.sub_tab' IN ('all','everyday','fantasy','foryou')  -- 🔴 见头部 10-29
    AND event_date >= GREATEST(DATE_FORMAT(CURDATE() - INTERVAL 14 DAY, '%Y%m%d'), '20260904')
  GROUP BY date, character_id
)
SELECT date, 'impressed' AS metric, COUNT(DISTINCT CASE WHEN impressed THEN character_id END) AS characters
FROM character_card_events GROUP BY date
UNION ALL
SELECT date, 'tapped',             COUNT(DISTINCT CASE WHEN tapped    THEN character_id END)
FROM character_card_events GROUP BY date
ORDER BY date DESC, metric;

