-- 起始能量两臂对照 · Starting Energy Arm Comparison
--
-- 2026-11-28 新建。需求见 01_看板/卡片需求_2026-11-28.md 第一节。
--   起始能量 A/B 2026-11-25 18:05 开跑(服务端 623 / 616 §1):新注册用户按 user_id 五五开,
--   A 组起始 20(和原来一样)、B 组 10,之后流程一样(第一次用完 +10、剩 3 提醒、用完页)。
--   分组表 soulmap_energy_start_arm。此前看板对这个实验**零覆盖**。
--
-- 【展示形式】表格。四行(A/B × App/网页),要并排比率,折线会把分母藏起来。
--   上一个实验(能量定价 D-594)建了十张卡,停掉时七张要一起下线 ⇒ 这次只建一张。
--
-- 【口径,逐条对齐现有卡】
--   · 发满 N 条:用户消息数,soulmap_chat_history 里 role='user' 且排掉开场白
--     (host_id LIKE 'reception%' —— 默认助手给所有人群发,见口径 §默认助手群发)。
--     🛑 这和「广告组首日对照」那张卡的 5/10 条**不是一回事**:那张用的是
--     soulmap_session_state.turn_count(单次会话最高轮数)。这里按「条」是因为
--     Javier 要的口径和 Meta 回传的 Msg5 / Msg8 / Msg15 一致。
--   · 次日回访:分组次日开过 App(soulmap_app_launch)。🛑 和「有效留存 D1(账号)」
--     也不是一回事,那张的分子是发消息。这里取「回来」的字面语义。
--   · 分母成熟度:次日回访只算 assigned_at 已经过完次日的人
--     (DATE(assigned_at) <= CURDATE() - INTERVAL 2 DAY),未成熟的不进分母。
--     其余指标用全部人做分母。
--   · 到手收入:price_usd × COALESCE(takehome_percentage, 0.85),
--     environment='PRODUCTION',event_type 三种购买。与「大客户与取消」一致。
--   · city 号和「注册超 2 天才第一次建能量账户的老号」服务端就没写进分组表,
--     所以分母天然排掉了它们,这里不用再过滤。
--
-- 🛑 **7 天 / 14 天收入这次没有做成列** —— 实验 11-25 才开跑,队列没成熟,
--    现在出列只会是空值或误导。满 7 天(约 12-02)之后再加。

