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
    针对城市无桩共享单车运营中高频并发开锁、实时位置追踪、欠费账务治理与时空数据分析等核心需求，本文严格遵循国家标准 GB/T 8567—2006 软件工程文档规范，完成了 BikeMS 共享单车管理系统的全生命周期设计与实现。系统采用“核心业务规则下沉数据库层、应用层专注认证与事务编排”的设计思路，基于 PostgreSQL 17.12 构建包含五张核心业务表与两张运行参数表的第三范式关系模式，综合运用外键级联策略、CHECK 约束、部分唯一索引、三条业务触发器、九个存储过程与函数及四个只读统计视图，实现了五项开锁前置校验、统一关锁结算、异常订单挂起与故障报修信用闭环。应用层采用 Python 3.13、FastAPI、SQLModel、asyncpg 与 Vue 3、高德地图 JS API、ECharts 协同构建，并设计了基于双值参数表的全局模拟模式与 Watchdog 静止自动锁车机制。在 102,355 条上海摩拜真实历史订单与 79,060 辆单车数据规模下，122 项自动化集成测试全部通过，分页与开锁校验等核心查询经索引优化后由毫秒级降至 0.05 ms 以内（最高提速 343 倍），全量车辆监控查询约 47 ms，验证了系统架构的高一致性与优良性能。
  ],
  keywords: ("共享单车管理系统", "关系数据库设计", "PostgreSQL", "并发控制", "前后端分离"),
)

#include "chapters/ch01_02.typ"
#include "chapters/ch03.typ"
#include "chapters/ch04.typ"
#include "chapters/ch05.typ"
#include "chapters/ch06.typ"
#include "chapters/ch07_08.typ"
