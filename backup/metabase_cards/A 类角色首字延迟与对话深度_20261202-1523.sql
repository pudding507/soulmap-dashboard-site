-- ── 2026-12-01:建卡 ────────────────────────────────────────────────────────
--   需求方 Hannah(2026-12-01)。只看 A 类角色,按天一行,新加坡时区。
--   把「首字延迟」和「对话深度」放在同一行,是需求方的原意 —— 要看回复慢的那几天
--   是不是也聊得浅。🛑 但两组列的分母不是一个东西(回复条数 vs 新开对话数),
--   不要跨组做除法。
--
-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║ 🔴 2026-11-27 17:07~17:41 之间 A 类首字延迟有一个切点,跨它不可比           ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--   实测:17:07:31 那条还是 34.38 秒,17:41:28 那条已经是 3.26 秒,
--   同时 `release_id` 从 `snap:1cc0a610a2123884398201e523514432`
--   换成 `snap:6b277227b78c308fd1db91fe3cd5872c`。
--   按天看:11-20 p50 12.35s / 超10秒 91%  →  11-30 p50 2.42s / 超10秒 3%。
--   🔴 **只有 A 类慢**。同期 B 类(fictional)p50 一直是 2.1~2.6 秒,一天都没慢过
--      (11-15~11-30 逐日实测)。所以这不是整体基建问题,是 A 类这条链路的问题。
--   🛑 拿 11-27 之前和之后的首字延迟直接比 = 比两套配置,不是比优化效果。
--
-- 【展示形式】表格,一行 = 一天。四个理由:
--   ① 列有 20 个(延迟 4 列 + 深度 14 列 + 日期和成熟标记),图放不下;
--   ② 延迟列和深度列的分母不同,必须摆在同一行里才看得出各自的底;
--   ③ ≥25 / ≥30 / ≥40 三档每天是个位数,画成图会让人读出不存在的差异;
--   ④ 末尾两天未成熟,折线会把未成熟的下跌画成趋势。
--   🛑 不要改成折线 —— 折线会把「新开对话数」这个分母的逐日波动藏起来,
--      而这张卡每天的分母只有 70~140,分母动一点比率就动很多。
--
-- ═══ ✅ 建卡时已经核过的五件 ═══
--   ① `soulmap_chat_history.host_id` 带前缀,不是裸 host_key。实测 11-01 起:
--      `original:` 619,043 行 / `user:` 124,203 行 / `reception-default` 10,390 行。
--      本卡只要官方 A 类卡 ⇒ 用 `CONCAT('original:', host_key)` 关联是对的。
--      🛑 这个写法**只适用于本卡**。要同时覆盖用户自建角色或 reception 的查询,
--         必须改用 `REPLACE(c.host_id,'original:','') = h.host_key`,否则一条都匹配不上。
--   ② A 类 = `host_type='ai_companion' AND review_status='approved' AND enabled=1
--      AND character_type='realistic'`,实测 790 张。
--      🛑 少写 `review_status` 会多进 501 张用户自建角色(全是 draft + fictional,
--         2026-12-01 实测;11-04 那次盘点才 85 张,一个月涨了近 6 倍)。
--      🛑 少写 `host_type` 会多进 267 张 ai_expert 废弃专家卡。
--   ③ 剔除人群实测只占 0.32%(近 30 天 64,850 行里:测试号 28 行、CityPLX 181 行、
--      网页测试号 0 行),剔不剔不改变任何结论,但按口径 24.4 统一剔。
--   ④ 开场白没有首字时间,被 `first_token_latency_ms > 0` 自然滤掉。实测 A 类文字回复
--      里约 20% 没有首字时间,逐日 123~192 条,和每天新开对话数(70~140)同一量级 ⇒ 吻合。
--   ⑤ 性能 5.8 秒(本地)。建卡过程中踩过两个「隐式转换废掉索引」的坑,都已修:
--      `SUBSTRING(host_id,10)` 关联 → 31.6s;`user_id NOT IN (SELECT id FROM user)`
--      (varchar 对 int)→ 37.5s。现在两处都是显式同类型关联。
--      🛑 `CAST(id AS CHAR)` 的排序规则跟连接走,必须显式 `COLLATE utf8mb4_unicode_ci`
--         (口径 9.2:Metabase 是 unicode_ci、本地是 0900_ai_ci,不写就本地通线上挂)。
--
-- ═══ 🛑 五条口径 ═══
--   ① 「一段对话」=(user_id, host_id)这一对;「新开」= 这一对在**全量历史**里的
--      第一条记录落在当天。🛑 不能只看最近几天算 MIN,否则老对话会被当成新开。
--   ② 分子 = 从第一条记录起 **24 小时内**这一对里 `role='user'` 的条数,文字语音都算。
--   ③ 「满24小时 Mature」= 否的行,窗口还没走完,深度各档**只是下限**。
--      🛑 不要拿这些行讲「用户变浅了」。实测 11-30 的 ≥30 / ≥40 是 0,那是没走完不是没有。
--   ④ ≥25 / ≥30 / ≥40 三档每天分子 0~10,按分子 <10 读不出的规矩**不给比率**,只给条数。
--      要读这三档请按周聚合。
--   ⑤ 🛑 和现有「角色类型 A-B 漏斗」卡**不可比**:那张是账号级、全历史累计、不分窗口;
--      这张是对话级(用户 × 角色)、只看 A 类、开始后 24 小时内。
WITH a_host AS (
  SELECT CONCAT('original:', host_key) AS host_id
    FROM soul_map.soulmap_host_info
   WHERE host_type   = 'ai_companion'
     AND review_status = 'approved'
     AND enabled     = 1
     AND character_type = 'realistic'
), excluded_user AS (
  SELECT CAST(id AS CHAR) COLLATE utf8mb4_unicode_ci AS uid FROM soul_map.user
   WHERE app_source = 'city'
      OR (app_source = 'web' AND create_time < '2026-12-01')
      OR id IN (62412,72048,72382,72462,74640,74377,74592,71693,71826,
                84204,84214,84209,84216,83130,82459)
), lat_raw AS (
  SELECT DATE(c.add_on) AS d, c.first_token_latency_ms AS ms
    FROM soul_map.soulmap_chat_history c
    JOIN a_host a ON a.host_id = c.host_id
    LEFT JOIN excluded_user x ON x.uid = c.user_id
   WHERE c.role = 'host' AND c.modality = 'text'
     AND c.first_token_latency_ms > 0
     AND c.add_on >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
     AND x.uid IS NULL
), lat_rank AS (
  SELECT d, ms,
         ROW_NUMBER() OVER (PARTITION BY d ORDER BY ms) AS rn,
         COUNT(*)     OVER (PARTITION BY d)            AS n
    FROM lat_raw
), latency AS (
  SELECT d, MAX(n) AS replies,
         ROUND(MAX(CASE WHEN rn = CEIL(n*0.5) THEN ms END)/1000, 2) AS p50_s,
         ROUND(MAX(CASE WHEN rn = CEIL(n*0.9) THEN ms END)/1000, 2) AS p90_s,
         ROUND(100*SUM(ms > 10000)/MAX(n), 1)                       AS over10_pct
    FROM lat_rank GROUP BY d
), first_touch AS (
  SELECT c.user_id, c.host_id, MIN(c.add_on) AS start_at
    FROM soul_map.soulmap_chat_history c
    JOIN a_host a ON a.host_id = c.host_id
    LEFT JOIN excluded_user x ON x.uid = c.user_id
   WHERE x.uid IS NULL
   GROUP BY c.user_id, c.host_id
), depth AS (
  SELECT f.start_at, COUNT(u.id) AS user_msgs
    FROM first_touch f
    LEFT JOIN soul_map.soulmap_chat_history u
           ON u.user_id = f.user_id AND u.host_id = f.host_id
          AND u.role = 'user'
          AND u.add_on >= f.start_at
          AND u.add_on <  f.start_at + INTERVAL 24 HOUR
   WHERE f.start_at >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
   GROUP BY f.user_id, f.host_id, f.start_at
), depth_day AS (
  SELECT DATE(start_at) AS d,
         CASE WHEN MAX(start_at) + INTERVAL 24 HOUR <= NOW() THEN '是 Yes' ELSE '否 No' END AS mature,
         COUNT(*) AS new_convs,
         SUM(user_msgs>= 1) AS c1,  SUM(user_msgs>= 5) AS c5,
         SUM(user_msgs>=10) AS c10, SUM(user_msgs>=15) AS c15,
         SUM(user_msgs>=20) AS c20, SUM(user_msgs>=25) AS c25,
         SUM(user_msgs>=30) AS c30, SUM(user_msgs>=40) AS c40
    FROM depth GROUP BY DATE(start_at)
)
SELECT
  STR_TO_DATE(DATE_FORMAT(COALESCE(l.d, p.d), '%Y-%m-%d'), '%Y-%m-%d') AS date,
  p.mature                        AS window_mature,
  l.replies                       AS host_replies,
  l.p50_s                         AS first_token_p50_seconds,
  l.p90_s                         AS first_token_p90_seconds,
  l.over10_pct                    AS first_token_over_10s_pct,
  p.new_convs                     AS new_conversations,
  p.c1  AS conversations_ge_1_msg, ROUND(100*p.c1 /p.new_convs,1) AS conversations_ge_1_msg_pct,
  p.c5  AS conversations_ge_5_msg, ROUND(100*p.c5 /p.new_convs,1) AS conversations_ge_5_msg_pct,
  p.c10 AS conversations_ge_10_msg, ROUND(100*p.c10/p.new_convs,1) AS conversations_ge_10_msg_pct,
  p.c15 AS conversations_ge_15_msg, ROUND(100*p.c15/p.new_convs,1) AS conversations_ge_15_msg_pct,
  p.c20 AS conversations_ge_20_msg, ROUND(100*p.c20/p.new_convs,1) AS conversations_ge_20_msg_pct,
  p.c25 AS conversations_ge_25_msg, p.c30 AS conversations_ge_30_msg, p.c40 AS conversations_ge_40_msg
FROM latency l
LEFT JOIN depth_day p ON p.d = l.d
ORDER BY 1
