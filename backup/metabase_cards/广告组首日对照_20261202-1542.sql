-- 🔴 2026-11-05 加 / 11-06 更正:本卡跨 **2026-11-02 ~ 11-05** 不可比(投放侧切点)
--   投放把 Meta 优化目标从 install 改成 purchase,**11-02 起分批切,11-05 才全部切完**
--   (按 Meta 导出的 Result indicator:11-02 两个 B 类先切 → 11-04 Sander/Yui → 11-05 五个齐)。
--   🛑 原注释写「11-03 一次性切」是错的,切点要按区间处理。
--   后果:
--     · 日装机 630~894 → 75~172(−89%);CPI 0.15~0.20 → 0.605 → 1.051(×7)
--     · 四个 campaign 11-03 当天同时归零 —— Meta 按新目标重新分配了流量,
--       所以本卡**分组的构成本身变了**,不只是量变少了
--   🛑 **这是改优化目标的定义性后果,不是这些素材 / 广告组变差了。**
--      同期当日成交充值 9/6/9/8 → 8/8 一笔没掉,每笔充值成本 25.99/39.43
--      仍落在切换前的波动区间(18.23~38.78)内。
--   ⇒ 读法:**11-02 之前 / 11-05 之后当成两段,中间四天是过渡不单独读**。
--      判断素材 / 广告组好坏只在同一段内横比,
--      跨段比的是两套不同的流量分配。
--   出处:`_已落地改动台账.md` 切点总表「11-03(投放侧)」· 飞书「Meta 广告核对」`Sq7CFh`
--
-- 🔴 2026-11-04 修「首条消息」:判据由埋点改为服务端轮数,这一列此前严重偏低。
--    埋点字典(11-04 版)把 `first_text_sent` 标为 **🛑 已下线 / 停发 / 作废** ——
--    全时段 23,228 次,**近 14 天只剩 6 次**。本卡原判据是
--    `first_text_sent` 或 `first_audio_sent`,文字那一半停发之后,
--    它实际上只在数「首条发的是语音」的人。
--    实测对照(每天命中的设备数,旧埋点判据 vs 真实发出消息的设备):
--      10-30 84 / 423 · 10-31 120 / 479 · 11-01 111 / 516 · 11-02 96 / 437
--    ⇒ **旧判据漏掉了七成五到八成**,`first_message_rate` 整条线都被压低。
--    【改法】不再读埋点,直接用本卡**已经在算**的 `first_day_max_turn`:
--    装机当天 `max_turn_count >= 1` 即「发过第一条」。
--    这样和同卡的 5+ 轮 / 10+ 轮**同源同天**,也不多扫一遍 firebase
--    (换 `message_send_result` 试过,30 天窗要取 params,60 秒网关超时)。
--    🛑 **代价**:取不到账号的设备记「未达」、不从分母剔除 —— 与本卡 5+/10+ 轮的
--       既有处理完全一致,不是新引入的偏差。
--    🛑 **绝对数和比率会一次性跳高,翻 11-04 以前的历史截图对不上就是这个原因。**
WITH device_daily_events AS (          -- 单次扫描:每设备每天一行
  SELECT user_pseudo_id                                    AS device_id,
         STR_TO_DATE(event_date, '%Y%m%d')                 AS event_day,
         MAX(event_name = 'first_open')                    AS has_first_open,
         MAX(event_name = 'session_start')                 AS has_session_start,
         MIN(CASE WHEN event_name = 'attribution_received'
                  THEN params ->> '$.type' END)            AS attribution_ad_type,
         MAX(CASE WHEN uid <> '' AND uid IS NOT NULL
                  THEN CAST(uid AS UNSIGNED) END)          AS account_id
  FROM host.firebase_event
  WHERE event_name IN ('first_open','session_start','attribution_received')   -- 见头部 09-08:不加这行索引用不上
    AND event_date >= DATE_FORMAT(CURDATE() - INTERVAL 30 DAY, '%Y%m%d')
  GROUP BY device_id, event_day
),
new_device_cohort AS (                 -- 每台新设备一行:装机日 + 广告主题 + 账号映射
  SELECT device_id,
         MIN(CASE WHEN has_first_open THEN event_day END)  AS install_date,
         COALESCE(NULLIF(SUBSTRING_INDEX(
             SUBSTRING_INDEX(MIN(attribution_ad_type),' (',1),'_',-1),''),'others') AS adgroup,
         MAX(account_id)                                   AS account_id
  FROM device_daily_events
  GROUP BY device_id
  HAVING install_date IS NOT NULL
),
first_day_max_turn AS (                -- 每账号【每天】会话的最高轮数(窗口与 cohort 对齐 30 天)
  SELECT CAST(session.user_id AS UNSIGNED) AS account_id,
         DATE(session.add_on)              AS session_date,
         MAX(session_state.turn_count)     AS max_turn_count
  FROM soul_map.soulmap_session AS session
  JOIN soul_map.soulmap_session_state AS session_state
    ON session_state.session_id = session.session_id
  WHERE session.add_on >= CURDATE() - INTERVAL 30 DAY
  GROUP BY account_id, session_date
),
device_metric AS (                     -- 每台新设备一行:四个指标的 0/1
  SELECT cohort.install_date AS date, cohort.adgroup, cohort.device_id,
         -- 🔴 2026-11-04:改走服务端轮数,见卡头。和下面 5+/10+ 轮同一个来源、同一天。
         MAX(CASE WHEN COALESCE(turn_stats.max_turn_count, 0) >= 1  THEN 1 ELSE 0 END) AS reached_first_message,
         MAX(CASE WHEN COALESCE(turn_stats.max_turn_count, 0) >= 5  THEN 1 ELSE 0 END) AS reached_5plus_turns,
         MAX(CASE WHEN COALESCE(turn_stats.max_turn_count, 0) >= 10 THEN 1 ELSE 0 END) AS reached_10plus_turns,
         MAX(CASE WHEN DATEDIFF(same_day.event_day, cohort.install_date) = 1
                   AND same_day.has_session_start = 1 THEN 1 ELSE 0 END) AS retained_day1
  FROM new_device_cohort AS cohort
  JOIN device_daily_events AS same_day ON same_day.device_id = cohort.device_id
  LEFT JOIN first_day_max_turn AS turn_stats            -- 设备取不到账号 ⇒ 轮数为 NULL ⇒ 记「未达」不剔除
         ON turn_stats.account_id   = cohort.account_id
        AND turn_stats.session_date = cohort.install_date
  GROUP BY cohort.install_date, cohort.adgroup, cohort.device_id
)
SELECT date                                                             AS date,
       adgroup                                                          AS adgroup,
       COUNT(*)                                                         AS new_users,
       SUM(reached_first_message)                                       AS first_message,
       ROUND(SUM(reached_first_message) / COUNT(*), 4)                  AS first_message_rate,
       SUM(reached_5plus_turns)                                         AS turns_5plus,
       ROUND(SUM(reached_5plus_turns) / COUNT(*), 4)                    AS turns_5plus_rate,
       SUM(reached_10plus_turns)                                        AS turns_10plus,
       ROUND(SUM(reached_10plus_turns) / COUNT(*), 4)                   AS turns_10plus_rate,
       SUM(retained_day1)                                               AS retained_d1,
       ROUND(SUM(retained_day1) / COUNT(*), 4)                          AS retention_d1_rate
FROM device_metric
GROUP BY date, adgroup
ORDER BY date DESC, new_users DESC;

