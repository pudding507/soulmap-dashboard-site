-- 2026-12-08 新建：Hannah 的 A 类广告前段，先覆盖 Divya Product、Divya secondq 和 Tanya 三个 Meta App 广告组。
-- 一行是装机日与广告组 ID。候选日期从 2026-12-04 起，滚动取最近 30 个完整新加坡日。
-- 沿用卡 376 的稳定设备键和全时段首次启动。只用装机日上报的广告组 ID 归因；
-- 装机日同时命中多个在范围内的组时剔除，避免同一设备重复计入。无可关联账号仍保留在分母。
-- 消息取装机当天首次启动后真实用户发给官方角色的记录，按启动记录的账号回连。
-- 消息只有账号键；同一账号在多设备使用时，无法从消息判定物理发送设备。
-- 对应角色以广告组的 Divya / Tanya 映射及 host_key 前缀判定，独立于首页曝光和第一句话去向。
WITH report_window AS (
    SELECT DATE(UTC_TIMESTAMP() + INTERVAL 8 HOUR) AS today
),
target_ad_groups AS (
    SELECT '120249307207560025' AS adgroup_id, 'Divya Product' AS adgroup, 'divya' AS host_prefix
    UNION ALL SELECT '120249753096790025', 'Divya secondq', 'divya'
    UNION ALL SELECT '120249753107620025', 'Tanya', 'tanya'
),
device_map AS (
    SELECT launch.device_id,
           COALESCE(MIN(NULLIF(launch.app_instance_id, '')),
                    CONCAT('dev:', launch.device_id)) COLLATE utf8mb4_unicode_ci AS device
    FROM soul_map.soulmap_app_launch AS launch
    WHERE NULLIF(launch.device_id, '') IS NOT NULL
    GROUP BY launch.device_id
),
first_launch AS (
    SELECT device_map.device, MIN(launch.add_on) AS first_launch_at
    FROM device_map
    JOIN soul_map.soulmap_app_launch AS launch ON launch.device_id = device_map.device_id
    GROUP BY device_map.device
    HAVING MIN(launch.add_on) >= GREATEST('2026-12-04', (SELECT today - INTERVAL 30 DAY FROM report_window))
       AND MIN(launch.add_on) < (SELECT today FROM report_window)
),
first_day_launch AS (
    SELECT first_launch.device,
           first_launch.first_launch_at,
           NULLIF(launch.user_id, '') COLLATE utf8mb4_unicode_ci AS account_id,
           REGEXP_SUBSTR(launch.adgroup, '[0-9]{10,}(?=[)]$)') COLLATE utf8mb4_unicode_ci AS adgroup_id
    FROM first_launch
    JOIN device_map ON device_map.device = first_launch.device
    JOIN soul_map.soulmap_app_launch AS launch
      ON launch.device_id = device_map.device_id
     AND launch.add_on >= first_launch.first_launch_at
     AND launch.add_on < DATE(first_launch.first_launch_at) + INTERVAL 1 DAY
),
ad_cohort AS (
    SELECT first_day_launch.device,
           first_day_launch.first_launch_at,
           MIN(target_ad_groups.adgroup_id) AS adgroup_id
    FROM first_day_launch
    JOIN target_ad_groups ON target_ad_groups.adgroup_id = first_day_launch.adgroup_id
    GROUP BY first_day_launch.device, first_day_launch.first_launch_at
    HAVING COUNT(DISTINCT target_ad_groups.adgroup_id) = 1
),
device_accounts AS (
    SELECT DISTINCT ad_cohort.device, first_day_launch.account_id
    FROM ad_cohort
    JOIN first_day_launch ON first_day_launch.device = ad_cohort.device
    WHERE first_day_launch.account_id IS NOT NULL
),
device_talk AS (
    SELECT DATE(ad_cohort.first_launch_at) AS install_date,
           target_ad_groups.adgroup,
           ad_cohort.adgroup_id,
           ad_cohort.device,
           MAX(device_accounts.account_id IS NOT NULL) AS has_account,
           MAX(chat.id IS NOT NULL) AS has_talked,
           MAX(CASE
               WHEN LEFT(chat.host_id, CHAR_LENGTH(CONCAT('original:', target_ad_groups.host_prefix, '_')))
                    = CONCAT('original:', target_ad_groups.host_prefix, '_') THEN 1
               ELSE 0 END) AS has_talked_to_ad_host
    FROM ad_cohort
    JOIN target_ad_groups ON target_ad_groups.adgroup_id = ad_cohort.adgroup_id
    LEFT JOIN device_accounts ON device_accounts.device = ad_cohort.device
    LEFT JOIN soul_map.soulmap_chat_history AS chat
      ON chat.user_id = device_accounts.account_id
     AND chat.role = 'user'
     AND chat.host_id LIKE 'original:%'
     AND chat.add_on >= ad_cohort.first_launch_at
     AND chat.add_on < DATE(ad_cohort.first_launch_at) + INTERVAL 1 DAY
    GROUP BY install_date, target_ad_groups.adgroup, ad_cohort.adgroup_id, ad_cohort.device
)
SELECT install_date AS date,
       adgroup,
       adgroup_id,
       COUNT(*) AS new_users,
       SUM(has_account) AS linked_account_devices,
       SUM(has_talked) AS first_message,
       ROUND(SUM(has_talked) / COUNT(*), 4) AS first_message_rate,
       SUM(has_talked_to_ad_host) AS talked_to_ad_host,
       ROUND(SUM(has_talked_to_ad_host) / COUNT(*), 4) AS talked_to_ad_host_rate
FROM device_talk
GROUP BY install_date, adgroup, adgroup_id
ORDER BY date DESC, adgroup, adgroup_id

