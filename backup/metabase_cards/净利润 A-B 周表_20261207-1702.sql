-- 2026-12-07 新建:净利润 A-B 周表。
--   一行 = 周起始(周一)× 一条线。线固定 7 条:A / B / A-B 混合 / 用户自建角色 / 其它 / 语音 TTS / 未分摊广告,
--   另加一条合计,共 8 行 × 最近 5 周。
--   净利润 = 到手收入 − 服务成本 − 广告费。广告费按 1 新元 = 0.77 美元折算,
--   汇率为示意值,待 Michael 按实际汇率定后改这里的一处常量。
--   广告数据来自 host.meta_ad_cost_daily,2026-12-02 起才入库;
--   更早的周广告费为空,合计行的净利润也为空(不把「没有广告数据」当成 0)。
--
-- 【展示形式】表格。一行 = 周 × 线。三个理由:
--   ① 七条线的分母和口径不同,必须并排看;
--   ② 每周量小,画成折线会把不同线的波动混在一起;
--   ③ 🛑 不要改成折线:A/B 两条线的收入是用户级归类、成本是按调用归类,折线会被读成同一条趋势。
--
-- ═══ 🛑 口径与陷阱 ═══
--   ① subscription_event_log.event_at 是 UTC,先转新加坡时间再按周归;call_at 本身就是新加坡时间。
--   ② 广告的 report_date 是广告账户报表日,不是新加坡日期,周界可能差一天。
--   ③ 用户自建角色的聊天成本在 cost 表里 host_type='B',本卡按 host_id 前缀 'user:' 单列,不并进 B。
--   ④ 广告还没有按 A/B 拆分的数据,全部进「未分摊广告」;A/B 行只到毛利,不摊广告。
--   ⑤ 跨 2026-11-30 14:29(付费能量不再过期)、12-03 17:08(能量量上调)读每能量口径不可比。
--   ⑥ CityPLX 已按 app_source='city' 排除;广告只取 product='SoulMap' 且币种 SGD。

