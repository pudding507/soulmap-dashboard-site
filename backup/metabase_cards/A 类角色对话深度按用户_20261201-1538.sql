-- ── 2026-12-01:建卡 ────────────────────────────────────────────────────────
--   需求方 Hannah(2026-12-01)。和「A 类角色首字延迟与对话深度」是同一需求的两个视角,
--   两张卡一起读:
--     · 那张按**对话**(用户 × 角色)—— 反映单个人设和它的回复能聊多深;
--     · 这张按**用户**           —— 反映这个用户整体投入多少。
--   有人会在几个 A 类角色之间换着聊 ⇒ **这张的各档比率一定更高**,这是口径差,不是矛盾。
--   实测 11-28:按对话 ≥5 句 34.8%,按用户 ≥5 句 59.1%。
--
-- 【展示形式】表格,一行 = 一天。三个理由:
--   ① 17 列,图放不下;
--   ② 每天的分母只有 29~58 人,画成图会让人读出不存在的差异;
--   ③ 末尾两天未成熟,折线会把未成熟的下跌画成趋势。
--   🛑 不要改成折线 —— 分母每天在动(29~58),只看比率线会误判。
--
-- ═══ ✅ 建卡时已经核过的三件 ═══
--   ① A 类集合、host_id 前缀、剔除人群三项与姊妹卡完全一致,见那张卡的卡头 ①②③。
--   ② 「平均A角色数」可以小于 1 —— 有人点开 A 类角色、看了开场白一句没回,
--      这种人的 host 数计为 0。实测 11-30 是 1.13,11-25 是 1.05。
--      🛑 不要把它读成「每人平均聊 1 个角色」,它的分母含一句没回的人。
--   ③ 性能 4.3 秒(本地)。
--
-- ═══ 🛑 四条口径 ═══
--   ① 分母 = 当天**第一次接触任何 A 类角色**的用户数(全量历史判首次)。
--   ② 分子 = 从那一刻起 24 小时内,该用户对**所有 A 类角色**合计发的 `role='user'` 条数。
--      🛑 窗口内发给 B 类角色的消息不算,`a_host` 那个 LEFT JOIN 就是干这个的。
--   ③ 「满24小时 Mature」= 否的行是下限,不要据此讲下跌。
--   ④ ≥25 / ≥30 / ≥40 分子 0~10,不给比率只给人数;要读请按周聚合。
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
), first_touch AS (
  SELECT c.user_id, MIN(c.add_on) AS start_at
    FROM soul_map.soulmap_chat_history c
    JOIN a_host a ON a.host_id = c.host_id
    LEFT JOIN excluded_user x ON x.uid = c.user_id
   WHERE x.uid IS NULL
   GROUP BY c.user_id
), per_user AS (
  SELECT f.start_at,
         COUNT(u.id)                AS user_msgs,
         COUNT(DISTINCT u.host_id)  AS a_hosts
    FROM first_touch f
    LEFT JOIN soul_map.soulmap_chat_history u
           ON u.user_id = f.user_id AND u.role = 'user'
          AND u.add_on >= f.start_at
          AND u.add_on <  f.start_at + INTERVAL 24 HOUR
    LEFT JOIN a_host a2 ON a2.host_id = u.host_id
   WHERE f.start_at >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
     AND (u.id IS NULL OR a2.host_id IS NOT NULL)
   GROUP BY f.user_id, f.start_at
)
SELECT
  STR_TO_DATE(DATE_FORMAT(start_at, '%Y-%m-%d'), '%Y-%m-%d') AS `日期 Date`,
  CASE WHEN MAX(start_at) + INTERVAL 24 HOUR <= NOW()
       THEN '是 Yes' ELSE '否 No' END          AS `满24小时 Mature`,
  COUNT(*)                                     AS `首次接触用户 New Users`,
  ROUND(AVG(a_hosts), 2)                       AS `平均A角色数 Avg A Hosts`,
  SUM(user_msgs>= 1) AS `≥1句 Users`,  ROUND(100*SUM(user_msgs>= 1)/COUNT(*),1) AS `≥1句 %`,
  SUM(user_msgs>= 5) AS `≥5句 Users`,  ROUND(100*SUM(user_msgs>= 5)/COUNT(*),1) AS `≥5句 %`,
  SUM(user_msgs>=10) AS `≥10句 Users`, ROUND(100*SUM(user_msgs>=10)/COUNT(*),1) AS `≥10句 %`,
  SUM(user_msgs>=15) AS `≥15句 Users`, ROUND(100*SUM(user_msgs>=15)/COUNT(*),1) AS `≥15句 %`,
  SUM(user_msgs>=20) AS `≥20句 Users`, ROUND(100*SUM(user_msgs>=20)/COUNT(*),1) AS `≥20句 %`,
  SUM(user_msgs>=25) AS `≥25句 Users`,
  SUM(user_msgs>=30) AS `≥30句 Users`,
  SUM(user_msgs>=40) AS `≥40句 Users`
FROM per_user
GROUP BY DATE(start_at)
ORDER BY 1

