"""核心查询性能基准（报告表 7-2 / 图 7-1 的数据来源，只读）。

对应用真实 SQL 逐条执行 EXPLAIN (ANALYZE, BUFFERS)，对比「索引启用」与
「会话级禁用索引扫描（enable_indexscan / bitmapscan / indexonlyscan = off）」
两种模式的执行时间：两种模式逐轮交替执行以抵消缓存与负载漂移，首轮预热
丢弃，其余轮次取最小值（后台任务只会正向抬高耗时，最小值最接近无竞争代价；
与 timeit 同一做法）。

只读保证：连接后立即 SET default_transaction_read_only = on，全部语句均为
EXPLAIN 包裹的 SELECT；禁索引只是会话级 planner GUC，不改任何库对象、不
影响其他会话。需先 scripts/init_db.py 导入全量数据后再跑。

用法（在 backend/ 下）：
    uv run python scripts/bench_perf.py
    uv run python scripts/bench_perf.py --rounds 9 --json bench.json
"""

import argparse
import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter

import asyncpg

from bikems.config import postgres_dsn

_DSN = postgres_dsn()
_RADIUS_M = 1000  # 附近检索半径，与接口默认值一致

# 与 routers/admin.py 车辆监控接口同款 SQL（LATERAL 内带 b.status = 1 谓词）
_MONITOR_SQL = """SELECT b.bike_id, b.status,
 CASE WHEN b.status = 1 THEN COALESCE(t.tx, t.sx, b.current_x) ELSE b.current_x END AS x,
 CASE WHEN b.status = 1 THEN COALESCE(t.ty, t.sy, b.current_y) ELSE b.current_y END AS y
 FROM bikes b
 LEFT JOIN LATERAL (
     SELECT od.start_location_x AS sx, od.start_location_y AS sy,
            (od.track -> -1 ->> 0)::double precision AS tx,
            (od.track -> -1 ->> 1)::double precision AS ty
     FROM orders od
     WHERE od.bike_id = b.bike_id AND od.status = 0 AND b.status = 1
     LIMIT 1
 ) t ON TRUE{where}
 ORDER BY b.bike_id"""

# 对照组：与 nearby_bikes 等价，仅把 abs() 包围盒换成可走 idx_bikes_current_xy 的
# BETWEEN 范围谓词（候选改写，未并入 procedures.sql）
_NEARBY_BETWEEN_SQL = """WITH candidate AS (
    SELECT b.bike_id, b.current_x, b.current_y, b.total_rides,
           6371000 * 2 * asin(sqrt(
               power(sin(radians(b.current_y - $2::float8) / 2), 2)
               + cos(radians($2::float8)) * cos(radians(b.current_y))
                 * power(sin(radians(b.current_x - $1::float8) / 2), 2)
           )) AS dist
      FROM bikes b
     WHERE b.status = 0 AND b.current_x IS NOT NULL AND b.current_y IS NOT NULL
       AND b.current_y BETWEEN $2::float8 - $3::float8 / 111320.0
                           AND $2::float8 + $3::float8 / 111320.0
       AND b.current_x BETWEEN $1::float8 - $3::float8 / 111320.0
                           AND $1::float8 + $3::float8 / 111320.0
)
SELECT c.bike_id, c.current_x, c.current_y, round(c.dist)::INTEGER, c.total_rides
  FROM candidate c
 WHERE c.dist <= $3::float8
 ORDER BY c.dist
 LIMIT 50"""


@dataclass
class Query:
    qid: str
    title: str
    sql: str
    args: tuple = ()
    # 模式 -> 各轮 (explain_ms, wall_ms)
    samples: dict[str, list[tuple[float, float]]] = field(
        default_factory=lambda: {"index_off": [], "index_on": []}
    )
    rows: int | None = None
    nodes: dict[str, list[str]] = field(default_factory=dict)


