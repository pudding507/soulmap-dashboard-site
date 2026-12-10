-- 2026-12-07 新建：展示 SoulMap 的 Meta 报表花费与安装成本，覆盖以入库数据为准。
-- 一行 = Meta 报表日 × 平台 × 账户币种。无记录的日期不补 0。
-- 日期沿用广告账户报表日。新加坡当天的记录标为进行中，历史日期也可能回补。
-- CPI 分母为 Meta 报表安装，安装为 0 时留空。
WITH report_window AS (
  SELECT DATE(UTC_TIMESTAMP() + INTERVAL 8 HOUR) AS today
)
SELECT ad_cost.report_date AS date,
       ad_cost.platform,
       ad_cost.currency,
       SUM(ad_cost.spend) AS spend,
       SUM(ad_cost.impressions) AS impressions,
       SUM(ad_cost.clicks) AS clicks,
       SUM(ad_cost.installs) AS meta_installs,
       SUM(ad_cost.spend) / NULLIF(SUM(ad_cost.installs), 0) AS cost_per_install,
       CASE WHEN ad_cost.report_date = report_window.today THEN '●' END AS in_progress
FROM host.meta_ad_cost_daily AS ad_cost
CROSS JOIN report_window
WHERE ad_cost.product = 'SoulMap'
  AND ad_cost.report_date BETWEEN report_window.today - INTERVAL 29 DAY AND report_window.today
GROUP BY ad_cost.report_date, ad_cost.platform, ad_cost.currency, report_window.today
ORDER BY date DESC, ad_cost.platform, ad_cost.currency

