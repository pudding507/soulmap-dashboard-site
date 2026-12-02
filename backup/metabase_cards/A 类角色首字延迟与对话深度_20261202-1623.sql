-- ── 2026-12-02:口径统一 + 合卡 ────────────────────────────────────────────
--   需求方 Chris(2026-12-02):「之前的看板口径看率是看进入聊天页之后的,
--   把两张 A 类卡统一过去,分组看就行,剩下那张不需要了」。三处改动:
--
--   ① **分母改成「当天进过 A 类聊天页」**(原来是「当天新开对话 / 首次接触」)。
--      和「角色类型 A-B 漏斗」同口径 ⇒ 两张卡的分母现在可以直接核对。
--      🔴 实测服务端和埋点逐日吻合(所以本卡不需要 firebase):
--        日期    埋点 chat_entry_shown A 类设备 / 账号    本卡 按用户 entered
--        11-27            63 / 65                              65
--        11-28            66 / 65                              65
--        11-29            73 / 78                              73
--        11-30            71 / 73                              69
--        12-01            61 / 64                              62
--
--   ② **分子改成「当天发了多少条」**(原来是「开始后 24 小时内」)。
--      ⇒ 分子分母落在同一个自然日,和同一行的首字延迟是同一段时间,
--        「回复慢的那几天是不是也聊得浅」这个问题才答得了。
--      ⇒ **不再需要 24 小时成熟窗口**,`window_mature` 那一列已删。
--
--   ③ **并掉「A 类角色对话深度按用户」(卡 483,同日下线)**,改成 `group_name` 一列两行:
--      `1 按对话` = 一个用户配一个 A 类角色;`2 按用户` = 这个用户对所有 A 类角色合计。
--      一人同时聊几个 A 类角色时按用户的各档一定更高,这是口径差不是矛盾
--      (实测 11-30:按对话 ≥5 句 24.2%,按用户 39.1%)。
--
--   性能 5.5 秒(本地)。🛑 延迟那四列和深度列**必须各走一次窄扫描** ——
--   11-02 试过合并成一次扫描再条件聚合,因为分母要全部 role、延迟只要 role='host',
--   合并后用不上过滤,从 5.5 秒掉到 29.7 秒,已回退。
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
--
-- 【展示形式】表格,一天两行(按对话 / 按用户)。四个理由:
--   ① 列有 21 个,图放不下;
--   ② 延迟列的分母是回复条数、深度列的分母是进入数,必须摆在同一行才看得出各自的底;
--   ③ ≥25 / ≥30 / ≥40 三档每天是个位数,画成图会让人读出不存在的差异;
--   ④ 同一天两行要并排比,折线会把分组藏起来。
--   🛑 不要改成折线 —— 每天分母只有 39~140,分母动一点比率就动很多。
--
-- ═══ ✅ 已核过的前提 ═══
--   ① `soulmap_chat_history.host_id` 带前缀,本卡只要官方 A 类卡 ⇒
--      用 `CONCAT('original:', host_key)` 关联是对的。
--      🛑 这个写法**只适用于本卡**。要覆盖用户自建角色或 reception 的查询,
--         必须改用 `REPLACE(c.host_id,'original:','') = h.host_key`。
--   ② A 类 = `host_type='ai_companion' AND review_status='approved' AND enabled=1
--      AND character_type='realistic'`,实测 790 张。少写 `review_status` 会多进
--      501 张用户自建角色;少写 `host_type` 会多进 267 张 ai_expert 废弃卡。
--   ③ 剔除人群实测只占 0.32%,按口径 24.4 统一剔。
--   ④ 开场白没有首字时间,被 `first_token_latency_ms > 0` 自然滤掉。
--   ⑤ `CAST(id AS CHAR)` 的排序规则跟连接走,必须显式 `COLLATE utf8mb4_unicode_ci`
--      (口径 9.2:Metabase 是 unicode_ci、本地是 0900_ai_ci,不写就本地通线上挂)。
--
-- ═══ 🛑 四条口径 ═══
--   ① 分母 = 当天**有任何一条 A 类聊天记录**的(对话 / 账号)。开场白也算一条 ⇒
--      等价于「当天打开过 A 类聊天页」,**不限首次**,老用户每天来都算一次。
--      🛑 跨天不要把分母相加当人数,同一个人每天来都会算一次。
--   ② 分子 = **当天**(自然日,SGT)该对话 / 该用户对 A 类发的 `role='user'` 条数,
--      文字语音都算。窗口内发给 B 类角色的消息不算。
--   ③ ≥25 / ≥30 / ≥40 三档每天分子 0~10,按分子 <10 读不出的规矩**不给比率**,只给条数。
--      要读这三档请按周聚合。
--   ④ 🛑 和「角色类型 A-B 漏斗」**分母同口径、分子不同**:那张的分子是**全历史累计**
--      (回答「今天来的人里有多少是已经聊到 N 句的」),这张是**当天**
--      (回答「今天来的人今天聊了多深」)。⇒ `entered` 可以互相核对,**各档比率不要横着比**。
WITH a_host AS (
  SELECT CONCAT('original:', host_key) AS host_id
    FROM soul_map.soulmap_host_info
   WHERE host_type = 'ai_companion' AND review_status = 'approved'
     AND enabled = 1 AND character_type = 'realistic'
), excluded_user AS (
  SELECT CAST(id AS CHAR) COLLATE utf8mb4_unicode_ci AS uid FROM soul_map.user
   WHERE app_source = 'city'
      OR (app_source = 'web' AND create_time < '2026-12-01')
      OR id IN (62412,72048,72382,72462,74640,74377,74592,71693,71826,
                84204,84214,84209,84216,83130,82459)
), latency AS (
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
        LEFT JOIN excluded_user x ON x.uid = c.user_id
       WHERE x.uid IS NULL AND c.role='host' AND c.modality='text'
         AND c.first_token_latency_ms > 0
         AND c.add_on >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
    ) lr GROUP BY d
), per_conv AS (
  SELECT DATE(c.add_on) AS d, c.user_id, c.host_id,
         SUM(c.role='user') AS user_msgs
    FROM soul_map.soulmap_chat_history c
    JOIN a_host a ON a.host_id = c.host_id
    LEFT JOIN excluded_user x ON x.uid = c.user_id
   WHERE x.uid IS NULL AND c.add_on >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
   GROUP BY DATE(c.add_on), c.user_id, c.host_id
), per_user AS (
  SELECT d, user_id, SUM(user_msgs) AS user_msgs, COUNT(*) AS a_hosts
    FROM per_conv GROUP BY d, user_id
), stacked AS (
  SELECT d, '1 按对话 Per conversation' AS grp, user_msgs, NULL AS a_hosts FROM per_conv
  UNION ALL
  SELECT d, '2 按用户 Per user',              user_msgs, a_hosts        FROM per_user
), agg AS (
  SELECT d, grp, COUNT(*) AS entered, ROUND(AVG(a_hosts),2) AS avg_a_hosts,
         SUM(user_msgs>= 1) AS g1,  SUM(user_msgs>= 5) AS g5,
         SUM(user_msgs>=10) AS g10, SUM(user_msgs>=15) AS g15,
         SUM(user_msgs>=20) AS g20, SUM(user_msgs>=25) AS g25,
         SUM(user_msgs>=30) AS g30, SUM(user_msgs>=40) AS g40
    FROM stacked GROUP BY d, grp
)
SELECT STR_TO_DATE(DATE_FORMAT(a.d,'%Y-%m-%d'),'%Y-%m-%d') AS date,
       a.grp AS group_name,
       l.replies AS host_replies, l.p50_s AS first_token_p50_seconds,
       l.p90_s AS first_token_p90_seconds, l.over10_pct AS first_token_over_10s_pct,
       a.entered AS entered_units, a.avg_a_hosts AS avg_a_hosts,
       a.g1  AS ge_1_msg,  ROUND(100*a.g1 /a.entered,1) AS ge_1_msg_pct,
       a.g5  AS ge_5_msg,  ROUND(100*a.g5 /a.entered,1) AS ge_5_msg_pct,
       a.g10 AS ge_10_msg, ROUND(100*a.g10/a.entered,1) AS ge_10_msg_pct,
       a.g15 AS ge_15_msg, ROUND(100*a.g15/a.entered,1) AS ge_15_msg_pct,
       a.g20 AS ge_20_msg, ROUND(100*a.g20/a.entered,1) AS ge_20_msg_pct,
       a.g25 AS ge_25_msg, a.g30 AS ge_30_msg, a.g40 AS ge_40_msg
  FROM agg a LEFT JOIN latency l ON l.d = a.d
 ORDER BY 1 DESC, 2