async def _pick_params(conn: asyncpg.Connection) -> dict:
    """挑最能压出计划差异的参数：订单最多的用户、至少 11 单的车、最繁忙的一天。"""
    cx, cy = await conn.fetchrow(
        "SELECT current_x, current_y FROM bikes WHERE status = 0 AND current_x IS NOT NULL"
        " GROUP BY 1, 2 ORDER BY count(*) DESC, 1, 2 LIMIT 1"
    )
    return {
        "uid": await conn.fetchval(
            "SELECT user_id FROM orders GROUP BY user_id ORDER BY count(*) DESC, user_id LIMIT 1"
        ),
        "bid": await conn.fetchval(
            "SELECT bike_id FROM orders GROUP BY bike_id HAVING count(*) >= 11"
            " ORDER BY count(*) ASC, bike_id LIMIT 1"
        ),
        "day": await conn.fetchval(
            "SELECT start_time::date FROM orders GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1"
        ),
        "cx": float(cx),
        "cy": float(cy),
        "min_day": await conn.fetchval("SELECT min(start_time)::date FROM orders"),
        "max_day": await conn.fetchval("SELECT max(start_time)::date FROM orders"),
    }


def _build_queries(p: dict) -> list[Query]:
    day0 = datetime.combine(p["day"], datetime.min.time())
    # 最繁忙一天居中的 7 日窗口（数据集尾部日期订单稀少，不能直接取 max_day）
    week_start = max(p["day"] - timedelta(days=3), p["min_day"])
    week_end = min(p["day"] + timedelta(days=3), p["max_day"])
    return [
        Query(
            "Q1", "用户历史分页",
            "SELECT order_id, bike_id, status, start_time, end_time, distance FROM orders"
            " WHERE user_id = $1 ORDER BY start_time DESC, order_id DESC LIMIT 20 OFFSET 0",
            (p["uid"],),
        ),
        Query(
            "Q2", "车辆历史分页",
            "SELECT u.username, o.order_id, o.status, o.start_time, o.end_time, o.distance,"
            " (o.track IS NOT NULL) AS has_track"
            " FROM orders o JOIN users u ON u.user_id = o.user_id"
            " WHERE o.bike_id = $1 ORDER BY o.start_time DESC, o.order_id DESC LIMIT 20 OFFSET 0",
            (p["bid"],),
        ),
        Query(
            "Q3", "单日订单统计",
            "SELECT COUNT(*) FROM orders"
            " WHERE start_time >= $1 AND start_time < $1::timestamp + interval '1 day'",
            (day0,),
        ),
        Query(
            "Q4", "开锁防重校验",
            "SELECT 1 FROM orders WHERE user_id = $1 AND status = 0",
            (p["uid"],),
        ),
        Query(
            "Q5", "附近检索 nearby_bikes",
            "SELECT * FROM nearby_bikes($1, $2, $3)",
            (p["cx"], p["cy"], _RADIUS_M),
        ),
        Query(
            "Q5'", "附近检索（BETWEEN 改写候选）",
            _NEARBY_BETWEEN_SQL,
            (p["cx"], p["cy"], _RADIUS_M),
        ),
        Query(
            "Q6", "骑行监控轮询 status=1",
            _MONITOR_SQL.format(where=" WHERE b.status = 1"),
        ),
        Query("Q7", "全量车辆监控", _MONITOR_SQL.format(where="")),
        Query(
            "Q8", "7 日热力网格",
            "SELECT x, y, weight FROM heatmap_data('start', $1::date, $2::date)",
            (week_start, week_end),
        ),
        Query("Q9", "v_user_ride_stats 全量聚合", "SELECT * FROM v_user_ride_stats"),
    ]


def _scan_nodes(node: dict) -> list[str]:
    """按出现顺序收集计划里的扫描节点（带索引名/表名），去重。"""
    found: list[str] = []
    if "Scan" in node.get("Node Type", ""):
        name = node.get("Index Name") or node.get("Relation Name") or ""
        found.append(f'{node["Node Type"]}({name})')
    for child in node.get("Plans", []):
        found.extend(n for n in _scan_nodes(child) if n not in found)
    return found


