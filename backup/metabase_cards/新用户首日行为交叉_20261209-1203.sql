-- 🔴 2026-11-04:A/B 类不再把**用户自建角色**算进去(产品判断,2026-11-04 定)。
--    用户自建角色(`roster_batch='user-created'`、`review_status='draft'`)的 `character_type`
--    也是 `fictional`,原来会整批落进 B 类。现在**单独成一类「用户自建」**。
--    🛑 它们不是异常数据,所以不并进「(认不出)」——单列一行,可见但不混入 A/B。
--    实测影响(10-19 用户自建角色上线至今):**B 类人数 −9.7%、消息 −4.7%;A 类完全不受影响**。
--    🛑 **跨 2026-10-19 比 B 类的任何比率会出现台阶。**
--    🛑 本卡的 `reception%` → 「接待台」分支在 `user-created` 之前,顺序不要动。
-- 新用户第一天 · 交叉表 · First Day — Crosstab
-- 【展示形式】表格。一行 = 版本 × 来源 × 是否见过启动墙 × 是否撞过首条消息墙 × 首个 host 类型。
--
-- ═══ 🛑 第四道墙 `first_message_gate`(2026-10-22 16:16 起)═══
--   `variant='v4'`、`wall='chat'`,但**不按消息条数触发,换一个角色就弹一次**。
--   实测中它的两个人都是**老用户**(注册两个月前)、启动墙判定一直是 `not_new_install`
--   ⇒ 从没见过启动墙(payload 的 `launchWallState='none'` 也对得上)。
--   看起来是**补启动墙漏掉的那批人**。
--   ⚠️ 截至 2026-10-26 只有 **6 次 / 2 人**,量小读不出;
--   **但它弹在「选了角色、还没发第一条」那个位置** —— 正好卡在本卡
--   `pick_rate` 与 `d1_msg5_rate` 之间。放量后不单列会把那一段的归因搅乱,所以先加上。
--
-- 2026-10-26 新建。起因:WW46 D-456「新用户第一天」整段重做,Javier 牵头、Kang 配合。
--   本卡是那条链的第一环 —— **Kang 要据此查 3.7.0 起首屏到选角色多出的那一步**(D-454)。
--   事实:打开→选角色 3.6.1 为 81%,3.7.0 起 34~48%;首日 ≥10 条 60%→53%;D1 7.6%→6.1%。
--   🛑 同期叠了 3.7.x 放量、启动墙上线、10-17 起无归因流量三件,**整段归不了因**(D-454),
--      本卡的用途是**把三件拆开看**,不是给出归因。
--
-- ═══ 2026-10-26 上线到 Metabase(卡 442)时改了一处 ═══
--   原稿用的是 Metabase 模板变量 `{{date_from}} / {{date_to}}`。**看板管线跑不了** ——
--   fetch_metabase.py 走 `/api/card/{id}/query/json`,不传参,带必填变量的卡会直接报
--   「unknown escape sequence」。⇒ 改成**固定近 14 天滚动窗口**(与 ② 激活区其它卡一致)。
--   要临时看别的区间,在 Metabase 里直接改这两行日期,别加回模板变量。
--   ⏱ 实测:冷缓存 46.6s / 热缓存 9.9s,**都在 60s 网关超时以内**。
--   🛑 冷缓存那次离 60s 只差 13s。拆开量过:firebase 那段 6.4s、app_launch 1.3s、
--      chat_history 取首个 host 7.6s,其余在最后的六个 LEFT JOIN 上。
--      试过把定序(COLLATE)前移到各 CTE 的输出列、让六个 join 变成「列=列」,
--      **实测 10.3s vs 9.9s,没有区别**,所以没采用 —— 真要再快得先解决 buffer pool。
--
-- ═══ 🔴 2026-10-28 改了来源判法 + 加了一列,**这是本卡最重要的一次口径变更** ═══
--   改了什么:
--     ① 来源 `source` 由 `attribution_received.$.pf` 改为 `firebase_campaign.$.source`;
--     ② 新增一列 `js_ok`(JS 起来了 / JS 没起来);
--     ③ 事件 IN 列表加入 `firebase_campaign`。
--   为什么:`attribution_received` **是 JS 发的事件**。10-28 实测近一周 AN 渠道
--     **985 台设备装了却从没进过 App(JS 根本没起来)**,它们在旧判法下一律落进
--     `others` 这一格,把那一格的所有比率一起稀释。
--     剔掉这 985 台之后,广告设备的次日回来由 **4.6% → 8.9%**,翻了近一倍。
--     ⇒ 旧版给出的三行和交给 Javier 的 185 / 186 两份材料**对不上**,必须改。
--   影响:`source` 的取值全变了(`others` → `无来源记录 No Campaign Event`,
--     新增 `AN` / `(not set)`,`Google` → `自然量 Organic`);行数 38 → 52;
--     渲染侧 `cols` 要同步加 `js_ok` 一列。**跨 10-28 不要把本卡的 source 分布前后对比。**
--   ⏱ 实测 11.7s 热 / 32.5s 冷(原版 9.9s 热 / 46.6s 冷),同一量级,未退化。
--   🛑 判据与卡 443「渠道启动成功率 · Channel Start Success」**逐字一致,两卡必须同步改**。
--
-- 输出形状:version | source | js_ok | saw_launch_wall | saw_first_msg_gate | first_host_type
--          | devices | pick_rate | d1_msg5_rate | d1_return_rate
--
-- ═══ 口径(与看板既有卡对齐)═══
--   设备级 `user_pseudo_id`,与 Growth / Activation 两章统一(2026-09-08 账号→设备)。
--   版本       顶层 `version` 列,取 **`first_open`** 那条。
--              🛑 既有 guardrail 卡取的是 `onboarding_started`,但该事件近两周只剩 61 行
--              (2026-10-26 实测),**拿它归版本会把绝大多数设备归成「查不到」**。
--   来源       `firebase_campaign` 的 `params->>'$.source'` 归渠道(2026-10-28 起)。
--              🛑 **不能用 `attribution_received`** —— 那是 JS 发的,而要查的那批设备
--              正好就是 JS 从没跑起来的那批,用它等于先把问题样本排除掉。
--              归法逐字照抄卡 443:`LIKE 'an%'`→AN(兜脏值)· ig/fb/apps.*→Meta ·
--              `LIKE 'google%'`→自然量 · `(not set)` 与「没有该事件」**分成两格**。
--   JS 起没起来 有 `attribution_received` = JS 跑起来了。**单列一列**,
--              因为 JS 没起来的设备后面每一级都恒等于 0,混在一行里会把比率拖垮。
--   打开→选角色 分母 first_open 设备,分子 `card_tap` 且 `card_type='character'`。
--              ⚠️ 2.6.1 上 card_tap 有已知的低值问题(1.0%),**跨到那个版本不要比**。
--   首日 ≥5 条  服务端 `soulmap_chat_history` 中 `role='user'`、首启当天累计 ≥5 条。
--              ⚠️ 这一级是**账号级、服务端**,前一级是**设备级、埋点**,两者不同源,
--                 接不上账号的设备记「未达」,**不从分母剔除**(同 guardrail 卡)。
--   有效 D1    首启次日有 `app_launch`。分母只取**已满 1 天**的设备。
--
-- ═══ 🛑 三个必须守的 ═══
--   ① **`firebase_event` 在 `host` 库,`event_date` 是 YYYYMMDD 字符串** ——
--      用 `%Y-%m-%d` 去比较恒为真。
--   ② **`event_name IN (...)` 这一行不能省** —— 不加索引用不上,14 天的扫描会跑到分钟级。
--   ③ 🛑 **这条链上有三种排序规则,所有 join 键都要显式 `COLLATE`**,否则报 1267:
--        `host.firebase_event.uid` / `user_pseudo_id`     → `utf8mb4_general_ci`
--        `soulmap_app_launch.user_id`
--        `soulmap_launch_paywall_decision.user_id`        → `utf8mb4_0900_ai_ci`
--        `soulmap_chat_history.user_id` / `.host_id`
--        `soulmap_host_info.host_key`                     → `utf8mb4_unicode_ci`
--      本卡统一 `COLLATE utf8mb4_general_ci`。
--      ⚠️ `CONVERT(... USING utf8mb4)` **只改字符集、不改排序规则,不管用**。
--
-- ═══ 首个 host 类型怎么分 ═══
--   A 类 = `character_type='realistic'` · B 类 = `'fictional'`
--   🛑 `chat_history.host_id` 形如 `original:yui_roommate_14b7b5`,
--      **去掉 `original:` 前缀后才等于 `soulmap_host_info.host_key`**。
--   **接待台 `reception-default` 单列** —— 它给所有人发开场白,不是用户选的角色,
--   混进 A/B 会把两类都稀释(见「默认助手群发」那条口径)。
--
-- ⚠️ CityPLX(`user.app_source='city'`)**不会出现在本卡**:那些用户走 CityPLX 自己的客户端,
--    不发 SoulMap 的埋点(2026-10-26 实测:325 个 CityPLX 账号在埋点里 0 条)。
--    ⇒ **「无来源记录」这一格不是 CityPLX**,不要这样解释。
--    2026-11-12 起本卡照其余各卡补一列 `app_line`(D-563),好让读的人不用猜;
--    它恒为 SoulMap,**原因就是上面这一条**,不是漏数。
--    (2026-10-28 前这一格叫 `others`,改名是因为换了判据 —— 旧名只表示「没有 JS 归因事件」,
--     新名表示「没有 firebase_campaign 这个原生事件」,**两者不是同一批设备**。)
WITH dev AS (            -- 设备级:版本、来源、是否选过角色、接到的账号
  SELECT  e.user_pseudo_id                                                   AS dev,
          MAX(CASE WHEN e.event_name = 'first_open'
                   THEN e.version END)                                       AS version,
          -- 🛑 2026-10-28 换源:原来取 `attribution_received` 的 `$.pf`,**那是 JS 发的事件**。
          --    `firebase_campaign` 是 Firebase SDK 原生事件,Play Install Referrer 下发,
          --    JS 没跑也有 —— 判据与卡 443「渠道启动成功率」**完全一致,两卡必须同步改**。
          MAX(CASE WHEN e.event_name = 'firebase_campaign'
                   THEN e.params ->> '$.source' END)                         AS source_raw,
          -- JS 起没起来:`attribution_received` 是 JS 发的,有它就说明 JS 跑起来了
          MAX(e.event_name = 'attribution_received')                         AS js_ok,
          MAX(e.event_name = 'first_open')                                   AS has_open,
          MAX(e.event_name = 'card_tap'
              AND e.params ->> '$.card_type' = 'character')                  AS picked,
          MAX(CASE WHEN e.uid IS NOT NULL AND e.uid <> ''
                   THEN CAST(e.uid AS UNSIGNED) END)                         AS account_id
  FROM    host.firebase_event AS e
  WHERE   e.event_name IN ('first_open', 'firebase_campaign',
                           'attribution_received', 'card_tap')  -- 🛑 见上「②」
    AND   e.event_date BETWEEN DATE_FORMAT(CURDATE() - INTERVAL 14 DAY, '%Y%m%d')
                               AND DATE_FORMAT(CURDATE(), '%Y%m%d')    -- YYYYMMDD 字符串
  GROUP BY e.user_pseudo_id
  HAVING  MAX(e.event_name = 'first_open') = 1
),
first_at AS (            -- 账号首启时刻(全时段 MIN,不是窗口内首次出现)
  SELECT  l.user_id, MIN(l.add_on) AS first_at
  FROM    soul_map.soulmap_app_launch AS l
  WHERE   l.user_id IS NOT NULL AND l.user_id <> ''
  GROUP BY l.user_id
),
first_launch AS (        -- 首启时刻 + 次日是否回来(🛑 嵌套聚合不合法,必须拆两步)
  SELECT  fa.user_id, fa.first_at,
          MAX(DATE(l.add_on) = DATE(fa.first_at) + INTERVAL 1 DAY)           AS back_d1
  FROM    first_at AS fa
  JOIN    soul_map.soulmap_app_launch AS l ON l.user_id = fa.user_id
  GROUP BY fa.user_id, fa.first_at
),
wall AS (                -- 是否见过启动墙
  SELECT  DISTINCT d.user_id
  FROM    soul_map.soulmap_launch_paywall_decision AS d
  WHERE   d.show_wall = 1
),
fmgate AS (              -- 是否撞过 first_message_gate(第四道墙,2026-10-22 16:16 起)
  SELECT  DISTINCT CAST(e.user_id AS CHAR) AS user_id
  FROM    soul_map.soulmap_interaction_event AS e
  WHERE   e.event_name = 'paywall_shown'
    AND   JSON_UNQUOTE(JSON_EXTRACT(e.payload, '$.trigger')) = 'first_message_gate'
),
first_host AS (          -- 首条消息落在哪个 host,以及它是 A 还是 B
  -- 🛑 host_id 形如 `original:yui_roommate_14b7b5`,**要去掉前缀才接得上 host_key**。
  SELECT  h.user_id,
          SUBSTRING_INDEX(
            SUBSTRING_INDEX(GROUP_CONCAT(h.host_id ORDER BY h.add_on, h.id), ',', 1),
            ':', -1)                                                          AS host_id
  FROM    soul_map.soulmap_chat_history AS h
  WHERE   h.role = 'user' AND h.host_id IS NOT NULL
  GROUP BY h.user_id
),
msg5 AS (                -- 首启当天累计 ≥5 条
  SELECT  h.user_id
  FROM    soul_map.soulmap_chat_history AS h
  JOIN    first_at AS f
       ON f.user_id COLLATE utf8mb4_general_ci = h.user_id COLLATE utf8mb4_general_ci
  WHERE   h.role = 'user' AND DATE(h.add_on) = DATE(f.first_at)
  GROUP BY h.user_id
  HAVING  COUNT(*) >= 5
)
SELECT  CASE WHEN ul.app_source = 'city' THEN 'CityPLX' ELSE 'SoulMap' END    AS app_line,
        COALESCE(NULLIF(d.version, ''), '(查不到)')                          AS version,
        -- 🛑 下面六支**逐字照抄卡 443「渠道启动成功率 · Channel Start Success」**。
        --    两卡的「来源」必须是同一个口径,改一张就要改另一张。
        --    `LIKE 'an%'` 是用来兜 AN 的脏值(近 14 天实测 9 种取值);
        --    `(not set)` 与「压根没有 firebase_campaign 这个事件」**分成两格**,
        --    前者是渠道报了个空,后者是连事件都没有,原因不同。
        CASE WHEN d.source_raw LIKE 'an%'                   THEN 'AN'
             WHEN d.source_raw IN ('apps.instagram.com', 'apps.facebook.com',
                                   'ig', 'fb')              THEN 'Meta'
             WHEN d.source_raw LIKE 'google%'               THEN '自然量 Organic'
             WHEN d.source_raw = '(not set)'                THEN '(not set)'
             WHEN d.source_raw IS NULL                      THEN '无来源记录 No Campaign Event'
             ELSE d.source_raw END                                            AS source,
        -- 🔴 新列。没有它,AN 那 985 台「装了从没进过 App」的设备会和真实用户混在一行,
        --    把这一行的所有比率一起稀释(10-28 实测:广告次日回来 4.6%,
        --    剔掉 JS 没起来的之后 8.9%,翻了近一倍)。
        CASE WHEN d.js_ok = 1 THEN 'JS 起来了 OK' ELSE 'JS 没起来 Dead' END    AS js_ok,
        CASE WHEN w.user_id IS NOT NULL THEN '见过启动墙' ELSE '没见过' END   AS saw_launch_wall,
        -- 🛑 第四道墙,量起来之前这一列几乎全是「否」,但它弹在「选了角色、还没发第一条」
        --    那个位置 —— 正好卡在 pick_rate 和 d1_msg5_rate 之间,放量后必须单列。
        CASE WHEN g.user_id IS NOT NULL THEN '撞过首条消息墙' ELSE '否' END     AS saw_first_msg_gate,
        CASE WHEN fh.host_id IS NULL                       THEN '没开口'
             WHEN fh.host_id LIKE 'reception%'             THEN '接待台'
             WHEN hi.roster_batch  = 'user-created'       THEN '用户自建'
             WHEN hi.review_status <> 'approved'          THEN '(未上线)'
             WHEN hi.character_type = 'realistic'          THEN 'A 类'
             WHEN hi.character_type = 'fictional'          THEN 'B 类'
             ELSE '(认不出)' END                                              AS first_host_type,
        COUNT(*)                                                              AS devices,
        ROUND(100.0 * SUM(d.picked) / COUNT(*), 1)                            AS pick_rate,
        ROUND(100.0 * COUNT(DISTINCT m.user_id) / COUNT(*), 1)                AS d1_msg5_rate,
        ROUND(100.0 * SUM(CASE WHEN fl.first_at < NOW() - INTERVAL 1 DAY
                               THEN fl.back_d1 ELSE NULL END)
                    / NULLIF(SUM(fl.first_at < NOW() - INTERVAL 1 DAY), 0), 1) AS d1_return_rate
