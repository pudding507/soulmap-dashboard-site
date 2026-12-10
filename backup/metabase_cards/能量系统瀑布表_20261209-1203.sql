-- 🔴 2026-11-12:CityPLX 由「剔掉」改成「并列一栏」(D-563)。
--    多输出一列 `app_line`(CityPLX / SoulMap),并进 GROUP BY。
--    🛑 实测 CityPLX 用户在本卡依赖的表里 0 行,所以这一列现在只会出现 SoulMap;
--       这是口径统一,不是漏数。两条线相加 = 改之前的「全部」。
-- 🔴 2026-11-03 口径分母:新增 `能量用户 Energy Users` 一列 ——
--    🛑 **本卡的人数要除这一列,不要除 DAU、不要除当天新注册,更不要除实验分组的 arm='energy'。**
--    实测 `experiment_assignment_v1` 里 arm='energy' 共 4,060 人,其中只有 2,607 人
--    (**64.2%**)真的进了能量系统;拿分组当分母会把所有占比系统性压低约三分之一。
--    (control 组 997 人里**一个都没进**,这是符合设计的,不是漏数。)
--    定义:在 `soulmap_energy_account` 里有行 —— 客户端 build 带能量 **且** 服务端对他下发,
--    两个条件都满足服务端才会建这一行,所以它就是「真的在能量系统里」的服务端口径。
--    剔 CityPLX 和 9 个测试/沙盒号后,截至 2026-11-03 共 **2,634 人**,
--    其中上线(10-28 14:32:20)前注册的老用户只有 **36 人**,其余全是上线后的新注册。
--    🛑 **这是「截至当天累计在册」的存量分母,不是当天活跃数** —— 占比天然随天数走低,
--       要看当天活跃请拿本卡同一天各行的人数自己比。
--    🛑 **分母本身每天在变**:新注册里真正进能量的比例 10-29 **51.8%** → 10-30 71.9%
--    → 10-31 75.1% → 11-01 68.6% → 11-02 74.8% → 11-03 **79.3%**,还在爬。
--    ⇒ 跨天比占比时分子分母**两头都在动**,不要只盯分子。
-- 🔴 2026-11-02:内部测试号名单统一为 9 个 —— 原名单基础上加 74377 / 74592 / 71693 / 71826,
--    都是康在正式包里用安卓许可测试号买的(康 247 自报)。`environment='SANDBOX'`,
--    其中 71693 / 71826 各 1 次首购 + 6 次 5 分钟沙盒续费($12.99×7),不按 environment 过滤会凭空多出约 $182。
--    🛑 本次改动**不改变任何现有数字**(实测加不加这两个号,能量包都是 43 笔 / 25 人 / $41.76)——
--    它们没有能量流水,订阅金额本来就按 environment 排掉了。这是预防性统一,防以后漏。
-- 🔴 2026-10-31:名单补 `74640` —— Javier 的 10-20~10-30 完整 changelog §4
--    把它列为测试账号,§3(10-30 11:37)又写明「先在测试号 74640 上试」。
--    实测它在能量表里有数(txn 5 / lot 1 / trial_use 1),不剔会混进读数。
-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║ 🔴 2026-10-29:本卡不再是壳 —— 能量系统已于 2026-10-28 14:32:20 上线        ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--   建卡(10-27)时 `soulmap_energy_offer_event` 是 0 行,卡头原来写着
--   「现在为空是预期,不是取数坏了」—— **那句话从 10-28 起已经过时**。
--   实测 2026-10-29:L1 曝光 41 次 / 11 人、L1 接受 1、L2 接受 1。
--
--   【这次补的两件事】
--   ① **剔除**:建卡时表是空的,一条剔除都没写。现在加上 CityPLX、四个测试号,
--      以及**两个沙盒号 `74377` / `74592`** —— 后者那笔 `plan`/`subscription`
--      15,000 是沙盒订阅发的(2026-10-29 复核 `subscription.raw_payload` 的
--      `is_sandbox=true`),台账 §九十七 原记作「首个能量订阅」,**生产一笔都没有**。
--   ② **下界加 `2026-10-28 14:32:20`**:30 天窗在系统只活了两天的时候没有意义,
--      而且会把上线前可能存在的脏行捞进来。
--
--   🛑 **`arm` 这一列不是分桶对照**(产品玩法 §15.6):客户端要**同时**满足
--      「包里编译开关开」且「服务端下发这个用户走能量」才会出现能量界面,
--      **分到 `energy` 臂 ≠ 进了能量系统**。
--      ⇒ 这一列现在只能当「这个人在不在实验名单里」读,**不能拿两臂直接比**。
--   🛑 **能量漏斗的分母是「能量用户」,不是全部 3.9.0 设备。**
--
-- 能量系统瀑布表 · Energy Waterfall
-- 【展示形式】表格。一行 = 一天 × 档位(L1 / L2 / L3 / L4 / 订阅)。
--
-- 2026-10-27 新建,**这是壳**:`soulmap_energy_offer_event` 建卡时 **0 行**(表在生产,只是还没写数)。
--   🛑 零行是预期状态,不是取数坏了 —— 渲染侧已打开 `empty_ok`,卡会照常出,不计进页头的「缺 N」。
--   等能量系统上线当天就有数,不用再建一次。
--
-- ═══ ✅ 建卡时已经核过的三件 ═══
--   ① **九张 `soulmap_energy_*` 表全部在生产**(不只在 pre)。
--      `soulmap_energy_shadow_charge` 已有 **261,929 行**影子计费,`soulmap_energy_recall` 404 行,
--      其余(含 `soulmap_energy_offer_event`)为 0。
--   ② **`experiment_assignment_v1` 里 `energy_v1` 已经在分组**,2026-10-26 12:08 起。
--   ③ 🛑 **建卡时 SRM 正常**:control 90 / energy 365 = **19.8%**,设计值 20%。
--      分组偏了后面所有对比都不成立,**上线后每天先看这个数再看别的**。
--
-- ═══ 🛑 四条口径 ═══
--   ⑤ 🛑 **分母还没限定「新注册 × 新客户端」** —— 需求口径 ① 要的那个筛选
--      依赖注册时间 + 客户端 build 白名单,**白名单还没定**(`client_build` 列在表里但没有取值可参照)。
--      上线后要补上,不补的话旧客户端会混进来把每一格都稀释。
--   ⑥ 🛑 **需求里的「时间轴」(L1 看当天 / L2 第 2 天 / L3·L4·订阅 第 3~5 天)本卡没有内建** ——
--      本卡是**逐日 × 档位**的原始形态,那条时间轴是**读法**:看 L1 就看当天那行,
--      看 L3 就往后数 3~5 天。等上线有数、确认各档的实际节奏之后再决定要不要把窗口写死进 SQL。
--
--   ① **「看了没点」(`action='declined'`)才是「拒绝」**;
--      **`action='cancelled'` 是点了订阅、进了商店页、自己取消付款单,不算拒绝** ——
--      两者混在一起会把「不想要」和「想要但没付成」算成一回事。
--   ② **到达按人不按次**(`COUNT(DISTINCT user_id)`)。
--   ②b **付款单取消再按 `elapsed_ms` 拆「3 秒内 / 3 秒外」**(liwen 已加这一列)。
--      3 秒内关掉的,人根本没看商店页 —— 那更像误触或立刻反悔,
--      和「进去看了价格再退出来」是两回事,混在一起读不出是哪种。
--   ③ **分组表里的 `arm='energy'` ≠ 真的进了能量系统** —— 还要满足注册时间、客户端 build、国家三个条件。
--      **两组必须按同样的条件筛完再比**(liwen 483)。本卡只按分组拆,**筛选条件要等上线后补**。
--   ④ 🛑 **付款方式拿不到**:Play Billing 只告诉客户端「用户取消了」。
--      按付款方式拆的数(印度 61~77% / 沙特 80~93%)**只能看 Play Console 汇总**,库里做不出来。
--
-- 🔴 ═══ 印度 / 其它国家拆不开,这是已知缺口 ═══
--   需求要「印度和其它国家各一张表」。**服务端判国家用的是 `user_ip_log` 第一次登录 IP 的 GeoIP,
--   不是 `user.country_code`**(台账 86.1:抽查 8 个被 `country_code` 标成 GB/US 的号,服务端全判 IN)。
--   ⇒ 按 `country_code` 拆会**和服务端的规则对不上**。要拆得请服务端给 `user` 表补一列 IP 国家并回填。
--   **在那之前本卡不分国家**,宁可不拆也不给一个对不上的拆法。
--
-- 输出形状:date | app_line | tier | arm | reached_users | accepted_users
--          | declined_users | cancelled_users | cancelled_within_3s_users | accept_pct
WITH
energy_population AS (   -- 🔴 2026-11-03 新增:**真·能量用户**,本卡所有人数的分母
  -- 有 `soulmap_energy_account` 行 = 服务端真的给他开了能量账户
  -- (客户端 build 带能量 + 服务端对他下发,两个条件都满足才会有这一行)。
  SELECT ea.user_id,
         DATE(ea.started_at)                                       AS joined_date
  FROM   soul_map.soulmap_energy_account AS ea
  -- 剔除走数值侧比,不要 CAST(u.id AS CHAR),见「能量_每天进出」卡头那一段
  LEFT JOIN soul_map.`user` AS u ON u.id = CAST(ea.user_id AS UNSIGNED)
  WHERE  (u.id IS NULL OR u.id NOT IN (62412, 72048, 72382, 72462, 74640, 74377, 74592, 71693, 71826))
),
energy_base AS (         -- 逐日:当天新进能量系统的人 + 截至当天累计在册的人
  SELECT joined_date                                               AS base_date,
         COUNT(*)                                                  AS new_energy_users,
         SUM(COUNT(*)) OVER (ORDER BY joined_date)                 AS energy_users_cum
  FROM   energy_population
  GROUP  BY joined_date
),
offer_event AS (
  SELECT  DATE(oe.created_at)                                                    AS date,
          CASE WHEN u.app_source = 'city' THEN 'CityPLX' ELSE 'SoulMap' END      AS app_line,
          COALESCE(oe.tier, '(未标档位)')                                        AS tier,
          oe.user_id,
          oe.action,
          oe.elapsed_ms
  FROM    soul_map.soulmap_energy_offer_event AS oe
  -- 🔴 2026-10-29 新增剔除。建卡时表是空的,没加任何剔除;现在有数了必须加。
  --    🛑 走数值侧比,不要 CAST(u.id AS CHAR) —— 会报 Illegal mix of collations,
  --       而且本地 pymysql(0900_ai_ci)复现不出 Metabase(unicode_ci)的报错。
  LEFT JOIN soul_map.`user` AS u ON u.id = CAST(oe.user_id AS UNSIGNED)
  WHERE   oe.created_at >= GREATEST('2026-10-28 14:32:20',
                                    CURDATE() - INTERVAL 30 DAY)
    AND   (u.id IS NULL OR u.id NOT IN (62412, 72048, 72382, 72462, 74640, 74377, 74592, 71693, 71826, -- 测试号
                                        74377, 74592))              -- 🔴 两个沙盒号
),
arm_of_user AS (
  -- 🛑 `experiment_assignment_v1` 是 utf8mb4_unicode_ci,`soulmap_energy_offer_event` 是
  --    utf8mb4_0900_ai_ci,直接 join 报 1267。COLLATE 写在**派生表这一侧**(不是写在
  --    被 join 的列上),列不会变成表达式、索引还在。
  SELECT  a.analytics_user_key COLLATE utf8mb4_0900_ai_ci                        AS user_id,
          MAX(a.arm)                                                             AS arm
  FROM    soul_map.experiment_assignment_v1 AS a
  WHERE   a.experiment_id = 'energy_v1'
    AND   a.is_test = 0
  GROUP BY a.analytics_user_key
)
SELECT  oe.date,
        oe.app_line,
        oe.tier,
        COALESCE(au.arm, '(未分组)')                                             AS arm,
        COUNT(DISTINCT oe.user_id)                                               AS reached_users,
        -- 🔴 2026-11-03:分母 = 截至当天在册的真·能量用户,见卡头
        MAX(eb.energy_users_cum)                                                 AS energy_users,
        ROUND(100.0 * COUNT(DISTINCT oe.user_id)
                    / NULLIF(MAX(eb.energy_users_cum), 0), 1)                    AS reached_pct,
        COUNT(DISTINCT CASE WHEN oe.action = 'accepted'  THEN oe.user_id END)    AS accepted_users,
        COUNT(DISTINCT CASE WHEN oe.action = 'declined'  THEN oe.user_id END)    AS declined_users,
        COUNT(DISTINCT CASE WHEN oe.action = 'cancelled' THEN oe.user_id END)    AS cancelled_users,
        -- 见卡头 ②b:3 秒内关掉的没看商店页,和「看了价格再退出来」要分开读
        COUNT(DISTINCT CASE WHEN oe.action = 'cancelled'
                             AND oe.elapsed_ms IS NOT NULL
                             AND oe.elapsed_ms < 3000 THEN oe.user_id END)       AS cancelled_within_3s_users,
        ROUND(100.0 * COUNT(DISTINCT CASE WHEN oe.action = 'accepted' THEN oe.user_id END)
                    / NULLIF(COUNT(DISTINCT oe.user_id), 0), 1)                  AS accept_pct
FROM        offer_event AS oe
LEFT JOIN   arm_of_user AS au ON au.user_id = oe.user_id
LEFT JOIN   energy_base AS eb ON eb.base_date = oe.date   -- 🔴 2026-11-03
GROUP BY    oe.date, oe.app_line, oe.tier, arm
ORDER BY    oe.date DESC, oe.app_line, oe.tier, arm