async def _set_mode(conn: asyncpg.Connection, mode: str) -> None:
    val = "on" if mode == "index_on" else "off"
    await conn.execute(
        f"SET enable_indexscan = {val}; SET enable_bitmapscan = {val};"
        f" SET enable_indexonlyscan = {val}"
    )


async def _measure(conn: asyncpg.Connection, q: Query, mode: str) -> None:
    await _set_mode(conn, mode)
    row = await conn.fetchrow(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {q.sql}", *q.args)
    raw = row[0]
    plan = (json.loads(raw) if isinstance(raw, str) else raw)[0]
    q.nodes[mode] = _scan_nodes(plan["Plan"])
    q.rows = plan["Plan"].get("Actual Rows")
    # 墙钟：不带 EXPLAIN 仪表的真实执行 + 客户端取回（仪表对逐行嵌套循环开销明显）
    started = perf_counter()
    got = await conn.fetch(q.sql, *q.args)
    q.samples[mode].append((plan["Execution Time"], (perf_counter() - started) * 1000))
    assert len(got) == (q.rows or 0), "墙钟行数与 EXPLAIN 不一致"


def _best(q: Query, mode: str, idx: int) -> float:
    return min(s[idx] for s in q.samples[mode][1:])  # 首轮预热丢弃，取最小值


def _ratio(q: Query) -> str:
    if not any("Index" in n for n in q.nodes["index_on"]):
        return "—（未走索引）"
    return f'{_best(q, "index_off", 0) / _best(q, "index_on", 0):.1f}×'


async def run(rounds: int) -> tuple[dict, list[Query]]:
    conn = await asyncpg.connect(_DSN)
    try:
        await conn.execute("SET default_transaction_read_only = on")
        info = {
            "server_version": await conn.fetchval("SHOW server_version"),
            "users": await conn.fetchval("SELECT count(*) FROM users"),
            "bikes": await conn.fetchval("SELECT count(*) FROM bikes"),
            "orders": await conn.fetchval("SELECT count(*) FROM orders"),
        }
        if not info["bikes"] or not info["orders"]:
            raise SystemExit("库内无业务数据，请先执行 scripts/init_db.py")
        queries = _build_queries(await _pick_params(conn))
        for _ in range(rounds):
            for q in queries:
                for mode in ("index_off", "index_on"):
                    await _measure(conn, q, mode)
    finally:
        await conn.close()
    return info, queries


def main() -> None:
    parser = argparse.ArgumentParser(description="BikeMS 核心查询性能基准（只读）")
    parser.add_argument("--rounds", type=int, default=7, help="总轮数（含 1 轮预热）")
    parser.add_argument("--json", type=Path, default=None, help="逐轮原始结果输出路径")
    args = parser.parse_args()
    if args.rounds < 2:
        raise SystemExit("--rounds 至少为 2")
    info, queries = asyncio.run(run(args.rounds))

    print(
        f"PostgreSQL {info['server_version']}｜users={info['users']} bikes={info['bikes']}"
        f" orders={info['orders']}｜{args.rounds} 轮交替执行，首轮丢弃取最小值"
    )
    print("| 编号 | 场景 | 返回行数 | 无索引 (ms) | 有索引 (ms) | 加速比 | 有索引扫描节点 |")
    print("|---|---|---|---|---|---|---|")
    for q in queries:
        print(
            f"| {q.qid} | {q.title} | {q.rows} | {_best(q, 'index_off', 0):.3f}"
            f" | {_best(q, 'index_on', 0):.3f} | {_ratio(q)} | {', '.join(q.nodes['index_on'])} |"
        )
    print("\n端到端墙钟最小值 (ms，含客户端取回结果)：")
    for q in queries:
        print(
            f"  {q.qid}: 无索引 {_best(q, 'index_off', 1):.3f}"
            f"｜有索引 {_best(q, 'index_on', 1):.3f}"
        )

    if args.json is not None:
        payload = {
            "info": info,
            "rounds": args.rounds,
            "queries": [
                {"qid": q.qid, "title": q.title, "rows": q.rows, "nodes": q.nodes, "samples": q.samples}
                for q in queries
            ],
        }
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
