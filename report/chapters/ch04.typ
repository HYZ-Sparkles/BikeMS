#import "../template.typ": three-line-table, code-block, cref

= 总体设计

== 应用系统总体设计

=== 系统总体分层架构

BikeMS 采用前后端分离的四层架构（表现层、接口与鉴权层、业务编排层、数据持久与规则层），如图 4-1 所示。表现层基于 Vue 3 经 `/api/v1` RESTful JSON 与后端交互；接口层依托 FastAPI 依赖注入完成 JWT 鉴权与参数强校验；业务编排层管理异步会话、Watchdog 守护协程与异常翻译；持久层将核心规则沉淀于 PostgreSQL，确保多入口并发操作无法绕过约束。

#figure(
  image("../assets/diagrams/fig4_1_architecture.svg", width: 93%),
  caption: [BikeMS 系统总体分层与前后端分离架构图],
) <fig-arch>

=== 功能模块划分与认证方案

系统纵向按业务域划分为七个高内聚功能模块，如图 4-2 所示；后端对应 auth、users、bikes、orders、sim、stats、admin 七个路由模块（故障报修与交易流水的端点分别随 admin、users 路由实现），前端对应登录、地图骑行、用户管理与分页签管理后台视图。所有列表接口统一返回包含 `items`、`total`、`page`、`page_size` 的分页结构。认证采用无状态 Bearer JWT，无需引入额外会话缓存：Axios 拦截器自动附加令牌并在 401 时清空状态回退登录页；改密时同事务更新 `password` 与 `pwd_changed_at`，鉴权依赖校验 `iat >= pwd_changed_at` 即可实现旧登录态全局失效。

#figure(
  image("../assets/diagrams/fig4_2_modules.svg", width: 94%),
  caption: [BikeMS 系统功能模块划分图],
) <fig-modules>

=== 项目工程目录结构

仓库采用前后端分离、`src` 包布局与 SQL 脚本集中管理结构，核心目录树如下：

#code-block(lang: "text", breakable: false, "BikeMS/
├── data/mobike_shanghai_sample_updated.csv  # 摩拜历史样本
├── docs/adr/                                # 14 份架构决策记录
├── backend/
│   ├── pyproject.toml / uv.lock             # uv 依赖与版本锁
│   ├── sql/                                 # 幂等脚本按序装载
│   │   ├── schema.sql / seed.sql            # 建表索引与刻度种子
│   │   └── triggers.sql / procedures.sql / views.sql
│   ├── src/bikems/                          # 核心包与 7 路由
│   │   ├── main.py / config.py / database.py / core.py
│   │   ├── models.py / schemas.py / timeutil.py / sql_scripts.py
│   │   ├── initdb.py / watchdog.py / routers/
│   ├── scripts/                             # 初始化 / 注册管理员 / 性能基准脚本
│   └── tests/                               # 12 套集成测试
├── frontend/src/                            # Vue 3 前端源码
└── logs/                                    # 按日期分级日志")

== 数据库总体设计

=== 概念结构设计

从六大业务域抽象出用户（`users`）、单车（`bikes`）、订单（`orders`）、故障报修（`faults`）与交易流水（`transactions`）五类业务实体。统计分析由上述实体衍生，无需独立实体；`app_config` 与 `app_state` 属系统运行参数表，不纳入业务 E-R 模型。表 4-1 至表 4-5 定义了五类核心实体的全部属性。

#figure(
  three-line-table(
    columns: (22%, 22%, 56%),
    align: (left + horizon, left + horizon, left + horizon),
    header: ([属性名], [中文含义], [业务语义说明]),
    ([user_id], [用户唯一标识], [系统分配的代理主键，全局唯一]),
    ([username / password], [用户名 / 口令], [3～20 字符唯一账号；12 轮 bcrypt 哈希]),
    ([balance / credit], [余额 / 信用分], [余额 ≥ 0 精确至分；信用初始 100，上限 200]),
    ([role], [用户角色], [0 普通用户，1 管理员]),
    ([pwd_changed_at], [最后改密时刻], [比对 JWT 签发时刻实现改密即失效]),
    ([created_at / last_login], [注册 / 登录时间], [应用层写 naive UTC，后者记录活跃度]),
  ),
  caption: [用户实体（users）属性定义表],
) <tab-ent-users>

#figure(
  three-line-table(
    columns: (22%, 22%, 56%),
    align: (left + horizon, left + horizon, left + horizon),
    header: ([属性名], [中文含义], [业务语义说明]),
    ([bike_id / status], [标识 / 车辆状态], [代理主键；0 正常、1 骑行、2 故障、3 报废]),
    ([current_x / current_y], [当前经纬度], [GCJ-02 坐标，仅关锁结算时定格写入，可空]),
    ([total_rides], [累计骑行次数], [关锁结算时加 1，用于车辆频次分析]),
    ([last_maintenance / created_at], [维护 / 录入时间], [修复故障时更新维护时刻；投放录入时刻]),
  ),
  caption: [单车实体（bikes）属性定义表],
) <tab-ent-bikes>

