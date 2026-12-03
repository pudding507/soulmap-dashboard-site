-- ── 2026-12-02:修 adgroup 列显示成日期 + 新增 adgroup_id ──────────────────
--   🔴 **这是个会静默并错的 bug,不只是显示难看。**
--   原解析按 '_' 取最后一段,而广告组名末尾正好是日期:
--     SM_TB_purchase_Female_IN_CH01_Lucien_20261102 (120249256333950025)
--     → 切出 '20261102'
--   近 30 天实测:**7,046 次曝光被并进「20261102」这一桶**,里面混着
--   Lucien / Divya / Yui 三个角色、IN 和 WW 两个市场、TA 和 TB 两类系列。
--   ⇒ 页面上看是一个广告组,实际是 **5 个**。拿它做投放对照会得出错的结论。
--
--   【改法】名字取括号前的完整段;括号里的 ID 单独成 `adgroup_id` 列。
--   🛑 **ID 才是唯一键**:近 30 天 79 个广告组 100% 带 ID,且实测 7 个广告组
--      **同名不同 ID**(Ad Set 会改名)⇒ 按名分组不是对照组。GROUP BY 已改成
--      `date, adgroup_id, adgroup`。
--
--   【等价性(同一时刻跑改前改后)】四个分子分母**一个没变**:
--     新设备 8845 · 首条 5866 · 5+轮 4081 · D1 1204,逐日也完全一致。
--     变的只有行数 188 → 312(被并掉的桶拆开了)。耗时 55.2s → 50.5s。
--   🛑 **跨 12-02 不要按 adgroup 比**:同一个名字前后不是同一群人
--      (「20261102」改前是 5 个组的合计,改后只是其中一个组)。
--
-- 【展示形式】**表格**,一行 = 装机日 × 广告组。四个理由:
--   ① 一行要并排读四个环节(首条消息 / 5+轮 / 10+轮 / D1 回访)的人数和比率,
--      八个数叠在折线上读不出来;
--   ② **分母每天每组都在动**(当天该广告组的新设备数,从 10 到 120 不等),
--      比率画成折线会把分母藏起来 —— 10 台设备的 50% 和 120 台的 50% 不是一回事;
--   ③ 广告组每天有十几到二十几个,折线会变成一团线;
--   ④ `adgroup` 和 `adgroup_id` 要**并排看**才能发现同名不同 ID 的组(实测有 7 对),
--      图上只能显示一个维度。
--   🛑 不要改成按广告组画趋势线 —— 广告组会改名,同一条线前后可能不是同一个组,
--      要看趋势请按 `adgroup_id` 筛单组。
--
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
         -- 🔴 2026-12-02:原来按 '_' 取最后一段,而广告组名末尾正好是日期
         --    (SM_TB_purchase_Female_IN_CH01_Lucien_20261102)⇒ 切出来是 '20261102',
         --    **不同广告组被并成一行**(近 30 天实测 7,046 次曝光并进「20261102」这一桶,
         --    里面混着 Lucien / Divya / Yui 三个角色、IN 和 WW 两个市场)。
         --    改成:名字取括号前的完整段,ID 单独成列。
         COALESCE(NULLIF(TRIM(SUBSTRING_INDEX(MIN(attribution_ad_type),' (',1)),''),
                  'others')                                AS adgroup,
         -- 🛑 ID 才是对广告组的唯一键:近 30 天 79 个广告组 100% 带 ID,
         --    且实测 7 个广告组**同名不同 ID**(Ad Set 会改名)⇒ 按名分组会静默并错。
         CASE WHEN MIN(attribution_ad_type) LIKE '%(%)%'
              THEN NULLIF(SUBSTRING_INDEX(
                   SUBSTRING_INDEX(MIN(attribution_ad_type),'(',-1),')',1),'')
         END                                               AS adgroup_id,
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
  SELECT cohort.install_date AS date, cohort.adgroup, cohort.adgroup_id, cohort.device_id,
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
  GROUP BY cohort.install_date, cohort.adgroup, cohort.adgroup_id, cohort.device_id
)
SELECT date                                                             AS date,
       adgroup                                                          AS adgroup,
       adgroup_id                                                       AS adgroup_id,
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
GROUP BY date, adgroup_id, adgroup
ORDER BY date DESC, new_users DESC;
