本项目基于 https://github.com/ChiaroShiro/TJU-DBD2025-bike-sharing 重构

本项目使用postgreSQL数据库，在进行项目复现时具备前置工作：
1. 安装 PostgreSQL（如果需要）
2. 创建数据库和用户（用 postgres 超级用户执行）：
```
CREATE USER bikemanager WITH PASSWORD '123456';
CREATE DATABASE bikedatabase OWNER bikemanager;
```
3. 配置 .env 文件
4. 执行 SQL 脚本（schema, triggers, procedures, views）
5. 运行 init_db.py 初始化数据