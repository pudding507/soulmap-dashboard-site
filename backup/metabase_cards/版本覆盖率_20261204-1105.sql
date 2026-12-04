-- ═══ 🛑 2026-10-20:换成顶层 `version` 列 + 加 event_name 过滤 ═══
--   原写法两个问题:
--   ① 取版本用 `params ->> '$.app_version'`,并且 `WHERE ... IS NOT NULL`。
--      实测近 7 天:**这个参数只有自定义事件带**(app_open / paywall_viewed / sp_step /
--      greeting_check 都是 100%),**Firebase SDK 自动事件一个都不带**
--      (session_start / screen_view / first_open / user_engagement 全是 0%)。
--      ⇒ 那个 IS NOT NULL 等于把分母缩成「当天发过自定义事件的设备」,**不是日活设备**,
--        而且偏向回访用户(app_open 是非首次打开)。卡名写的是「当天活跃设备」,对不上。
--      ⇒ 改用顶层 `version` 列,实测**近 7 天 100% 有值**。同 378 卡头 2026-09-07 ④ 的结论。
--   ② 没有 `event_name` 过滤 ⇒ 用不上 idx_event_name_date、全表扫。
--      实测这条查询跑 290 秒还没回。改成只扫 session_start(日活的权威口径,同 324 DAU 卡)。
--   影响:分母变大且口径变正;**改前改后的绝对数不可比**,占比大体可比。
--   这张卡同时就是「3.7.2 放量进度」要的东西,不必另建卡。
-- 【展示形式】**图形**(Pages 上是 rate 类型,百分比构成图)。两个理由:
--   ① 版本分布是**构成关系**,各版本占比加起来是 100% —— 构成图能一眼看出放量推进到哪,
--      换成表格要逐行心算占比;
--   ② 绝对数没丢,`devices` / `daily_active_devices` 两列仍在,要核实数量时展开看表。
--   🛑 **不要改成折线**:折线会把「当日活跃设备总数」这个分母的变化藏起来,
--      放量期间分母每天在动,只看占比线会误判。
WITH device_day_version AS (           -- 每设备每天一个版本(取当天最高版本号的数值编码)
  SELECT event_date, user_pseudo_id,
         MAX(CAST(SUBSTRING_INDEX(app_version, '.', 1) AS UNSIGNED) * 1000000
           + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(app_version, '.', 2), '.', -1) AS UNSIGNED) * 1000
           + CAST(SUBSTRING_INDEX(app_version, '.', -1) AS UNSIGNED)) AS version_key
  FROM (
    SELECT event_date, user_pseudo_id, NULLIF(version, '') AS app_version
    FROM host.firebase_event
    WHERE event_name = 'session_start'          -- 🛑 必须留:不加用不上索引,全表扫
      AND event_date >= DATE_FORMAT(CURDATE() - INTERVAL 30 DAY, '%Y%m%d')
      AND NULLIF(version, '') IS NOT NULL
      AND version REGEXP '^[0-9]+\\.[0-9]+\\.[0-9]+$'   -- 滤掉 okhttp/4.12.0 这类非 App 版本串
  ) AS raw_events
  GROUP BY event_date, user_pseudo_id
),
latest_versions AS (                   -- 最新的 8 个版本(按版本号数值降序)
  SELECT DISTINCT version_key FROM device_day_version ORDER BY version_key DESC LIMIT 8
)
SELECT
  STR_TO_DATE(event_date, '%Y%m%d')                                AS date,
  CASE WHEN version_key IN (SELECT version_key FROM latest_versions)
       THEN CONCAT(version_key DIV 1000000, '.',
                   (version_key MOD 1000000) DIV 1000, '.',
                   version_key MOD 1000)
       ELSE 'older' END                                            AS app_version,
  COUNT(*)                                                         AS devices,
  SUM(COUNT(*)) OVER (PARTITION BY event_date)                     AS daily_active_devices
FROM device_day_version
GROUP BY date, event_date, app_version
ORDER BY date DESC, devices DESC;