#figure(
  three-line-table(
    columns: (24%, 22%, 54%),
    align: (left + horizon, left + horizon, left + horizon),
    header: ([属性名], [中文含义], [业务语义说明]),
    ([order_id / user_id / bike_id], [订单与关联标识], [订单主键及关联用户、单车外键]),
    ([status], [订单状态], [0 进行中、1 已完成、2 异常（待支付挂起）]),
    ([start_time / end_time], [起止时间], [计费起点非空；关锁时刻骑行中为空]),
    ([start/end_location_x/y], [起终点坐标], [GCJ-02 经纬度，起点非空、终点骑行中为空]),
    ([track / distance], [轨迹 / 骑行距离], [JSONB 轨迹兼作实时位置；结算折线距离（米）]),
  ),
  caption: [订单实体（orders）属性定义表],
) <tab-ent-orders>

#figure(
  three-line-table(
    columns: (22%, 22%, 56%),
    align: (left + horizon, left + horizon, left + horizon),
    header: ([属性名], [中文含义], [业务语义说明]),
    ([fault_id / bike_id / user_id], [报修与关联标识], [主键；关联单车及报修人（删用户置空留历史）]),
    ([fault_type / description], [故障类型 / 描述], [0 刹车、1 轮胎、2 车锁、3 其他；选填 ≤ 500 字]),
    ([status], [报修状态], [0 待处理、1 已处理]),
    ([create_time / handled_time], [提交 / 处理时间], [报修提交时刻与管理员完成处置时刻]),
  ),
  caption: [故障报修实体（faults）属性定义表],
) <tab-ent-faults>

#figure(
  three-line-table(
    columns: (22%, 22%, 56%),
    align: (left + horizon, left + horizon, left + horizon),
    header: ([属性名], [中文含义], [业务语义说明]),
    ([transaction_id / user_id], [流水与用户标识], [流水主键及所属用户外键]),
    ([type / amount], [交易类型 / 金额], [0 充值（> 0），1 消费（≤ 0）]),
    ([related_id / create_time], [关联订单 / 时间], [消费流水关联订单号（充值空）；精确记账时刻]),
  ),
  caption: [交易流水实体（transactions）属性定义表],
) <tab-ent-trans>

五类实体间存在六组基数联系：用户与订单（1:N）、单车与订单（1:N）、用户与流水（1:N）、订单与消费流水（1:0..1）、用户与报修（0..1:N）、单车与报修（1:N）。完整概念模型 E-R 图如图 4-3 所示。

#figure(
  image("../assets/diagrams/fig4_3_er.svg", width: 93%),
  caption: [BikeMS 数据库概念模型 E-R 图],
) <fig-er>

=== 逻辑结构设计与规范化验证

按关系模式转换规则#cref(10)映射出七个标准关系模式（下划线为主键，斜体标外键）：

#[
  #set par(justify: false)
  （1）users(#underline[user_id], username, password, balance, credit, role, pwd_changed_at, created_at, last_login)

  （2）bikes(#underline[bike_id], status, current_x, current_y, total_rides, last_maintenance, created_at)

  （3）orders(#underline[order_id], _user_id_(FK), _bike_id_(FK), status, start_time, start_location_x, start_location_y, end_time, end_location_x, end_location_y, track, distance)

  （4）faults(#underline[fault_id], _bike_id_(FK), _user_id_(FK), fault_type, description, status, create_time, handled_time)

  （5）transactions(#underline[transaction_id], _user_id_(FK), type, amount, _related_id_(FK), create_time)

  （6）app_config(#underline[key], normal_value, sim_value) 与 app_state(#underline[id], sim_mode)
]

表 4-6 汇总了各关系表的完整性约束与外键级联策略。

#figure(
  three-line-table(
    columns: (15%, 14%, 34%, 37%),
    align: (left + horizon, left + horizon, left + horizon, left + horizon),
    header: ([关系表], [主键], [外键与级联策略], [域约束与用户自定义完整性]),
    ([users], [user_id], [无], [username UNIQUE；balance ≥ 0；credit ∈ [0, 200]；role ∈ {0, 1}]),
    ([bikes], [bike_id], [无], [status ∈ {0, 1, 2, 3} DEFAULT 0；total_rides DEFAULT 0]),
    ([orders], [order_id], [user_id / bike_id → CASCADE], [status ∈ {0, 1, 2}；部分唯一索引约束同人/同车至多一单 status=0]),
    ([faults], [fault_id], [bike_id → CASCADE；user_id → SET NULL], [fault_type ∈ [0, 3]；status ∈ {0, 1}；删用户保留故障历史]),
    ([transactions], [transaction_id], [user_id → CASCADE；related_id → SET NULL], [CHECK 强制 (type=0 ∧ amount > 0) ∨ (type=1 ∧ amount ≤ 0)]),
    ([app_config/state], [key / id], [无], [刻度值 > 0；app_state 强制 id = 1 单行语义]),
  ),
  caption: [逻辑关系模式完整性约束汇总表],
) <tab-integrity>

逐级开展关系规范化验证#cref(10)：（1）1NF 验证：全部标量列不可再分，`orders.track` 以 JSONB 整体封装轨迹序列，无多值列平铺，满足 1NF；（2）2NF 验证：七张表均采用单属性主键，非主属性完全依赖于主键，满足 2NF；（3）3NF 验证与工程取舍：`duration` 可由起止时间相减得出，`fee` 已由消费流水承载，落库将引入传递依赖与账目冲突，故坚决不落库；而 `distance` 为关锁时刻由轨迹折线一次性算出的不可变既成事实（历史单按直线回填），若不落库则全量聚合需反复解析 JSONB 执行三角运算，故作为结算产物落库，以极小可控冗余换取口径统一与高效聚合，整体满足 3NF 工程要求。
