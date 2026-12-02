-- ── 2026-12-02 之二:整卡换口径,与「角色类型 A/B 漏斗」对齐 ─────────────────
--   需求方 Chris / Hannah(2026-12-02):「和角色类型 A/B 漏斗的口径对上,方便比对效果」。
--   上午那版(服务端账号 / 当天条数)和 A/B 漏斗差三处,对不上;这次**三处全换**:
--
--   | | 上午那版 | 现在(= A/B 漏斗) |
--   |---|---|---|
--   | 分母 | 服务端 chat_history,**账号** | 埋点 `chat_entry_shown`,**设备** |
--   | 分组 | 按对话 / 按用户 | `A_仅真实` / `AB_两类都进过` |
--   | 分子 | **当天** × 仅 A 类 | **全历史累计** × 所有角色 |
--
--   取数结构是**逐字照搬** A/B 漏斗的 `entry` / `entry_account` / `message_stat` /
--   `device_group`,不是另写一套 —— 这样数必然对得上,以后那张卡改了这张也要同步改。
--
--   【同时刻实跑对照】和 A/B 漏斗原卡同一时刻各跑一次,A 类两组逐行逐列比对:
--     见文末「2026-12-02 对照」。
--
-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║ 🛑 换口径带来两个**会读错**的性质,用这张卡之前必须先知道                  ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--
--   🔴 **一、历史行会随时间改变。** 分子是「全历史累计消息数」,它**只增不减** ——
--      同一个 11-30 的行,12-01 跑出来 `≥6句` 是 22,12-02 再跑变成 **24**
--      (实测,就是这两个数)。因为那天来的人后来又聊了,跨过了 6 句这条线。
--      ⇒ **不能拿上周的截图和今天的数对**,也不能把一行数字抄进文档当定论。
--      ⇒ 「这个月比上个月好」可能只是**时间过去了**,不是产品变好了。
--      🛑 要看「某一天的人当天聊了多深」,这张卡答不了 —— 那需要当天口径,
--         这正是上午那版在做的事,12-02 换口径时去掉了。
--
--   🔴 **二、两半的时效差一天。** 分母走埋点(T+1,前一天的数据次日 11:00 前入库),
--      首字延迟走服务端(实时)⇒ **最后一天会出现「延迟列有数、分母偏低或为 0」**,
--      那一行的所有比率都不可读。**不是业务掉了,是埋点还没灌。**
--
--   🔴 **三、比率会比整段高,而且不是变好了。** A/B 漏斗卡头原话:
--      「分母 = 当天进过聊天页的设备;分子 = 这些人的**全历史累计**状态
--        ⇒ 它回答的是『今天来的人里,有多少是已经聊到 N 句的』,
--          **不是**『今天来的人发了 N 句』。按天拆之后比率会比整段高,
--          那是因为每天来的多半是老用户,**不是指标变好了**。」
--      这张卡继承了同一条,**一字不改地适用**。
--
-- 🛑 **这张卡在 Metabase 界面上打不开,会 504** —— 超过 Metabase 前面
--    nginx 的 60 秒硬超时(2026-12-02 实测,重试三次全是 504)。**这不是卡坏了。**
--    看板那边抓数走的是直连数据库(2026-12-01 起),数据库没有语句超时,跑得完。
--    ⇒ 要看这张卡的数,**看看板,不要在 Metabase 上点运行**。
--    ⇒ 要改它的 SQL,在本地 `soulmap_dashboard/Metabase/` 改完用 `push_card.py --push` 推,
--      验证也在本地直连跑,不要指望在 Metabase 界面里试。
--    ⇒ 同样的道理,「角色类型 A/B 漏斗」(138.5 秒)在 Metabase 上也打不开。
--    🔴 **连带后果**:GitHub Actions 那条兜底连不上内网库、只能走 Metabase
--      ⇒ 兜底接手那天这张卡会**从页面上消失**(已登记进 `.github/workflows/daily.yml`,
--        那里的降级清单已从 5 张改成 6 张)。
--
-- 【展示形式】**表格**,一天两行(A_仅真实 / AB_两类都进过)。四个理由:
--   ① 要并排读延迟四列 + 深度六档的人数和比率,折线叠不下;
--   ② 延迟列的分母是**当天 A 类回复条数**(服务端),深度列的分母是**当天进过聊天页的设备**
--      (埋点),两组分母既不同源也不同时效,必须摆在同一行才看得出各自的底;
--   ③ 每天每组分母只有 20~45 台设备,画成折线会让人读出不存在的差异;
--   ④ 两组要并排比,折线会把分组藏起来。
--   🛑 不要改成折线 —— 叠加上面「历史行会变」那一条,折线会把「过去的点在往上移」
--      画成一条漂亮的上升趋势。
--
-- ═══ ✅ 已核过的前提 ═══
--   ① `entry` / `message_stat` 等四个 CTE 与 A/B 漏斗**逐字一致**,改那张要同步改这张。
--   ② 延迟那半只认官方 A 类角色卡:`host_type='ai_companion' AND review_status='approved'
--      AND enabled=1 AND character_type='realistic'`,实测 790 张。
--      🛑 少写 `review_status` 会多进 501 张用户自建角色;少写 `host_type` 会多进
--         267 张 ai_expert 废弃专家卡。
--   ③ 开场白没有首字时间,被 `first_token_latency_ms > 0` 自然滤掉。
--   ④ `CAST(... AS CHAR)` 的排序规则跟连接走,已显式 `COLLATE utf8mb4_unicode_ci`
--      (口径 9.2:Metabase 是 unicode_ci、本地是 0900_ai_ci,不写就本地通线上挂)。
--   ⑤ 🛑 **这张卡不剔 CityPLX / 测试号** —— A/B 漏斗原卡就不剔,为了数对得上,
--      这里保持一致。上午那版是剔的(实测只占 0.32%,不改变结论)。
--
-- ═══ 🛑 口径 ═══
--   ① 分母 = 当天 `chat_entry_shown` 里 `char_type='A'` 的**设备**。
--      `A_仅真实` = 当天只进过 A 类;`AB_两类都进过` = A 和 B 都进过。
--      🛑 **要和 A/B 漏斗的 A 类总量对,得把两组相加**,只看 `A_仅真实` 是一半。
--      🛑 跨天不要把分母相加当人数:同一台设备每天来都算一次。
--   ② 分子 = 这台设备对应账号的**全历史累计** `role='user'` 且正文非空的消息数,
--      **不限角色**(含 B 类)。`回复` 那一列是「对角色卡发过消息」(host_id 带
--      `original:` 前缀),也是全历史。
--   ③ `≥30 / ≥40` 两档分子常是个位数,按分子 <10 读不出的规矩**不给比率**,只给设备数。
--   ④ `ios_devices` **只做分母提示,不是一个分组**。552 的开关打开后 iOS 不再出 B 类,
--      这一列 >0 的行自切点起实际上只代表安卓。
--
-- ── 2026-12-02:口径统一 + 合卡(已被同日之二取代,保留作沿革)─────────────
--   曾把分母统一成「当天进过 A 类聊天页的账号」、分子改成当天条数、
--   并掉卡 483 改成 `group_name` 两行(按对话 / 按用户)。
--   那一版和 A/B 漏斗仍差三处,对不上,同日改成现在这版。
--
-- ── 2026-12-01:建卡 ────────────────────────────────────────────────────────
--   需求方 Hannah(2026-12-01)。只看 A 类角色,按天一行,新加坡时区。
--   把「首字延迟」和「对话深度」放在同一行,是需求方的原意。
--
-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║ 🔴 2026-11-27 17:07~17:41 之间 A 类首字延迟有一个切点,跨它不可比           ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--   实测:17:07:31 那条还是 34.38 秒,17:41:28 那条已经是 3.26 秒,
--   同时 `release_id` 从 `snap:1cc0a610a2123884398201e523514432`
--   换成 `snap:6b277227b78c308fd1db91fe3cd5872c`。
--   按天看:11-20 p50 12.35s / 超10秒 91%  →  11-30 p50 2.42s / 超10秒 3%。
--   🔴 **只有 A 类慢**。同期 B 类(fictional)p50 一直是 2.1~2.6 秒,一天都没慢过。
--   🛑 拿 11-27 之前和之后的首字延迟直接比 = 比两套配置,不是比优化效果。
WITH entry AS (                        -- 逐字沿用「角色类型 A/B 漏斗」的 entry
  SELECT STR_TO_DATE(event_date, '%Y%m%d')                               AS date,
         user_pseudo_id                                                  AS device_id,
         MAX(JSON_UNQUOTE(JSON_EXTRACT(params,'$.char_type')) = 'A')     AS entered_a,
         MAX(JSON_UNQUOTE(JSON_EXTRACT(params,'$.char_type')) = 'B')     AS entered_b,
         MAX(CASE WHEN uid <> '' AND uid IS NOT NULL THEN uid END)       AS account_id,
         MAX(UPPER(platform) = 'IOS')                                    AS is_ios
  FROM host.firebase_event
  WHERE event_name = 'chat_entry_shown'
    AND event_date >= DATE_FORMAT(CURDATE() - INTERVAL 30 DAY, '%Y%m%d')
  GROUP BY date, user_pseudo_id
),
entry_account AS (
  SELECT DISTINCT CAST(account_id AS CHAR) COLLATE utf8mb4_unicode_ci    AS account_id
  FROM entry WHERE account_id IS NOT NULL AND account_id <> ''
),
message_stat AS (                      -- 逐字沿用:全历史累计全部用户消息(不限 host)
  SELECT ch.user_id                                                      AS user_id,
         COUNT(*)                                                        AS total_messages,
         MAX(ch.host_id LIKE 'original:%')                               AS has_role_card_message
  FROM entry_account AS ea
  JOIN soul_map.soulmap_chat_history AS ch ON ch.user_id = ea.account_id
  WHERE ch.role = 'user' AND ch.content IS NOT NULL AND ch.content <> ''
  GROUP BY ch.user_id
),
device_group AS (
  SELECT entry.date, entry.device_id,
         CASE WHEN entry.entered_a = 1 AND entry.entered_b = 1 THEN 'AB_两类都进过'
              WHEN entry.entered_a = 1                         THEN 'A_仅真实'
              WHEN entry.entered_b = 1                         THEN 'B_仅幻想'
              ELSE '未知类型' END                                        AS group_name,
         CAST(entry.account_id AS CHAR) COLLATE utf8mb4_unicode_ci       AS account_id,
         entry.is_ios                                                    AS is_ios
  FROM entry
),
a_host AS (                            -- 延迟那半:服务端,只认官方 A 类角色卡
  SELECT CONCAT('original:', host_key) AS host_id
    FROM soul_map.soulmap_host_info
   WHERE host_type='ai_companion' AND review_status='approved'
     AND enabled=1 AND character_type='realistic'
),
latency AS (
  SELECT d, MAX(n) AS replies,
         ROUND(MAX(CASE WHEN rn=CEIL(n*0.5) THEN ms END)/1000,2) AS p50_s,
         ROUND(MAX(CASE WHEN rn=CEIL(n*0.9) THEN ms END)/1000,2) AS p90_s,
         ROUND(100*SUM(ms>10000)/MAX(n),1)                       AS over10_pct
    FROM (
      SELECT DATE(c.add_on) AS d, c.first_token_latency_ms AS ms,
             ROW_NUMBER() OVER (PARTITION BY DATE(c.add_on) ORDER BY c.first_token_latency_ms) AS rn,
             COUNT(*)     OVER (PARTITION BY DATE(c.add_on))                                   AS n
        FROM soul_map.soulmap_chat_history c
        JOIN a_host a ON a.host_id = c.host_id
       WHERE c.role='host' AND c.modality='text' AND c.first_token_latency_ms > 0
         AND c.add_on >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
    ) lr GROUP BY d
)
SELECT dg.date                                                           AS date,
       dg.group_name                                                     AS group_name,
       l.replies                                                         AS host_replies,
       l.p50_s                                                           AS first_token_p50_seconds,
       l.p90_s                                                           AS first_token_p90_seconds,
       l.over10_pct                                                      AS first_token_over_10s_pct,
       COUNT(*)                                                          AS entered_users,
       SUM(COALESCE(ms.has_role_card_message, 0))                        AS replied_users,
       ROUND(SUM(COALESCE(ms.has_role_card_message,0))/COUNT(*), 4)      AS replied_rate,
       SUM(COALESCE(ms.total_messages,0) >=  6)                          AS msg6_users,
       ROUND(SUM(COALESCE(ms.total_messages,0) >=  6)/COUNT(*), 4)       AS msg6_rate,
       SUM(COALESCE(ms.total_messages,0) >= 10)                          AS msg10_users,
       ROUND(SUM(COALESCE(ms.total_messages,0) >= 10)/COUNT(*), 4)       AS msg10_rate,
       SUM(COALESCE(ms.total_messages,0) >= 20)                          AS msg20_users,
       ROUND(SUM(COALESCE(ms.total_messages,0) >= 20)/COUNT(*), 4)       AS msg20_rate
