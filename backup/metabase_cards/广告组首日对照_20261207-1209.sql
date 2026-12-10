-- ── 2026-12-03:整卡换服务端口径(队列 + D1 回访 + 广告组都改 app_launch)──────
--   【改了什么】`host.firebase_event` 这一侧全部拿掉:
--      队列   `first_open` 设备            → `soulmap_app_launch` 全时段首次上报
--      D1回访 次日有 `session_start`        → 次日有 `app_launch` 行
--      广告组 `attribution_received.$.type` → `app_launch.adgroup`(格式相同,解析逻辑原样复用)
--      账号   埋点 `uid`                    → `app_launch.user_id`
--   🛑 分子(首条 / 5+轮 / 10+轮)**本来就在服务端**(`soulmap_session` + `soulmap_session_state`,
--      2026-11-04 改的),这次没碰。
--   【设备键】`COALESCE(app_instance_id, 'dev:'+device_id)`,先按 device_id 归一再按键聚合
--      —— 与卡 326「新用户数」、卡 324「日活跃用户数」**完全一致**,三张卡的新设备口径同源。
--   【为什么】① 埋点 T+1,当天看不到;服务端实时(12-03 当天已有 227 台)。
--            ② 埋点看不到拿不到 Firebase 身份的设备,见卡 326 卡头(实测 11-24~26 共 758 台)。
--            ③ 耗时 60.6s → 39.4s,不再扫 firebase_event。
--   【实测:各列同比例上升,比率基本不动】
--      new_users      8,709 → 10,185  1.17x
--      first_message  5,834 →  6,539  1.12x   首条率 66.99% → 64.20%
--      turns_5plus    4,093 →  4,538  1.11x   5+轮率 47.00% → 44.56%
--      turns_10plus   3,014 →  3,339  1.11x
--      retained_d1    1,218 →  1,422  1.17x   **D1 率 13.98% → 13.96%,几乎不动**
--      行数 305 → 386,adgroup 取值 35 → 47(服务端归因覆盖更全)
--      ⇒ **D1 率不动**说明「次日有 app_launch」和「次日有 session_start」在群体层面等价。
--      ⇒ 首条 / 5+轮的比率降 2~2.4pp:多出来那 17% 设备的转化确实略低,不是口径错。
--   🛑 **跨 2026-12-03 本卡的绝对数不可比**(整体高约 17%),比率可比但有 2pp 级的台阶。
--   🛑 本卡 12-02 刚改过 `adgroup` 解析,**连着两天都有改动** —— 翻历史截图要同时看这两条。
--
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
WITH device_map AS (                   -- device_id → 稳定设备键(与卡 326 / 324 完全一致)
  SELECT    launch.device_id,
            COALESCE(
              MIN(NULLIF(launch.app_instance_id, '')) COLLATE utf8mb4_unicode_ci,
              CONCAT('dev:', launch.device_id)        COLLATE utf8mb4_unicode_ci
            )                                                AS device
  FROM      soul_map.soulmap_app_launch AS launch
  WHERE     launch.device_id IS NOT NULL
    AND     launch.device_id <> ''
  GROUP BY  launch.device_id
),
device_profile AS (                    -- 设备键 × 全时段首次上报 + 广告组 + 账号
  SELECT    device_map.device,
            DATE(MIN(launch.add_on))                         AS install_date,
            MIN(NULLIF(launch.adgroup, ''))                  AS attribution_ad_group,
            MAX(CAST(NULLIF(launch.user_id, '') AS UNSIGNED)) AS account_id
  FROM      soul_map.soulmap_app_launch AS launch
  JOIN      device_map
         ON device_map.device_id = launch.device_id
  GROUP BY  device_map.device
),
daily_active AS (                      -- 日 × 设备键(去重),用来判 D1 回访
  SELECT    DISTINCT DATE(launch.add_on)                     AS active_date,
            device_map.device
  FROM      soul_map.soulmap_app_launch AS launch
  JOIN      device_map
         ON device_map.device_id = launch.device_id
  WHERE     launch.add_on >= CURDATE() - INTERVAL 30 DAY
),
new_device_cohort AS (                 -- 每台新设备一行:装机日 + 广告组 + 账号映射
  SELECT    profile.device                                   AS device_id,
            profile.install_date,
            -- 解析与 2026-12-02 完全相同:名字取括号前完整段,ID 单独成列
            COALESCE(NULLIF(TRIM(SUBSTRING_INDEX(profile.attribution_ad_group,' (',1)),''),
                     'others')                               AS adgroup,
            CASE WHEN profile.attribution_ad_group LIKE '%(%)%'
                 THEN NULLIF(SUBSTRING_INDEX(
                      SUBSTRING_INDEX(profile.attribution_ad_group,'(',-1),')',1),'')
            END                                              AS adgroup_id,
            profile.account_id
  FROM      device_profile AS profile
  WHERE     profile.install_date >= CURDATE() - INTERVAL 30 DAY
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
         MAX(CASE WHEN next_day.device IS NOT NULL THEN 1 ELSE 0 END)    AS retained_day1
  FROM new_device_cohort AS cohort
  LEFT JOIN daily_active AS next_day                    -- 次日有没有再启动
         ON next_day.device      = cohort.device_id
        AND next_day.active_date = cohort.install_date + INTERVAL 1 DAY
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
