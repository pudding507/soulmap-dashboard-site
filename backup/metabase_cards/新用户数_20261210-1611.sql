-- ── 2026-12-03:换服务端口径 + 修 adgroup 显示成日期 + 新增 creative ──────────
--   【换源】埋点 host.firebase_event(first_open / attribution_received)
--        → 服务端 soul_map.soulmap_app_launch(+ soul_map.user 取 home_country)
--   【为什么】① 埋点 T+1 入库,当天看不到;服务端实时。
--            ② 本卡 render 侧 2026-09-29 就配了 by creative 切页,但线上 SQL 从来没有
--               creative 列 ⇒ 那个切页一直取不到数。素材只有服务端有。
--            ③ 顺带修掉和「广告组首日对照」(2026-12-02)同一个 adgroup 解析 bug。
--
--   【设备键】`COALESCE(app_instance_id, 'dev:' + device_id)`,**先按 device_id 归一,
--      再按这个键聚合**。两步都要:两个 device_id 可能映射到同一个 app_instance_id,
--      只按 device_id 数会把一台设备算成两台(实测每天多算 3~13 台)。
--      `app_instance_id` 就是 Firebase 的 user_pseudo_id(列注释写明),两边同一个标识;
--      `device_id` 填充 100%,用来兜住拿不到 app_instance_id 的设备。
--      🔴 **兜底这部分不是噪声,是埋点结构性看不到的真实设备。**
--         实测 11-24~11-26 有 **758 台设备从来没有 app_instance_id**(只有 9 台是同一
--         device_id 的其它行有),它们带正常投放归因(Off-Facebook Installs 234 台、
--         Instagram Installs、Organic),11-26 那 221 台里 **153 台是有账号的注册用户**,
--         network 里还有 `No User Consent` 这一类。没有 app_instance_id 就没有 Firebase
--         身份 ⇒ **埋点里根本不存在这批人**。
--      🛑 所以换源后本卡**系统性高于埋点版 0%~45%**。实测逐日(改后 ÷ 线上埋点版):
--         11-30 1.18 · 11-29 1.06 · 11-28 1.12 · 11-27 1.12 · 11-26 1.45 · 11-25 1.21
--         11-24 1.14 · 11-23 1.02 · 11-22 1.01 · 11-21 1.00 · 11-20 1.06
--         高出来的就是上面这批。差多少每天不一样,因为这批设备不是均匀出现的
--         (11-24~26 三天合计 758 台,其余日子每天只有 19~88 台)。
--      🛑 **不要只用 app_instance_id 当键** —— 那样只是把埋点的覆盖范围原样复制一遍
--         (实测 11-26 服务端 419 vs 埋点 419,一台不差,因为就是同一批设备)。
--
--   【国家】`user.home_country` 优先,拿不到用 `soulmap_app_launch.geo_country` 兜底。
--      出处 `_口径与陷阱.md` 第八·五节(2026-11-13 裁决):`home_country` 填充 99.99% 为
--      **首选**,`geo_country` 和它 **99.6% 一致**、可用。
--      🛑 **不要用 `app_launch.country`**(locale 自报,US 只有 7.3% 和 home_country 一致),
--         也不要用 `user.country_code`(商店地区,仅 47.5% 一致)。
--      实测近 30 天 10,424 台新设备:home_country 9,589(92.0%)· geo_country 兜底 675(6.5%)
--         · 都没有 160(1.5%)⇒ 合计覆盖 98.5%;两者都有的 9,589 台上一致率 99.68%。
--      🛑 本卡是**设备口径**,而 home_country 在 user 表上是**账号级** ——
--         近 30 天 8,645 台设备从没注册过账号,只能靠 geo_country。
--      🛑 `country` 列的取值从**国家全名**(India)变成 **ISO 两字母码**(IN)。
--         与 2026-11-27 改过源的那批卡(大客户与取消、分国家每能量到手)一致。
--
--   🛑 **跨 2026-12-03 这张卡的任何列都不要直接比。**
--
--   【已核过的前提】
--      ① CityPLX 没混进来:近 30 天 app_launch 设备按 user.app_source 拆,
--         city **0 台**、web 3 台,其余是 SoulMap(app_source NULL)或未注册。⇒ 不加 city 过滤。
--      ② 归因字段每设备稳定:近 30 天有非空归因的设备里,network 唯一的 10,049 台 / 2 个的 13 台;
--         adgroup+creative 都唯一的 8,942 台,只有 91 台两个 adgroup、26 台两个 creative。
--         ⇒ 取 MIN(非空) 是安全的。
--      ③ `network` 取值能被原来那套 source CASE 原样分类,一个字不用改:
--         Organic→Organic · Google Organic Search→Organic(%Organic% 排在 %Google% 前,对的)
--         Google Ads ACI→Google · Instagram/Facebook/Off-Facebook Installs→Facebook
--         TikTok SAN→TikTok · NULL→others · No User Consent→ELSE 透传
--      ④ `placement` 取值与埋点 pf 同形(都是 `Facebook Installs` 这种),列值不变。
--      ⑤ 每次启动会写多行(实测 46.6% 的启动同一秒写 2 行)⇒ **次数不可信,只用去重设备数**。
--      ⑥ 排序规则:`user.home_country` 是 utf8mb4_general_ci、app_launch 是 0900_ai_ci,
--         两者混用会报 1267 ⇒ 全部显式 COLLATE 到 utf8mb4_unicode_ci(= Metabase 连接)。
--
-- ── 历史 ──────────────────────────────────────────────────────────────────
-- 2026-09-09 加 placement 列:source 做平台归并(Meta 三版位合成 Facebook),会抹掉版位差异
--            (实测 Facebook Installs 英语一线 9.0% vs Off-Facebook 3.5%),故另出 pf 原值一列。
-- 2026-09-08 提速:补 `event_name IN (...)`,否则 09-08 新加的 (event_name,event_date) 索引用不上。
-- 2026-08-13 新用户改为按设备去重:first_open 在启动那一刻触发、此时还没有 uid,
--            按 uid 去重会漏掉 18% 从没注册的设备。
--
-- 【展示形式】折线图(line)。
--   一行 = 某一天 × source × placement × adgroup × creative × country 的**新设备数**。
--   ① 这是逐日趋势指标,折线最直观,看板已按 line 配了六个切页。
--   ② 维度列都是分组键,value 是唯一的度量 ⇒ 不需要表格并排看多列。
--   🛑 不要把它当「注册用户数」:分母是**设备**(装了就算),注册要少一截,
--      和「新用户投入率」那张卡的分母不是同一批人,不要互相相除。
--
-- 【口径】
--   新设备  = 该设备的**全时段**首次 app_launch 上报日落在近 30 天内。
--   🛑 用全时段 MIN,不是窗口内 MIN —— 每次启动都写一行,窗口内 MIN 不是安装时间。
--   归因    = 该设备所有上报行里最早的非空 network / adgroup / creative。

