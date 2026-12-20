#import "../template.typ": three-line-table, cref

= 数据库性能测试、系统综合测试，改进与完善

== 测试环境与测试策略

测试环境为 Windows 11 64 位、PostgreSQL 17.12、Python 3.13.18、pytest 9.1.1 与 httpx 0.28.1。综合测试以 HTTP 接口为唯一接缝直连真实 PostgreSQL：会话开始按序重放五份 SQL 脚本幂等建库，每例前 `TRUNCATE` 清空业务表并重放 `seed.sql` 复位配置。性能基准则在 102,361 笔订单、79,060 辆单车与 16,889 名用户的真实数据集上，于只读事务内执行 7 轮 `EXPLAIN (ANALYZE, BUFFERS)`（去首轮预热取中位数），对比索引启用与强制禁用索引的耗时。

== 系统综合功能、异常与并发测试

`backend/tests/` 下 12 套集成测试覆盖全部接口与库内规则。经 `uv run pytest -q` 实测，**全部 122 项用例 100% 通过（总耗时 365.72 s，0 失败）**。表 7-1 节选了涵盖核心业务、异常边界与并发兜底的代表性用例。

#figure(
  three-line-table(
    columns: (9%, 18%, 27%, 28%, 18%),
    align: (center + horizon, left + horizon, left + horizon, left + horizon, center + horizon),
    header: ([编号], [测试场景], [输入条件与操作], [预期结果], [实测结果]),
    ([TC-01], [改密后旧态失效], [改密后携旧 JWT 访问 profile], [旧 JWT 返回 401，重登后 200], [通过（401 / 200）]),
    ([TC-02], [开锁五项校验], [构造进行中/异常单/低信用/低余额/故障车], [触发器抛 P0001，返回 400 对应原因], [通过（5 项全拦截）]),
    ([TC-03], [并发重复开锁], [禁触发器直插同人/同车第二进行中单], [部分唯一索引拦截报 23505], [通过（23505 拦截）]),
    ([TC-04], [免费与阶梯计费], [60/61/900/901 s 及模拟 5/30 s 关锁], [费用为 0/1/1/2 元，免费记 0 元流水], [通过（边界吻合）]),
    ([TC-05], [欠费异常与结清], [余额 1 元扣 2 元关锁；充值后 settle], [订单转 2 车即释放；结清扣 2 元转 1], [通过（账实一致）]),
    ([TC-06], [轨迹上限与测距], [灌满 2,000 点再报；多点后关锁], [超限 appended=False；distance 为折线长], [通过（误差 ≤ 1 m）]),
    ([TC-07], [Watchdog 自动锁车], [调刻度秒级，验证移动重置与静止超时], [位移 ≥ 30 m 重置；超时自动定格结单], [通过（自动结单）]),
    ([TC-08], [报修加分与处置], [信用 198 报修；分别 repair 与 scrap], [信用封顶 200；修复复位、报废留历史], [通过（双出口无误）]),
    ([TC-09], [管理权限隔离], [普通用户访后台统计；管理员查流水], [普通用户 403；管理员 200 分页对账], [通过（403 / 200）]),
    ([TC-10], [导入清洗与幂等], [连续两次导入 102,361 行 CSV], [净丢 6 行入库 102,355 单，计数一致], [通过（4.1 s 幂等）]),
  ),
  caption: [系统代表性功能、异常与并发测试用例表（节选自 122 项通过用例）],
) <tab-tests>

== 数据库性能测试与对比分析

表 7-2 汇总了真实十万级数据集上核心查询的执行计划与中位耗时对比，图 7-1 直观呈现六项索引查询的加速比。

