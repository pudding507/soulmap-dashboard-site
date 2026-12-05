-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║ 🛑 2026-10-29 补断点:10-28 18:22 搜索排序全量重排,只影响 `search` 这一档   ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--   台账 §2.0 / 产品玩法 §8.3.2:**2026-10-28 18:22** 起搜索结果按角色打分重排
--   (`catalogue.search.showcase.pct=100`,`policy_version=catalogue_search_algo_showcase_v1`),
--   **全量上线,不留对照组** ⇒ 只能前后对比:前 10-14~10-27,后 10-29 起。
--   台账存的基线:**搜索后第 1 位点击率 31.5% / 第 2 位起 3.3~5.3%**;
--   点进去聊满 10 句 第 1 位 53.8% / 第 2 位起 26.3%。
--
--   🛑 **影响范围只有 `sub_tab='search'` 这一档** —— all / everyday / fantasy / foryou
--      的排序没动,那几档跨 10-28 可以照常比。
--   🛑 本卡按 **天 × sub_tab** 出行,SQL 里的窗口是 `PARTITION BY date, sub_tab`,
--      **不会跨天汇总**,所以切点不会被 SQL 自己抹平;要当心的是读的人把 30 天平着看。
--   🛑 另一个更早的切点:**10-26 15:14 换语义搜索**(产品玩法 §8.3.1),
--      它换的是召回集合,`search` 档的位次分布在 10-26 前后同样不可比。
--
-- 点击位次分布 · Click Position Distribution · 近30天按天 × 子tab × 位次档 · 长表
-- 输出形状:date | dimension | dimension_value | numerator | denominator
--   dimension       = 子 tab(= 渲染器的选项卡):foryou / all / new_this_week / try_different
--   dimension_value = 位次档(= 线):位0-4 / 位5-9 / 位10-29 / 位30-59 / 位60+
--   numerator       = 该档当天的点击数;denominator = 该 tab 当天的总点击数 ⇒ 比值 = 点击占比
--   ⇒ 回答:用户点的卡在列表里有多靠前,以及推荐 tab 与字母序 tab 的点击深度差异
-- 源:host.firebase_event · 只用 card_tap,限 card_type='character'
--   ⚠️ 单次扫描:分档在 GROUP BY 里做,分母用窗口函数在结果集上算,不二次扫表。
--
-- ═══ 2026-09-01 新建,取代「Discover_character position ctr」(该卡同日废弃)═══
-- 原卡算 CTR = card_tap / card_impression 按 position 分组。它已无法回答自己的问题,三个原因叠加:
--   ① 2.8.0(8/22 放量)起 Discover 拆成四个子 tab,而 card_impression **只挂在「静态 All 网格」
--      一个 FlatList 上**、card_tap 覆盖四个 tab ⇒ 分子分母不是同一个盘子。
--      实测 CTR 由 8/21 的 3.3% 虚高到 8/30 的 44.8%,且仍在涨。
--   ② position 的取值域四个 tab 完全不同(实测 8/28–8/30:all 0~137 · foryou 0~306 ·
--      new_this_week 1~218 · try_different 0~136)⇒ 混算之后「位3」不是同一个东西。
--   ③ 即使限定到 All tab,**该列表实测仍是字母序**(8/30 位0 主流为 adela_、位1 为 adeola_,
--      皆 a 开头)⇒ position 与角色身份近乎一一对应,量出来的是「首字母效应」而非「位置效应」;
--      且 position 会随 tile 筛选重置,跨筛选条件不可比。
-- 真正带推荐位次含义的是 foryou,但它**没有曝光数据** —— 客户端在发、服务端拒收
--   (catalogue_events_health 实测 status=server_disabled、submitted 1~7、accepted=0)⇒ 算不出 CTR。
-- ⇒ 本卡改为**只用点击侧**:分子分母同为 card_tap,完全不碰曝光,四个 tab 都能算,
--   不受上述任一问题影响。等 foryou 曝光打通后另建 CTR 卡,不要在本卡上恢复 CTR。
--
-- ⚠️ 原卡的两条历史记录一并结清:
--   · 「位2 稳定 17~18%、是全站 3.6~4.2% 的 4 倍、四天不波动」—— 该异常在 all tab 内已不存在
--     (8/26 起实测 位0 4.3% / 位1 6.4% / 位2 7.6% / 位3 3.9% / 位4 7.6%,位2 与邻位同量级)。
--     原观测出自 8/15–8/18 的 2.7.x 单列表时代,属当时的真实现象,不必再追。
--   · 「渲染器 only=[0..9] 把位10~49 整批丢弃」—— 实测丢掉的是 35% 的曝光
--     (位0-9 曝光 6,238 vs 位10+ 合计 3,351),且位置效应本身非单调
--     (位0-9 5.4% / 位10-29 6.9% / 位30-59 4.2% / 位60+ 4.6%)。本卡改用分档,不再丢弃。
--
-- ⚠️ sub_tab 字段自 2.8.1 起才有,覆盖率:8/23 0% → 8/24 8.2% → 8/25 70.2% → 8/26 起 ≥90%。
--    取不到该字段的行归入 '(pre-2.8.0)' 一档,不与四个 tab 混算。
--    因此 8/22–8/25 这段会同时出现 '(pre-2.8.0)' 与真 tab,属预期,不是抓数故障。
--
-- 实测(8/26–8/30 累计,点击占比):
--   foryou         3,157 次  位0-4 41.7% · 位5-9 19.0% · 位10-29 23.6% · 位30-59 10.7% · 位60+ 4.9%
--   all              457 次  位0-4 49.7% · 位5-9 11.6% · 位10-29 30.6% · 位30-59  5.9% · 位60+ 2.2%
--   new_this_week    286 次  位0-4 53.1% · try_different 265 次  位0-4 51.7%
--   ⚠️ foryou 的点击比 all **更分散**(平均位次 15.5 vs 10.8),但 foryou 的列表也更长
--      (最大位次 306 vs 103)。两者**不可直接对比"推荐准不准"**,只能各自看随时间的变化。
WITH taps_per_bucket AS (
  SELECT STR_TO_DATE(event_date, '%Y%m%d')                            AS date,
         COALESCE(NULLIF(params ->> '$.sub_tab', ''), '(pre-2.8.0)')  AS sub_tab,
         CASE
           WHEN CAST(params ->> '$.position' AS SIGNED) BETWEEN 0  AND 4  THEN '位0-4'
           WHEN CAST(params ->> '$.position' AS SIGNED) BETWEEN 5  AND 9  THEN '位5-9'
           WHEN CAST(params ->> '$.position' AS SIGNED) BETWEEN 10 AND 29 THEN '位10-29'
           WHEN CAST(params ->> '$.position' AS SIGNED) BETWEEN 30 AND 59 THEN '位30-59'
           ELSE '位60+'
         END                                                          AS position_bucket,
         COUNT(*)                                                     AS taps
  FROM host.firebase_event
  WHERE event_name = 'card_tap'
    AND params ->> '$.card_type' = 'character'
    AND params ->> '$.position' IS NOT NULL
    AND event_date >= DATE_FORMAT(CURDATE() - INTERVAL 30 DAY, '%Y%m%d')
  GROUP BY date, sub_tab, position_bucket
)
SELECT date                                              AS date,
       sub_tab                                           AS dimension,
       position_bucket                                   AS dimension_value,
       taps                                              AS numerator,
       SUM(taps) OVER (PARTITION BY date, sub_tab)       AS denominator
FROM taps_per_bucket
ORDER BY date DESC, dimension, numerator DESC;

