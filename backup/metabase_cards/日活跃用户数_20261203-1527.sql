WITH perday AS (
  SELECT user_pseudo_id AS device, event_date,
    MAX(event_name='session_start')                                            AS is_active,
    MAX(event_name='first_open')                                               AS had_open,
    MIN(CASE WHEN event_name='attribution_received' THEN params->>'$.pf'   END) AS pf_d,
    MIN(CASE WHEN event_name='attribution_received' THEN params->>'$.type' END) AS type_d,
    MIN(country)                                                                AS country_d
  FROM host.firebase_event
  WHERE event_name IN ('session_start','first_open','attribution_received')   -- 见头部 09-08:不加这行索引用不上
    AND event_date >= DATE_FORMAT(CURDATE()-INTERVAL 30 DAY,'%Y%m%d')
  GROUP BY user_pseudo_id, event_date
),
w AS (
  SELECT *,
    MIN(CASE WHEN had_open THEN event_date END) OVER (PARTITION BY device) AS install_date,
    MIN(pf_d)      OVER (PARTITION BY device) AS pf,
    MIN(type_d)    OVER (PARTITION BY device) AS type,
    MIN(country_d) OVER (PARTITION BY device) AS country
  FROM perday
)
SELECT
  STR_TO_DATE(event_date,'%Y%m%d') AS date,
  CASE WHEN install_date = event_date THEN 'new' ELSE 'returning' END AS user_type,
  CASE WHEN pf LIKE '%Organic%'   THEN 'Organic'
       WHEN pf LIKE '%Google%'    THEN 'Google'
       WHEN pf LIKE '%Facebook%' OR pf LIKE '%Instagram%'
         OR pf IN ('fb','meta')   THEN 'Facebook'
       WHEN pf LIKE '%TikTok%' OR pf IN ('tt','tiktok') THEN 'TikTok'
       WHEN pf IS NULL           THEN 'others'
       ELSE pf END  AS source,
  COALESCE(NULLIF(SUBSTRING_INDEX(SUBSTRING_INDEX(type,' (',1),'_',-1),''),'others')  AS adgroup,
  COALESCE(country,'others')                               AS country,
  COUNT(DISTINCT device)                                   AS value
FROM w
WHERE is_active = 1
GROUP BY event_date, user_type, source, adgroup, country
ORDER BY date DESC;

