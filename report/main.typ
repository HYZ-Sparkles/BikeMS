#import "template.typ": tongji-report

#show: tongji-report.with(
  title: "BikeMS 共享单车管理系统设计与实现",
  subtitle: "基于 PostgreSQL 与前后端分离架构的数据库应用系统课程设计报告",
  university: "同 济 大 学",
  college: "计算机科学与技术学院",
  course: "数据库系统原理课程设计",
  major: "数据科学与大数据技术",
  student-id: "2452214",
  author: "霍宇哲",
  advisor: "李文根",
  date: "2026 年 12 月",
  logo: "assets/logo.png",
  abstract-text: [
    针对城市无桩共享单车高频并发开锁、实时位置追踪、欠费账务治理与时空分析需求，本文基于同济大学开源课程项目 TJU-DBD2025-bike-sharing 重构设计了 BikeMS 共享单车管理系统，遵循 GB/T 8567—2006 完成全生命周期文档编制。系统将业务规则下沉至 PostgreSQL 17.12，应用层专注认证与事务编排，构建五张业务表与两张参数表的第三范式模式，综合运用外键级联、CHECK 约束、部分唯一索引、三条触发器、九个过程与函数及四个统计视图，实现五项开锁校验、统一关锁结算、异常挂起与报修信用闭环。应用层基于 Python 3.13、FastAPI、SQLModel、asyncpg 与 Vue 3、高德地图 JS API、ECharts 6 构建，新增双值参数模拟模式与 Watchdog 自动锁车。在 102,355 条摩拜历史订单与 79,060 辆单车下，122 项集成测试全通，核心查询由毫秒级降至 0.05 ms 以内（最高提速 343 倍），全量监控约 47 ms，验证了系统的高一致性与优良性能。
  ],
  keywords: ("共享单车管理系统", "关系数据库设计", "PostgreSQL", "并发控制", "前后端分离"),
)

#include "chapters/ch01_02.typ"
#include "chapters/ch03.typ"
#include "chapters/ch04.typ"
#include "chapters/ch05.typ"
#include "chapters/ch06.typ"
#include "chapters/ch07_08.typ"