WITH week_bounds AS (
    SELECT DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY) AS current_week_start
),
weeks AS (
    SELECT DATE_SUB(week_bounds.current_week_start, INTERVAL offsets.n WEEK) AS week_start
    FROM week_bounds
    CROSS JOIN (
        SELECT 0 AS n
        UNION ALL SELECT 1
        UNION ALL SELECT 2
        UNION ALL SELECT 3
        UNION ALL SELECT 4
    ) AS offsets
),
chat_sessions AS (
    SELECT session.user_id,
           CASE
               WHEN session.host_id LIKE 'user:%' THEN 'user_created'
               WHEN host_info.character_type = 'realistic' THEN 'A'
               WHEN host_info.character_type = 'fictional' THEN 'B'
               ELSE 'other'
           END AS chat_type,
           COALESCE(session_state.turn_count, 0) AS turn_count
    FROM soul_map.soulmap_session AS session
    LEFT JOIN soul_map.soulmap_session_state AS session_state
           ON session_state.session_id = session.session_id
    LEFT JOIN soul_map.soulmap_host_info AS host_info
           ON host_info.host_key = SUBSTRING(session.host_id, 10)
          AND host_info.review_status = 'approved'
    WHERE session.add_on >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
      AND session.host_id NOT LIKE 'reception-%'
      AND session.user_id IS NOT NULL
      AND session.user_id <> ''
),
user_chat_type AS (
    SELECT chat_sessions.user_id,
           SUM(CASE WHEN chat_sessions.chat_type = 'A' THEN chat_sessions.turn_count ELSE 0 END) AS turns_a,
           SUM(CASE WHEN chat_sessions.chat_type = 'B' THEN chat_sessions.turn_count ELSE 0 END) AS turns_b,
           SUM(CASE WHEN chat_sessions.chat_type = 'user_created' THEN chat_sessions.turn_count ELSE 0 END) AS turns_user_created
    FROM chat_sessions
    GROUP BY chat_sessions.user_id
),
last_session_type AS (
    SELECT ranked.user_id, ranked.chat_type
    FROM (
        SELECT session.user_id,
               CASE
                   WHEN session.host_id LIKE 'user:%' THEN 'user_created'
                   WHEN host_info.character_type = 'realistic' THEN 'A'
                   WHEN host_info.character_type = 'fictional' THEN 'B'
                   ELSE 'other'
               END AS chat_type,
               ROW_NUMBER() OVER (PARTITION BY session.user_id ORDER BY session.add_on DESC) AS session_rank
        FROM soul_map.soulmap_session AS session
        LEFT JOIN soul_map.soulmap_host_info AS host_info
               ON host_info.host_key = SUBSTRING(session.host_id, 10)
              AND host_info.review_status = 'approved'
        WHERE session.host_id NOT LIKE 'reception-%'
          AND session.user_id IS NOT NULL
          AND session.user_id <> ''
    ) AS ranked
    WHERE ranked.session_rank = 1
),
revenue_weekly AS (
    SELECT CAST(subscription_event.user_id AS CHAR) COLLATE utf8mb4_unicode_ci AS user_key,
           DATE_SUB(
               DATE(CONVERT_TZ(subscription_event.event_at, '+00:00', '+08:00')),
               INTERVAL WEEKDAY(DATE(CONVERT_TZ(subscription_event.event_at, '+00:00', '+08:00'))) DAY
           ) AS week_start,
           SUM(subscription_event.price_usd * COALESCE(subscription_event.takehome_percentage, 0.85)) AS takehome_usd
    FROM soul_map.subscription_event_log AS subscription_event
    WHERE subscription_event.environment = 'PRODUCTION'
      AND subscription_event.event_type IN ('NON_RENEWING_PURCHASE', 'INITIAL_PURCHASE', 'RENEWAL')
      AND subscription_event.price_usd > 0
      AND subscription_event.event_at >= CONVERT_TZ(
              DATE_SUB(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY), INTERVAL 4 WEEK),
              '+08:00', '+00:00')
    GROUP BY user_key, week_start
),
user_class AS (
    SELECT revenue_users.user_key,
           CASE
               WHEN user_chat_type.user_id IS NOT NULL THEN
                   CASE
                       WHEN user_chat_type.turns_a >= 5
                        AND user_chat_type.turns_b >= 5
                        AND user_chat_type.turns_a * 10 >= user_chat_type.turns_a + user_chat_type.turns_b
                           THEN 'A/B 混合'
                       WHEN user_chat_type.turns_b >= 5 THEN 'B'
                       WHEN user_chat_type.turns_a >= 5 THEN 'A'
                       WHEN user_chat_type.turns_user_created >= 5
                        AND user_chat_type.turns_a + user_chat_type.turns_b < 5
                           THEN '用户自建角色'
                       ELSE '其它'
                   END
               ELSE
                   CASE last_session_type.chat_type
                       WHEN 'A' THEN 'A'
                       WHEN 'B' THEN 'B'
                       WHEN 'user_created' THEN '用户自建角色'
                       ELSE '其它'
                   END
           END AS line_type
    FROM (SELECT DISTINCT revenue_weekly.user_key FROM revenue_weekly) AS revenue_users
    LEFT JOIN user_chat_type
           ON user_chat_type.user_id = revenue_users.user_key
    LEFT JOIN last_session_type
           ON last_session_type.user_id = revenue_users.user_key
),
revenue_by_line AS (
    SELECT revenue_weekly.week_start,
           user_class.line_type,
           SUM(revenue_weekly.takehome_usd) AS takehome_usd
    FROM revenue_weekly
    INNER JOIN user_class ON user_class.user_key = revenue_weekly.user_key
    GROUP BY revenue_weekly.week_start, user_class.line_type
),
cost_by_line AS (
    SELECT DATE_SUB(DATE(cost.call_at), INTERVAL WEEKDAY(DATE(cost.call_at)) DAY) AS week_start,
           CASE
               WHEN cost.host_id LIKE 'user:%' THEN '用户自建角色'
               WHEN cost.host_type = 'A' THEN 'A'
               WHEN cost.host_type = 'B' THEN 'B'
               WHEN host_info.character_type = 'realistic' THEN 'A'
               WHEN host_info.character_type = 'fictional' THEN 'B'
               WHEN cost.source = 'tts_elevenlabs' THEN '语音 TTS'
               WHEN cost.cost_column = 'host_create' THEN '用户自建角色'
               WHEN cost.source LIKE 'driver.system_b_sim%' THEN 'B'
               ELSE '其它'
           END AS line_type,
           SUM(cost.usd) AS serving_cost_usd
    FROM soul_map.soulmap_cost_call AS cost
    LEFT JOIN soul_map.soulmap_host_info AS host_info
           ON host_info.host_key = SUBSTRING(cost.host_id, 10)
          AND host_info.review_status = 'approved'
    WHERE cost.status = 'ok'
      AND cost.call_at >= DATE_SUB(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY), INTERVAL 4 WEEK)
      AND COALESCE(cost.app_source, '') <> 'city'
    GROUP BY week_start, line_type
),
ad_weekly AS (
    SELECT DATE_SUB(ad_cost.report_date, INTERVAL WEEKDAY(ad_cost.report_date) DAY) AS week_start,
           SUM(ad_cost.spend) AS ad_spend_sgd
    FROM host.meta_ad_cost_daily AS ad_cost
    WHERE ad_cost.product = 'SoulMap'
      AND ad_cost.currency = 'SGD'
      AND ad_cost.report_date >= DATE_SUB(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY), INTERVAL 4 WEEK)
    GROUP BY week_start
),
line_numbers AS (
    SELECT merged.week_start,
           merged.line_type,
           SUM(merged.takehome_usd) AS takehome_usd,
           SUM(merged.serving_cost_usd) AS serving_cost_usd
    FROM (
        SELECT revenue_by_line.week_start, revenue_by_line.line_type,
               revenue_by_line.takehome_usd, 0 AS serving_cost_usd
        FROM revenue_by_line
        UNION ALL
        SELECT cost_by_line.week_start, cost_by_line.line_type,
               0 AS takehome_usd, cost_by_line.serving_cost_usd
        FROM cost_by_line
    ) AS merged
    GROUP BY merged.week_start, merged.line_type
),
line_types AS (
    SELECT 'A' AS line_type, 1 AS sort_order
    UNION ALL SELECT 'B', 2
    UNION ALL SELECT 'A/B 混合', 3
    UNION ALL SELECT '用户自建角色', 4
    UNION ALL SELECT '其它', 5
    UNION ALL SELECT '语音 TTS', 6
    UNION ALL SELECT '未分摊广告', 7
),
total_weekly AS (
    SELECT weeks.week_start,
           COALESCE(revenue_total.takehome_usd, 0) AS takehome_usd,
           COALESCE(cost_total.serving_cost_usd, 0) AS serving_cost_usd,
           ad_weekly.ad_spend_sgd
    FROM weeks
    LEFT JOIN (
        SELECT revenue_by_line.week_start, SUM(revenue_by_line.takehome_usd) AS takehome_usd
        FROM revenue_by_line GROUP BY revenue_by_line.week_start
    ) AS revenue_total ON revenue_total.week_start = weeks.week_start
    LEFT JOIN (
        SELECT cost_by_line.week_start, SUM(cost_by_line.serving_cost_usd) AS serving_cost_usd
        FROM cost_by_line GROUP BY cost_by_line.week_start
    ) AS cost_total ON cost_total.week_start = weeks.week_start
    LEFT JOIN ad_weekly ON ad_weekly.week_start = weeks.week_start
)
SELECT weeks.week_start AS date,
       line_types.line_type,
       line_types.sort_order,
       ROUND(COALESCE(line_numbers.takehome_usd, 0), 2) AS takehome_usd,
       ROUND(COALESCE(line_numbers.serving_cost_usd, 0), 2) AS serving_cost_usd,
       ROUND(COALESCE(line_numbers.takehome_usd, 0) - COALESCE(line_numbers.serving_cost_usd, 0), 2) AS margin_usd,
       CASE WHEN line_types.line_type = '未分摊广告'
            THEN ROUND(ad_weekly.ad_spend_sgd, 2) END AS ad_spend_sgd,
       0.77 AS fx_sgd_usd,
       NULL AS net_profit_usd
FROM weeks
CROSS JOIN line_types
LEFT JOIN line_numbers
       ON line_numbers.week_start = weeks.week_start
      AND line_numbers.line_type = line_types.line_type
LEFT JOIN ad_weekly ON ad_weekly.week_start = weeks.week_start
UNION ALL
SELECT total_weekly.week_start AS date,
       '合计' AS line_type,
       99 AS sort_order,
       ROUND(total_weekly.takehome_usd, 2) AS takehome_usd,
       ROUND(total_weekly.serving_cost_usd, 2) AS serving_cost_usd,
       ROUND(total_weekly.takehome_usd - total_weekly.serving_cost_usd, 2) AS margin_usd,
       ROUND(total_weekly.ad_spend_sgd, 2) AS ad_spend_sgd,
       0.77 AS fx_sgd_usd,
       CASE WHEN total_weekly.ad_spend_sgd IS NULL THEN NULL
            ELSE ROUND(total_weekly.takehome_usd - total_weekly.serving_cost_usd
                       - total_weekly.ad_spend_sgd * 0.77, 2) END AS net_profit_usd
FROM total_weekly
ORDER BY date DESC, sort_order

