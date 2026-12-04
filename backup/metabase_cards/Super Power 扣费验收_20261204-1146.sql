-- 验收_SuperPower扣费 · Acceptance — Super Power Charges
-- 2026-11-13 新建。出处:WW48 定稿 〇.8 待办 8(D-564)、团队包 P4 降本。
--
-- 【2026-11-13 改】加 `app_line` 一列(D-563:CityPLX 不再剔除,改成并列一列)。
--   实测 `source='power'` 的 18 个用户**全部是 SoulMap**,也没有那 9 个测试 / 沙盒号,
--   所以这一列目前恒为 SoulMap。加它是为了 CityPLX 哪天开了 Super Power 不会被静默混进来。
--
-- ═══ 这张卡回答什么 ═══
--   D-564 要求 Super Power 真的扣能量:**活动每条 2、研究 10 / 50**。
--   这张卡逐日按档位数笔数、人数、扣掉多少能量 —— 哪一档还是 0,就是还没上。
--
-- ═══ 🔴 2026-11-13 实测:三档只上了一档,是「部分达成」 ═══
--   | 档位 | 定稿 | 实测 |
--   |---|---|---|
--   | 活动 | 每条 2 | ✅ **已上线**,2026-11-10 14:08:56 第一笔,到 11-13 共 70 笔 / 18 人 |
--   | 研究 | 10 | ❌ **0 笔** |
--   | 研究 | 50 | ❌ **0 笔** |
--   🛑 定稿 〇.8 把待办 8 的状态写成「未开始」、第一节写「现在线上没扣」——
--      **这两句到 11-10 14:08 就过期了**,活动档已经在扣。引用定稿时要带上这个时点。
--   逐日:11-10 11 笔/4 人 · 11-11 11/4 · 11-12 35/7 · 11-13(到 16:45)13/4。
--
-- ═══ 🛑 口径 ═══
--   ① 判据是 `soulmap_energy_txn.source = 'power'`,**不看 `op`**(现在全是 `consume`,
--      但留出 `void` 冲正的可能,所以分档时用 `ABS(amount)`)。
--   ② 档位靠 `ABS(amount)` 认:2 = 活动,10 / 50 = 研究。**没有单独的「活动/研究」列** ——
--      如果以后两种价格撞到一起(比如研究也改成 2),这张卡就分不开了,届时要让服务端加一列。
--   ③ `created_at` 是 **SGT**,直接 DATE() 即可,不用 CONVERT_TZ。
--   ④ 能量扣减在 `soulmap_energy_txn` 里记成**正数** `amount`(实测 `consume` 的 amount = 2,
--      不是 -2)⇒ 不要自己加负号。`detail` 里是 `[{"lotId":…,"amount":2}]`,金额一致。
--   ⑤ 量很小(18 个用户),**分子 <10 的日子不要单独下结论**,看趋势即可。
--   ⑥ 2026-11-13 复核:近 45 天 `soulmap_energy_txn` 的 `source × op × amount` 全列了一遍,
--      `power` 只有 `consume / 2` 一种 —— 研究档 10 / 50 确实一笔都没有,不是被别的
--      `source` 记走了。
--
-- ═══ 不在这张卡里的 ═══
--   「进入前显示价格」(设计 S13–S14)是客户端的事,数据侧看不到,不在验收范围内。
--   A 类每条回复成本走另一条线(`战情室/WW48基线/每条回复成本.py`),不在这里重复。

SELECT
    DATE(energy_txn.created_at)                                                AS date,
    CASE WHEN COALESCE(u.app_source, '') = 'city' THEN 'CityPLX'
         ELSE 'SoulMap' END                                                    AS app_line,
    CASE ABS(energy_txn.amount)
         WHEN 2  THEN '活动 每条 2'
         WHEN 10 THEN '研究 10'
         WHEN 50 THEN '研究 50'
         ELSE CONCAT('其他 ', ABS(energy_txn.amount)) END                      AS charge_tier,
    COUNT(*)                                                                   AS charges,
    COUNT(DISTINCT energy_txn.user_id)                                         AS users,
    SUM(ABS(energy_txn.amount))                                                AS energy_spent
FROM soul_map.soulmap_energy_txn energy_txn
LEFT JOIN soul_map.user u
       ON u.id = CAST(energy_txn.user_id AS UNSIGNED)
WHERE energy_txn.source = 'power'
  AND energy_txn.created_at >= CURRENT_DATE - INTERVAL 30 DAY
GROUP BY DATE(energy_txn.created_at), app_line, charge_tier
ORDER BY date DESC, app_line, charge_tier