WITH arm_cohort AS (                     -- 队列:进了实验的人,一人一行
    SELECT  start_arm.user_id                                        AS user_id,
            start_arm.arm                                            AS arm,
            start_arm.start_energy                                   AS start_energy,
            CASE WHEN COALESCE(start_arm.app_source, '') = 'web'
                 THEN '网页 Web' ELSE 'App' END                      AS surface,
            start_arm.assigned_at                                    AS assigned_at,
            CASE WHEN DATE(start_arm.assigned_at) <= CURDATE() - INTERVAL 2 DAY
                 THEN 1 ELSE 0 END                                   AS day1_mature
    FROM soul_map.soulmap_energy_start_arm AS start_arm
),
user_message_count AS (                  -- 每人发了多少条(排掉默认助手的开场白)
    SELECT  chat.user_id                                             AS user_id,
            COUNT(*)                                                 AS user_messages
    FROM soul_map.soulmap_chat_history AS chat
    INNER JOIN arm_cohort ON arm_cohort.user_id = chat.user_id
    WHERE chat.role = 'user'
      AND COALESCE(chat.host_id, '') NOT LIKE 'reception%'
    GROUP BY chat.user_id
),
returned_next_day AS (                   -- 分组次日开过 App 的人
    -- CTE 输出的列保留原排序规则,所以在这里就转好,外层 join 才不会再撞
    SELECT  DISTINCT launch.user_id COLLATE utf8mb4_unicode_ci       AS user_id
    FROM soul_map.soulmap_app_launch AS launch
    -- ⚠️ 显式 COLLATE:app_launch.user_id 是 utf8mb4_0900_ai_ci,
    --    start_arm / chat_history 是 utf8mb4_unicode_ci,直接 = 会报 1267
    INNER JOIN arm_cohort
            ON arm_cohort.user_id = launch.user_id COLLATE utf8mb4_unicode_ci
    WHERE DATE(launch.add_on) = DATE(arm_cohort.assigned_at) + INTERVAL 1 DAY
),
takehome_by_user AS (                    -- 分组之后的购买,到手口径与「大客户与取消」一致
    SELECT  CAST(event_log.user_id AS CHAR) COLLATE utf8mb4_unicode_ci AS user_id,
            SUM(event_log.price_usd
                * COALESCE(event_log.takehome_percentage, 0.85))     AS takehome_usd
    FROM soul_map.subscription_event_log AS event_log
    -- ⚠️ subscription_event_log.user_id 是 int,CAST 出来的排序规则跟连接走
    --    (本地 0900_ai_ci / Metabase unicode_ci),所以必须显式 COLLATE
    INNER JOIN arm_cohort
            ON arm_cohort.user_id = CAST(event_log.user_id AS CHAR) COLLATE utf8mb4_unicode_ci
    WHERE event_log.environment = 'PRODUCTION'
      AND event_log.event_type IN ('NON_RENEWING_PURCHASE', 'INITIAL_PURCHASE', 'RENEWAL')
      AND event_log.price_usd > 0
      AND event_log.event_at >= CONVERT_TZ(arm_cohort.assigned_at, '+08:00', '+00:00')
    GROUP BY CAST(event_log.user_id AS CHAR) COLLATE utf8mb4_unicode_ci
)
SELECT  arm_cohort.arm                                               AS arm,
        arm_cohort.surface                                           AS surface,
        MIN(arm_cohort.start_energy)                                 AS start_energy,
        COUNT(*)                                                     AS users,
        ROUND(SUM(COALESCE(user_message_count.user_messages, 0) >= 5)
              / COUNT(*), 4)                                         AS msg5_rate,
        ROUND(SUM(COALESCE(user_message_count.user_messages, 0) >= 10)
              / COUNT(*), 4)                                         AS msg10_rate,
        ROUND(SUM(COALESCE(user_message_count.user_messages, 0) >= 20)
              / COUNT(*), 4)                                         AS msg20_rate,
        SUM(arm_cohort.day1_mature)                                  AS day1_denominator,
        ROUND(SUM(arm_cohort.day1_mature
                  AND returned_next_day.user_id IS NOT NULL)
              / NULLIF(SUM(arm_cohort.day1_mature), 0), 4)           AS return_d1_rate,
        SUM(takehome_by_user.user_id IS NOT NULL)                    AS payers,
        ROUND(SUM(takehome_by_user.user_id IS NOT NULL)
              / COUNT(*), 4)                                         AS pay_rate,
        ROUND(SUM(COALESCE(takehome_by_user.takehome_usd, 0)), 2)    AS takehome_usd,
        ROUND(SUM(COALESCE(takehome_by_user.takehome_usd, 0))
              / COUNT(*), 4)                                         AS takehome_per_user,
        CONCAT(SUM(COALESCE(user_message_count.user_messages, 0) >= 5), ' / ', COUNT(*),
               ' 条5 · ',
               SUM(takehome_by_user.user_id IS NOT NULL), ' / ', COUNT(*),
               ' 付费')                                               AS numerator_over_denominator
FROM arm_cohort
LEFT JOIN user_message_count ON user_message_count.user_id = arm_cohort.user_id
LEFT JOIN returned_next_day  ON returned_next_day.user_id  = arm_cohort.user_id
LEFT JOIN takehome_by_user   ON takehome_by_user.user_id   = arm_cohort.user_id
GROUP BY arm_cohort.arm, arm_cohort.surface
ORDER BY arm_cohort.arm, arm_cohort.surface;

