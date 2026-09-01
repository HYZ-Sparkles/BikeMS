import json, math, io, time, csv
import requests
from PIL import Image, ImageDraw

def parse_track(raw):
    pts = []
    for p in raw.strip().strip('"').replace('\\', '').split('#'):
        parts = p.split(',')
        if len(parts) == 2:
            try:
                pts.append([float(parts[0]), float(parts[1])])
            except ValueError:
                pass
    return pts

def minutes(t):
    hh, mm = t.split()[1].split(':')
    return int(hh) * 60 + int(mm)

def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])

def chaos_ratio(pts):
    total = sum(dist(a, b) for a, b in zip(pts, pts[1:]))
    direct = dist(pts[0], pts[-1])
    return total / direct if direct > 0 else 999

cands = []
seen = set()
with open('data/mobike_shanghai_sample_updated.csv', encoding='utf-8') as f:
    for row in csv.DictReader(f):
        oid = row['orderid']
        if oid in seen:
            continue
        seen.add(oid)
        try:
            pts = parse_track(row['track'])
        except Exception:
            continue
        if not (15 <= len(pts) <= 60):
            continue
        dur = minutes(row['end_time']) - minutes(row['start_time'])
        if dur < 0:
            dur += 24 * 60
        if not (8 <= dur <= 30):
            continue
        lons = [p[0] for p in pts]
        lats = [p[1] for p in pts]
        ext = max(max(lons) - min(lons), max(lats) - min(lats))
        if not (0.004 <= ext <= 0.015):
            continue
        r = chaos_ratio(pts)
        if r > 2.5:
            continue
        cands.append((len(pts), oid, round(ext, 4), round(r, 2), pts))

cands.sort(key=lambda c: -c[0])
print('top candidates (oid, npts, ext, ratio):', [(c[1], c[0], c[2], c[3]) for c in cands[:6]])
oid, pts = cands[0][1], cands[0][4]
print('selected order:', oid, 'points:', len(pts), 'ratio:', cands[0][3])
json.dump({'orderid': oid, 'points': pts}, open('.zcode/tmp/track_selected.json', 'w'))

ZOOM = 15
PAD = 0.003
lons = [p[0] for p in pts]
lats = [p[1] for p in pts]
lon0, lon1 = min(lons) - PAD, max(lons) + PAD
lat0, lat1 = min(lats) - PAD, max(lats) + PAD

def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    return (lon_deg + 180.0) / 360.0 * n, (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n

def wgs2gcj(lng, lat):
    a = 6378245.0
    ee = 0.00669342162296594323
    def tlat(x, y):
        r = -100.0 + 2.0*x + 3.0*y + 0.2*y*y + 0.1*x*y + 0.2*math.sqrt(abs(x))
        r += (20.0*math.sin(6.0*x*math.pi) + 20.0*math.sin(2.0*x*math.pi)) * 2.0/3.0
        r += (20.0*math.sin(y*math.pi) + 40.0*math.sin(y/3.0*math.pi)) * 2.0/3.0
        r += (160.0*math.sin(y/12.0*math.pi) + 320.0*math.sin(y*math.pi/30.0)) * 2.0/3.0
        return r
    def tlng(x, y):
        r = 300.0 + x + 2.0*y + 0.1*x*x + 0.1*x*y + 0.1*math.sqrt(abs(x))
        r += (20.0*math.sin(6.0*x*math.pi) + 20.0*math.sin(2.0*x*math.pi)) * 2.0/3.0
        r += (20.0*math.sin(x*math.pi) + 40.0*math.sin(x/3.0*math.pi)) * 2.0/3.0
        r += (150.0*math.sin(x/12.0*math.pi) + 300.0*math.sin(x/30.0*math.pi)) * 2.0/3.0
        return r
    dlat = tlat(lng - 105.0, lat - 35.0)
    dlng = tlng(lng - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = math.sin(radlat)
    magic = 1 - ee * magic * magic
    sq = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a * (1 - ee)) / (magic * sq) * math.pi)
    dlng = (dlng * 180.0) / (a / sq * math.cos(radlat) * math.pi)
    return lng + dlng, lat + dlat

def fetch(url, headers):
    for i in range(3):
        try:
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code == 200 and len(r.content) > 500:
                return Image.open(io.BytesIO(r.content)).convert('RGB')
        except Exception:
            pass
        time.sleep(0.4)
    return None

def build(tiles_url, headers, track_pts, out):
    xa0, ya0 = deg2num(lat0, lon0, ZOOM)
    xa1, ya1 = deg2num(lat1, lon1, ZOOM)
    x0, y0 = int(math.floor(min(xa0, xa1))), int(math.floor(min(ya0, ya1)))
    x1, y1 = int(math.floor(max(xa0, xa1))), int(math.floor(max(ya0, ya1)))
    W, H = (x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256
    canvas = Image.new('RGB', (W, H), (255, 255, 255))
    ok = fail = 0
    for tx in range(x0, x1 + 1):
        for ty in range(y0, y1 + 1):
            img = fetch(tiles_url.format(z=ZOOM, x=tx, y=ty), headers)
            if img:
                canvas.paste(img, ((tx - x0) * 256, (ty - y0) * 256))
                ok += 1
            else:
                fail += 1
    d = ImageDraw.Draw(canvas)
    for a, b in zip(track_pts, track_pts[1:]):
        px = (deg2num(a[1], a[0], ZOOM)[0] - x0) * 256
        py = (deg2num(a[1], a[0], ZOOM)[1] - y0) * 256
        qx = (deg2num(b[1], b[0], ZOOM)[0] - x0) * 256
        qy = (deg2num(b[1], b[0], ZOOM)[1] - y0) * 256
        d.line([px, py, qx, qy], fill=(225, 29, 72), width=5)
    for p in (track_pts[0], track_pts[-1]):
        px = (deg2num(p[1], p[0], ZOOM)[0] - x0) * 256
        py = (deg2num(p[1], p[0], ZOOM)[1] - y0) * 256
        d.ellipse([px-7, py-7, px+7, py+7], fill=(0, 0, 0))
    canvas.save(out)
    print(out, f'tiles ok={ok} fail={fail}', canvas.size)

gcj_pts = [list(wgs2gcj(p[0], p[1])) for p in pts]
UA = {'User-Agent': 'BikeMS-coord-check/1.0 (db course project)'}
AMAP_H = {'User-Agent': UA['User-Agent'], 'Referer': 'https://www.amap.com/'}
build('https://tile.openstreetmap.org/{z}/{x}/{y}.png', UA, pts, '.zcode/tmp/c3_osm_raw.png')
build('https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}', AMAP_H, pts, '.zcode/tmp/c3_amap_raw.png')
build('https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}', AMAP_H, gcj_pts, '.zcode/tmp/c3_amap_gcj.png')