WITH device_map AS (           -- device_id → 稳定设备键(一台设备只有一个键)
  SELECT    launch.device_id,
            COALESCE(
              MIN(NULLIF(launch.app_instance_id, '')) COLLATE utf8mb4_unicode_ci,
              CONCAT('dev:', launch.device_id)        COLLATE utf8mb4_unicode_ci
            )                                                  AS device
  FROM      soul_map.soulmap_app_launch AS launch
  WHERE     launch.device_id IS NOT NULL
    AND     launch.device_id <> ''
  GROUP BY  launch.device_id
),
device_profile AS (           -- 设备键 × 全时段首次上报 + 归因 + 国家
  SELECT    device_map.device,
            MIN(launch.add_on)                                 AS first_launch_at,
            MIN(NULLIF(launch.network,  ''))                   AS attribution_network,
            MIN(NULLIF(launch.adgroup,  ''))                   AS attribution_ad_group,
            MIN(NULLIF(launch.creative, ''))                   AS attribution_creative,
            COALESCE(
              MIN(NULLIF(account.home_country, '')) COLLATE utf8mb4_unicode_ci,  -- 首选
              MIN(NULLIF(launch.geo_country,   '')) COLLATE utf8mb4_unicode_ci   -- 兜底
            )                                                  AS install_country
  FROM      soul_map.soulmap_app_launch AS launch
  JOIN      device_map
         ON device_map.device_id = launch.device_id
  LEFT JOIN soul_map.user               AS account
         ON account.id = launch.user_id
  GROUP BY  device_map.device
)
SELECT
  DATE(profile.first_launch_at)                                AS date,

  -- source:平台归并。%Organic% 必须排在 %Google% 之前,
  --   否则 Google Organic Search(自然搜索)会被算成 Google 投放。见 2026-08-10。
  CASE WHEN profile.attribution_network LIKE '%Organic%'       THEN 'Organic'
       WHEN profile.attribution_network LIKE '%Google%'        THEN 'Google'
       WHEN profile.attribution_network LIKE '%Facebook%'
         OR profile.attribution_network LIKE '%Instagram%'     THEN 'Facebook'
       WHEN profile.attribution_network LIKE '%TikTok%'        THEN 'TikTok'
       WHEN profile.attribution_network IS NULL                THEN 'others'
       ELSE profile.attribution_network END                    AS source,

  -- placement:network 原值,不做平台归并。见 2026-09-09。
  COALESCE(profile.attribution_network, 'others')              AS placement,

  -- adgroup / creative:名字取括号前的完整段,括号里的 ID 单独成列。
  --   🛑 不能按 `_` 取末段 —— 组名末尾正好是日期(..._Lucien_20261102),
  --      会把不同广告组并成「20261102」一桶。与「广告组首日对照」2026-12-02 同一个修法。
  --   🛑 creative 更不能取末段:实测有 `SoulMap_MV1_relationship` 这种主题在中间的命名。
  --   ⚠️ 名字会重复而 ID 不会(实测 `..._Purchase_1102` 和 `..._Purchase_1102 - Copy`
  --      是两个 ID),要看单条素材的趋势请按 `creative_id` 筛。
  COALESCE(NULLIF(TRIM(SUBSTRING_INDEX(profile.attribution_ad_group, ' (', 1)), ''),
           'others')                                           AS adgroup,
  CASE WHEN profile.attribution_ad_group LIKE '%(%)%'
       THEN NULLIF(SUBSTRING_INDEX(
              SUBSTRING_INDEX(profile.attribution_ad_group, '(', -1), ')', 1), '')
  END                                                          AS adgroup_id,

  COALESCE(NULLIF(TRIM(SUBSTRING_INDEX(profile.attribution_creative, ' (', 1)), ''),
           'others')                                           AS creative,
  CASE WHEN profile.attribution_creative LIKE '%(%)%'
       THEN NULLIF(SUBSTRING_INDEX(
              SUBSTRING_INDEX(profile.attribution_creative, '(', -1), ')', 1), '')
  END                                                          AS creative_id,

  COALESCE(profile.install_country, 'others')                  AS country,
  COUNT(*)                                                     AS value
FROM       device_profile AS profile
WHERE      profile.first_launch_at >= CURDATE() - INTERVAL 30 DAY
GROUP BY   date, source, placement, adgroup, adgroup_id, creative, creative_id, country
ORDER BY   date DESC, value DESC;