FROM        dev            AS d
LEFT JOIN   soul_map.`user` AS ul ON ul.id = d.account_id   -- 🔴 2026-11-12 只为出 app_line 这一列
LEFT JOIN   first_launch   AS fl
         ON fl.user_id COLLATE utf8mb4_general_ci
          = CAST(d.account_id AS CHAR) COLLATE utf8mb4_general_ci
LEFT JOIN   wall           AS w
         ON w.user_id  COLLATE utf8mb4_general_ci
          = CAST(d.account_id AS CHAR) COLLATE utf8mb4_general_ci
LEFT JOIN   first_host     AS fh
         ON fh.user_id COLLATE utf8mb4_general_ci
          = CAST(d.account_id AS CHAR) COLLATE utf8mb4_general_ci
LEFT JOIN   msg5           AS m
         ON m.user_id  COLLATE utf8mb4_general_ci
          = CAST(d.account_id AS CHAR) COLLATE utf8mb4_general_ci
LEFT JOIN   fmgate         AS g
         ON g.user_id  COLLATE utf8mb4_general_ci
          = CAST(d.account_id AS CHAR) COLLATE utf8mb4_general_ci
LEFT JOIN   soul_map.soulmap_host_info AS hi
         ON hi.host_key COLLATE utf8mb4_general_ci
          = fh.host_id  COLLATE utf8mb4_general_ci      -- 🛑 见上「③」
GROUP BY    app_line, version, source, js_ok, saw_launch_wall, saw_first_msg_gate, first_host_type
HAVING      devices >= 20          -- 分子 < 10 读不出,小格不排名
ORDER BY    app_line, version DESC, devices DESC