#figure(
  three-line-table(
    columns: (20%, 15%, 13%, 13%, 10%, 29%),
    align: (left + horizon, right + horizon, right + horizon, right + horizon, right + horizon, left + horizon),
    header: ([查询场景], [规模 / 返回], [优化前 / 无索引], [优化后], [加速比], [优化后执行计划]),
    ([Q1 用户历史分页], [10.2 万 / 20 行], [4.098 ms], [0.021 ms], [195.1×], [Index Scan (idx_orders_user_start)]),
    ([Q2 车辆历史分页], [10.2 万 / 11 行], [4.427 ms], [0.030 ms], [147.6×], [Bitmap Index Scan (idx_orders_bike_start)]),
    ([Q3 单日订单统计], [10.2 万 / 1 行], [5.242 ms], [1.224 ms], [4.3×], [Bitmap Index Scan (idx_orders_start_time)]),
    ([Q4 开锁防重校验], [10.2 万 / 0 行], [3.979 ms], [0.007 ms], [568.4×], [Index Only Scan (uq_orders_user_inprogress)]),
    ([Q5 附近检索改写], [7.9 万 / 973 行], [5.510 ms], [0.573 ms], [9.6×], [Bitmap Index Scan (idx_bikes_current_xy)]),
    ([Q6 骑行监控轮询], [7.9 万 / 0 行], [3.207 ms], [0.024 ms], [133.6×], [Index Scan (idx_bikes_status)]),
    ([Q7 全量车辆监控], [7.9 万 / 全量], [26.687 ms], [25.852 ms], [1.0×], [LATERAL 谓词短路，orders 零扫描]),
    ([Q8 7 日热力网格], [10.2 万 / 7,434 格], [21.023 ms], [18.517 ms], [1.1×], [Bitmap Index Scan + HashAggregate]),
  ),
  caption: [PostgreSQL 17.12 核心查询性能测试与执行计划对比表],
) <tab-perf>

#figure(
  image("../assets/diagrams/fig7_1_perf.svg", width: 93%),
  caption: [核心数据库查询索引优化前后中位耗时与加速比对比图],
) <fig-perf>

实测表明：开锁校验 `Q4` 借助 16 kB 部分唯一索引走纯索引扫描仅耗时 0.007 ms（提速 568.4 倍）；用户与车辆分页分别提速 195.1 倍与 147.6 倍；全量 7.9 万辆车监控 `Q7` 仅 25.852 ms，增量轮询 `Q6` 仅 0.024 ms；`v_user_ride_stats` 全量聚合耗时 60.139 ms，各项指标均全面达成第 3 章性能目标。

== 系统问题发现、改进与完善

结合双轴代码评审与执行计划剖析，完成三项关键改进：（1）轨迹上限并发竞态（评审发现）。并发上报可越过 2,000 点上限，且上报与自动锁车、手动关锁并发时，轨迹 `UPDATE` 未命中会被一律误报为 409；修复为在同一条 `UPDATE` 中复检 `jsonb_array_length(track) < 上限`，未命中时回查订单状态以区分「上限已满」与「订单已结束」，前端仅在服务端 `appended` 为真时延伸本地轨迹线，前后端三处同步修复。同轮评审发现 `nearby_bikes` 东西向包围盒按圆心纬度 `cos` 收缩，会把圆心极侧边缘的近车误剔出包络集，改为按赤道每度 111,320 m 放粗，以包络集略增换取不漏召回。（2）导入期触发器禁用的权限降级。`bikemanager` 非超级用户，`SET session_replication_role = replica` 不可用，`initdb` 落地为按名 `ALTER TABLE orders DISABLE TRIGGER`（表属主即可执行），并保留 REPLICA → ALTER → 告警继续三级降级。（3）执行计划诊断（尚未落地）。`nearby_bikes` 的 `abs(current_x - p_x) * 111320 <= r` 属非可搜索（Non-sargable）谓词，`idx_bikes_current_xy` 无法启用，7.9 万车辆规模下恒为顺序扫描；等价 `BETWEEN` 区间改写经基准验证可命中该索引的位图扫描（表 7-2 中 Q5 与 Q5′ 对照）。`heatmap_data` 的 `start_time::date` 日期过滤同理不可走索引。两项区间改写列入 8.2 节后续演进。