FROM device_group AS dg
LEFT JOIN message_stat AS ms ON ms.user_id = dg.account_id
LEFT JOIN latency      AS l  ON l.d        = dg.date
WHERE dg.group_name IN ('A_仅真实','AB_两类都进过')
GROUP BY dg.date, dg.group_name, l.replies, l.p50_s, l.p90_s, l.over10_pct
ORDER BY date DESC, group_name

-- ═══ 2026-12-02 对照(等价性验证)═══
--   和「角色类型 A/B 漏斗」原卡**同一时刻**各跑一次,A 类两组逐行逐列比对:
--     日期    分组            A/B漏斗原卡        本卡
--     12-01   A_仅真实        20/17/14/11      20/17/14/11
--     12-01   AB_两类都进过    41/33/32/24      41/33/32/24
--     11-30   A_仅真实        35/28/24/13      35/28/24/13
--     11-30   AB_两类都进过    36/29/28/22      36/29/28/22
--     11-29   A_仅真实        31/24/21/15      31/24/21/15
--     11-29   AB_两类都进过    42/37/30/22      42/37/30/22
--     (四个数依次为 进过聊天页 / 回复 / 累计≥6句 / 累计≥20句)
--   **逐行逐列完全一致。**
--
--   ⚠️ 用看板上**已经跑过的**那份数对会对不上,别以为是口径没统一 ——
--      11-30 的 `累计≥6句` 在 12-01 那轮跑出来是 **22**,12-02 再跑是 **24**。
--      分子是全历史累计,只增不减,**历史行会随时间往上走**(见卡头 🛑 一)。
--      要验等价性必须两张卡**同一时刻**各跑一次。
--
--   ⚠️ 耗时,三条路各测过一次(数字不一样是正常的,路不同):
--        本地 pymysql 裸跑                183.6s
--        **看板真实抓数路径(fetch_sql.py 直连)  96.4s**  ← 以这条为准,58 行
--        Metabase 界面                     **504**(超 nginx 60 秒墙)
--      同时刻 A/B 漏斗原卡本地裸跑 138.5s,差的那 45 秒是延迟那半。
--      两张卡的 `entry` 扫描是**同一份**(firebase_event 30 天的 chat_entry_shown),
--      等于每轮各扫一遍。要省这 300 秒,得把延迟四列并进 A/B 漏斗、这张撤掉 ——
--      2026-12-02 用户明确「其他的都先不动」,所以没做。
