"""Profile mobike_shanghai_sample_updated.csv for import-quality issues (stdlib only)."""
import csv
import math
from collections import Counter
from datetime import datetime

PATH = r"E:\tongji\Da Er Xia\数据库系统原理\作业\大作业与前沿探索\BikeMS\data\mobike_shanghai_sample_updated.csv"

rows = 0
orderids, bikeids, userids = set(), set(), set()
dup_orderid = 0
empty = Counter()
t_min, t_max = None, None
end_before_start = 0
durations = []
outside_bbox = Counter()
same_start_end = 0
dist_zero_1m = 0
track_lens = []
track_first_is_start = 0
track_last_is_end = 0
track_sorted_by_x = 0
track_unsorted = 0
no_track = 0
bad_track_points = 0
bad_track_rows = 0
speed_gt40 = 0
dur_le1min = 0
FMT = "%Y-%m-%d %H:%M"

# Shanghai GCJ-02 bbox (generous)
LON0, LON1, LAT0, LAT1 = 120.8, 122.0, 30.6, 31.9


def dist_km(lon1, lat1, lon2, lat2):
    r = 6371.0
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return r * math.hypot(x, y) * 1000  # meters


with open(PATH, newline="", encoding="utf-8") as f:
    r = csv.DictReader(f)
    for row in r:
        rows += 1
        oid = row["orderid"]
        if oid in orderids:
            dup_orderid += 1
        orderids.add(oid)
        bikeids.add(row["bikeid"])
        userids.add(row["userid"])
        for col in ("start_time", "end_time", "start_location_x", "start_location_y",
                    "end_location_x", "end_location_y", "track"):
            if not row[col].strip():
                empty[col] += 1

        st = datetime.strptime(row["start_time"], FMT)
        et = datetime.strptime(row["end_time"], FMT)
        t_min = st if t_min is None else min(t_min, st)
        t_max = et if t_max is None else max(t_max, et)
        dur = (et - st).total_seconds() / 60
        if dur < 0:
            end_before_start += 1
        durations.append(dur)
        if dur <= 1:
            dur_le1min += 1

        sx, sy = float(row["start_location_x"]), float(row["start_location_y"])
        ex, ey = float(row["end_location_x"]), float(row["end_location_y"])
        for name, lon, lat in (("start", sx, sy), ("end", ex, ey)):
            if not (LON0 <= lon <= LON1 and LAT0 <= lat <= LAT1):
                outside_bbox[name] += 1
        d = dist_km(sx, sy, ex, ey)
        if abs(sx - ex) < 1e-9 and abs(sy - ey) < 1e-9:
            same_start_end += 1
        elif d < 1:
            dist_zero_1m += 1
        if dur > 0 and d / (dur / 60) > 40:
            speed_gt40 += 1

        tr = row["track"].strip()
        if not tr:
            no_track += 1
            continue
        pts = []
        bad_pts = 0
        for p in tr.split("#"):
            if not p:
                continue
            try:
                lon, lat = map(float, p.split(","))
                pts.append((lon, lat))
            except ValueError:
                bad_pts += 1
        if bad_pts:
            bad_track_points += bad_pts
            bad_track_rows += 1
        if not pts:
            no_track += 1
            continue
        track_lens.append(len(pts))
        if pts[0] == (sx, sy):
            track_first_is_start += 1
        if pts[-1] == (ex, ey):
            track_last_is_end += 1
        xs = [p[0] for p in pts]
        if xs == sorted(xs):
            track_sorted_by_x += 1
        else:
            track_unsorted += 1

durations.sort()
n = len(durations)
pct = lambda q: durations[min(n - 1, int(q * n))]
print(f"rows={rows} unique_orders={len(orderids)} dup_orderid={dup_orderid}")
print(f"unique_bikes={len(bikeids)} unique_users={len(userids)}")
print(f"time_span={t_min} .. {t_max}")
print(f"empty_cells={dict(empty)} no_track={no_track}")
print(f"end_before_start={end_before_start} same_start_end={same_start_end} dist<1m={dist_zero_1m}")
print(f"duration_min: p1={pct(.01):.1f} p50={pct(.5):.1f} p99={pct(.99):.1f} max={durations[-1]:.1f} min={durations[0]:.1f}")
print(f"duration<=1min={dur_le1min} speed>40km/h={speed_gt40}")
print(f"outside_bbox={dict(outside_bbox)}")
if track_lens:
    track_lens.sort()
    m = len(track_lens)
    print(f"track_points: min={track_lens[0]} p50={track_lens[m//2]} p99={track_lens[int(.99*m)]} max={track_lens[-1]}")
print(f"track_first==start={track_first_is_start} track_last==end={track_last_is_end}")
print(f"bad_track_points={bad_track_points} in {bad_track_rows} rows")
print(f"track_sorted_by_x={track_sorted_by_x} track_unsorted={track_unsorted} (of {len(track_lens)} with track)")
