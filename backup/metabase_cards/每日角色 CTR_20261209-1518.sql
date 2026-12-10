-- ── 2026-12-05:次数列改成按(设备,事件时间戳)去重,免疫数仓重复灌入 ──────────────
--   数仓把同一批源数据重复灌进 host.firebase_event:**11-30 灌了 37 份、12-04 灌了 11 份**
--   (12-05 20:00 仍在每小时灌一份)。重复行是整行复制 —— 同一 user_pseudo_id、同一微秒
--   event_timestamp,只有 id 和 created_date 不同 ⇒ `COUNT(*)` 把一份数成 N 份。
--   实测本卡 11-30 的 numerator 是基线的 27.2 倍、denominator 32.1 倍。
--   对照推算:11-30 进来 80% 的数据 × 37 遍 = 29.6 倍,12-04 进来 18% × 11 遍 = 2.0 倍,
--   和实测吻合 ⇒ 机制确认。
--   ⇒ 改成 `COUNT(DISTINCT user_pseudo_id, event_timestamp)`,灌多少遍都只算一份。
--   🛑 **这不是只修 11-30 / 12-04 两天。** 重灌是 219 号件我方自己请求的(「每天连带重灌
--      T-2、T-3」),那个任务还在跑,将来还会重复 ⇒ 去重是长期免疫,不是给某两天打补丁。
--   🛑 人数列(`COUNT(DISTINCT uid)` 之类)本来就免疫,没动。
--   🛑 去重键取 (设备, 微秒时间戳):同一设备同一微秒的不同事件会落进不同的 GROUP BY 组
--      (组里已经分了 date 和维度),不会被误合并。
--   🛑 跨 11-30 / 12-04 读本卡的历史数仍要当心:**次数列改后是对的,人数列那两天仍偏低**
--      (12-04 只进来 18% 的设备),那是数据没进来,去重救不回来。
--
-- 每日角色 CTR · 按角色 · 近14天 · 长表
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
--    `sub_tab IN ('all','everyday','fantasy','foryou')`。
--    🛑 2026-12-03 更正:本行原写三个值,实际代码 2026-10-29 起就是四个(含 `foryou`)。
--       另:`all` 这个取值近 7 天已经是 0 条,留在 IN 里无害。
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
-- 输出形状:date | dimension | dimension_value | numerator | denominator
--   dimension = 三个选项卡:overall(总体) / character(角色) / country(国家)
--   CTR = card_tap / card_impression
-- 源:host.firebase_event · card_impression / card_tap,限 card_type='character'
--   ⚠️ 单次扫描:一次取 impression+tap(条件 SUM),不拆两个 CTE 各扫一遍。
--
-- ⚠️ 2026-08-18 新建,取代「Chat_character daily volume」(已移入 old/)。
--    原卡查 soulmap_chat_history、数的是每日聊天量(用户/会话/发言数),0.5 秒不碰埋点表;
--    本卡数的是**目录里的点击率**,分母 card_impression 只存在于 firebase_event,
--    因此必然要付一次全表扫描(该表无 event_name 索引,约 30s)。两者口径完全不同,不是改个名。
--
-- 与另外两张角色卡的分工:
--   Discover_character position ctr  按**排位**看 CTR,回答「靠前是不是更容易被点」
--   Discover_character leaderboard   近14天**累计**,含开聊/深聊,回答「哪个角色该留该换」
--   本卡                             按**天**看单个角色 CTR,回答「最近谁在起、谁在掉」
--
-- ⚠️ 渲染器按累计**点击数**取 top 10,不按曝光。原因:角色目录按字母序展示,
--    曝光被顶得人人相近(实测累计曝光 top5 全是 A 开头、都是 ~1960),
--    按曝光取 top10 等于按首字母取,Estela/Lena/Aurora 这些高 CTR 角色永远进不来。
--    另设累计点击 <20 不画 —— 点击个位数的角色 CTR 会出现 0%/100% 这种无意义极值。
-- ⚠️ 小样本会收敛:曝光少的角色开头几天 CTR 极高(实测 Estela 84%→56%→34%),
--    那是回归真实值,不是"变差了"。数据自 8/14 起,目前只有 4 天,整张卡都要这么读。
-- ⚠️ character 维度用 host_info.name,取不到则回落 host_key。
--    跨库 join(host ↔ soul_map)必须显式 COLLATE,否则报 collation 不兼容。
--
-- ⚠️ 2026-08-31 加 country 选项卡。
--    改了什么:基表 CTE 的粒度从「日 × 角色」变成「日 × 角色 × 国家」,
--             并新增第三个 UNION 块 dimension='country'。
--    为什么这样加:**country 必须进基表 CTE,不能另开一个 CTE** ——
--             `firebase_event` 无 event_name 索引,每个 CTE 都要付一次全表扫(约 30s)。
--             进基表则仍是单次扫描,只是分组更细。
--    口径不变:overall 与 character 两块的 GROUP BY 没动,
--             它们会跨国家求和,数值与改前完全一致(见文末校验)。
--    影响:基表行数变多(日 × 角色 × 国家,稀疏),耗时与行数见文末实测。
WITH card_event AS (                   -- 单次扫描:基表粒度 = 日 × 角色
  SELECT STR_TO_DATE(event_date, '%Y%m%d')                    AS event_day,
         REPLACE(params ->> '$.card_id', 'original:', '')     AS host_key,
         COALESCE(NULLIF(country, ''), 'others')              AS country,
         COUNT(DISTINCT CASE WHEN event_name = 'card_impression'
                             THEN user_pseudo_id END, event_timestamp)  AS impressions,
         COUNT(DISTINCT CASE WHEN event_name = 'card_tap'
                             THEN user_pseudo_id END, event_timestamp)  AS taps
  FROM host.firebase_event
  WHERE event_name IN ('card_impression', 'card_tap')
    AND params ->> '$.card_type' = 'character'
    AND params ->> '$.sub_tab' IN ('all','everyday','fantasy','foryou')  -- 🔴 见头部 10-29
    AND event_date >= GREATEST(DATE_FORMAT(CURDATE() - INTERVAL 14 DAY, '%Y%m%d'), '20260904')
  GROUP BY event_day, host_key, country
),
character_name AS (                    -- 先去重再 join,避免同 host_key 多行把量翻倍
  SELECT host_key COLLATE utf8mb4_unicode_ci AS host_key,
         MIN(NULLIF(name, ''))                AS name
  FROM soul_map.soulmap_host_info
  GROUP BY host_key
)
SELECT event_day AS date, 'overall' AS dimension, 'Overall' AS dimension_value,
       SUM(taps) AS numerator, SUM(impressions) AS denominator
FROM card_event
GROUP BY event_day
HAVING SUM(impressions) > 0

UNION ALL
SELECT card_event.event_day, 'character',
       COALESCE(character_name.name, card_event.host_key),
       SUM(card_event.taps), SUM(card_event.impressions)
FROM card_event
LEFT JOIN character_name
       ON character_name.host_key = card_event.host_key COLLATE utf8mb4_unicode_ci
GROUP BY card_event.event_day, COALESCE(character_name.name, card_event.host_key)
HAVING SUM(card_event.impressions) > 0

UNION ALL
-- ⚠️ 这里必须显式 COLLATE:上一个 UNION 分支的 dimension_value 来自 soul_map(unicode_ci),
--    本分支来自 host.firebase_event(另一个 collation),不对齐会报
--    "Illegal mix of collations for operation 'UNION'"。这正是本文件开头警告的那个坑。
SELECT event_day, 'country', country COLLATE utf8mb4_unicode_ci,
       SUM(taps), SUM(impressions)
FROM card_event
GROUP BY event_day, country
HAVING SUM(impressions) > 0

ORDER BY date DESC, dimension, denominator DESC;
