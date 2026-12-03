-- For You 里社区角色占比 · Community Share in For You
-- 【展示形式】表格。一行 = 一天。
--
-- 2026-10-27 新建。起因:**2026-10-26 起服务端把社区角色(用户自建)混进 For You**。
--   算法的 `/ai/catalogue/slate` **只从自有角色里选,以后也不会加社区角色**(Javier 回 483/208)
--   ⇒ **不拆出来,会把服务端的编排算到算法头上。**
--   现有 `discover_*` 那一组卡(角色表现榜 / 每日 CTR / 点击去向 / 点击位次分布)
--   从 10-26 起全都混了两个来源,趋势跨这一天不可比。
--
-- ═══ 🛑 判据:`card_id` 以 `user:` 开头 = 社区角色 ═══
--   实测 `soulmap_host_info` 里 `user:` 前缀共 22 个(全是 `host_type='ai_companion'`);
--   近 7 天 `soulmap_chat_history` 里 `user:` 开头的 host 有 1,847 条消息 / 104 人 —— **人确实在聊**。
--   🛑 字段名是 **`card_id`**,不是 `host_id`;分区字段是 **`sub_tab`**,不是 `tile`。
--
-- ⚠️ ═══ 建卡时(2026-10-27)曝光埋点里一条 `user:` 都没有 ═══
--   近 10 天 For You 曝光 11,534~23,052 次/天,**`user:` 前缀 0 条**(10-26 当天也是 0)。
--   两种可能,**明天看 10-27 的数就能分辨**:
--     ① 服务端的混入 10-27 才真正生效(埋点 T+1,建卡时 10-27 的数还没到);
--     ② 客户端曝光埋点里社区角色的 `card_id` **不带 `user:` 前缀**,那判据就得改。
--   🛑 **这一列持续为 0 不等于「没混入」** —— 要先排除第 ② 种。排除办法:
--     拿同一天 `soulmap_chat_history` 里 `user:` 开头的 host 对一下,聊得到却曝光不到,就是埋点问题。
--
-- 输出形状:date | impressions | community_impressions | community_pct
--          | own_taps | own_ctr_pct | community_taps | community_ctr_pct
--
-- ⚠️ 设备级曝光,只取 `sub_tab='foryou'` 且 `card_type='character'`。埋点 **T+1**。
WITH foryou_event AS (
  SELECT  e.event_date,
          e.event_name,
          e.params ->> '$.card_id' LIKE 'user:%'                                 AS is_community
  FROM    host.firebase_event AS e
  -- ⏱ 14 天实测 40.1s,离 60s 网关超时只差 20s(card_impression 近 7 天就有 11.6 万行,
  --    sub_tab / card_type / card_id 三个都是 JSON 取值、索引用不上)。**收到 10 天**,
  --    仍然盖得住 10-26 那个切点前后各几天。要往前看更久,在 Metabase 里临时改这一行。
  WHERE   e.event_date >= DATE_FORMAT(CURDATE() - INTERVAL 10 DAY, '%Y%m%d')
    AND   e.event_name IN ('card_impression', 'card_tap')
    AND   e.params ->> '$.sub_tab'   = 'foryou'
    AND   e.params ->> '$.card_type' = 'character'
)
SELECT  STR_TO_DATE(event_date, '%Y%m%d')                                        AS date,
        SUM(event_name = 'card_impression')                                      AS impressions,
        SUM(event_name = 'card_impression' AND is_community)                     AS community_impressions,
        ROUND(100.0 * SUM(event_name = 'card_impression' AND is_community)
                    / NULLIF(SUM(event_name = 'card_impression'), 0), 2)         AS community_pct,
        SUM(event_name = 'card_tap' AND NOT is_community)                        AS own_taps,
        ROUND(100.0 * SUM(event_name = 'card_tap'        AND NOT is_community)
                    / NULLIF(SUM(event_name = 'card_impression' AND NOT is_community), 0), 2)
                                                                                 AS own_ctr_pct,
        SUM(event_name = 'card_tap' AND is_community)                            AS community_taps,
        ROUND(100.0 * SUM(event_name = 'card_tap'        AND is_community)
                    / NULLIF(SUM(event_name = 'card_impression' AND is_community), 0), 2)
                                                                                 AS community_ctr_pct
FROM    foryou_event
GROUP BY date
ORDER BY date DESC