= 系统运行维护

== 部署复现与日常监控维护

系统支持四步快速复现：安装 PostgreSQL 17+ 创建 `bikemanager` 与 `bikedatabase`；按 `.env.example` 配置连接串、JWT 密钥与高德密钥；后端执行 `uv sync` 与 `uv run python scripts/init_db.py`（约 4.1 s）后启动 Uvicorn；前端 `npm install && npm run dev` 启动。测试库须与正式库隔离，防 pytest 清空业务数据。

日常运维层面，后端经 Loguru 将四级日志按日期分目录落盘（每日零点轮转、保留 14 天），暴露 `/health` 探针，Watchdog 单笔异常局部回滚隔离。常规运维与安全检查规范如表 8-1 所示。

#figure(
  three-line-table(
    columns: (18%, 20%, 62%),
    align: (left + horizon, center + horizon, left + horizon),
    header: ([运维项], [建议周期], [执行方式与校验标准]),
    ([逻辑全量备份], [每日凌晨], [执行 pg_dump -F c 压缩归档（当前约 3.8 MB），定期 pg_restore 演练]),
    ([分级日志巡检], [每日 / 实时], [检索 logs/YYYY-MM-DD/ERROR.log 与 WARNING.log 定位异常]),
    ([服务存活探测], [每 30 s], [请求 GET /health 校验返回 status=ok；确认 Watchdog 无异常退出]),
    ([安全与参数治理], [上线前 / 按需], [收敛 CORS 域名并启用 HTTPS；经 app_config 免重启热调时间刻度]),
  ),
  caption: [系统日常运行维护与巡检规范表],
) <tab-ops>

== 系统局限性与后续演进规划

客观评估现状，后续可沿三方向演进：（1）百万级车辆规模下将经纬度升级为 PostGIS `GEOGRAPHY(Point, 4326)` 并建 GiST 空间索引#cref(6)，同步落地 `nearby_bikes` 与 `heatmap_data` 的区间改写；（2）按 `start_time` 对 `orders` 与 `transactions` 实施按月声明式范围分区并归档历史冷数据；（3）上线前将模拟模式收敛为仅管理员或开发环境可用，接入第三方真实支付网关与完整信用分奖惩规则引擎。

#heading(numbering: none, outlined: true)[参考文献] <sec-refs>

#set par(first-line-indent: 0pt, hanging-indent: 2.2em, leading: 0.78em, spacing: 0.42em)
#set text(font: ("Times New Roman", "SimSun"), size: 10.5pt)

[1] 姜晓, 白璐斌, 楼夏寅, 等. 基于多尺度时空聚类的共享单车潮汐特征挖掘与需求预测研究[J]. 地球信息科学学报, 2022, 24(6): 1047-1060.

[2] YIN Z, HARDAWAY K, FENG Y, et al. Understanding the demand predictability of bike share systems: a station-level analysis[J]. Frontiers of Engineering Management, 2023, 10(3): 551-565.

[3] 马健. 共享单车骑行时空特征及影响因素研究[D]. 西安: 西安科技大学, 2021.

[4] 全国信息技术标准化技术委员会. 计算机软件文档编制规范: GB/T 8567—2006[S]. 北京: 中国标准出版社, 2006.

[5] PostgreSQL Global Development Group. PostgreSQL 17 Documentation[EB/OL]. [2026-12-10]. https://www.postgresql.org/docs/17/.

[6] OBE R, HSU L. PostGIS in action[M]. 3rd ed. Shelter Island: Manning Publications, 2021.

[7] RAMALHO L. Fluent Python: clear, concise, and effective programming[M]. 2nd ed. Sebastopol: O'Reilly Media, 2021.

[8] RAMIREZ S. FastAPI documentation[EB/OL]. [2026-12-10]. https://fastapi.tiangolo.com/.

[9] 王珊, 萨师煊. 数据库系统概论[M]. 5 版. 北京: 高等教育出版社, 2014.
