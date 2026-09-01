import json, math, io, time
import requests
from PIL import Image, ImageDraw

ZOOM = 13
PAD = 0.012

tracks = json.load(open('.zcode/tmp/tracks.json', encoding='utf-8'))
track = max(tracks, key=lambda t: len(t['points']))['points']
lons = [p[0] for p in track]
lats = [p[1] for p in track]
lon0, lon1 = min(lons) - PAD, max(lons) + PAD
lat0, lat1 = min(lats) - PAD, max(lats) + PAD
print('track orderid(points):', len(track), 'bbox:', round(lon0,4), round(lat0,4), round(lon1,4), round(lat1,4))

def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    return (lon_deg + 180.0) / 360.0 * n, (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n

def tile_range(lat_a, lon_a, lat_b, lon_b, zoom):
    xa, ya = deg2num(lat_a, lon_a, zoom)
    xb, yb = deg2num(lat_b, lon_b, zoom)
    return min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb)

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
        except Exception as e:
            pass
        time.sleep(0.5)
    return None

def build(tiles_url, headers, pts, out):
    xa0, ya0, xa1, ya1 = tile_range(lat0, lon0, lat1, lon1, ZOOM)
    x0, y0 = int(math.floor(xa0)), int(math.floor(ya0))
    x1, y1 = int(math.floor(xa1)), int(math.floor(ya1))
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
    for a, b in zip(pts, pts[1:]):
        px = (deg2num(a[1], a[0], ZOOM)[0] - x0) * 256
        py = (deg2num(a[1], a[0], ZOOM)[1] - y0) * 256
        qx = (deg2num(b[1], b[0], ZOOM)[0] - x0) * 256
        qy = (deg2num(b[1], b[0], ZOOM)[1] - y0) * 256
        d.line([px, py, qx, qy], fill=(225, 29, 72), width=4)
    sx, sy = pts[0], pts[-1]
    for p, lab in ((sx, 'S'), (sy, 'E')):
        px = (deg2num(p[1], p[0], ZOOM)[0] - x0) * 256
        py = (deg2num(p[1], p[0], ZOOM)[1] - y0) * 256
        d.ellipse([px-6, py-6, px+6, py+6], fill=(0, 0, 0))
    canvas.save(out)
    print(out, f'tiles ok={ok} fail={fail}', canvas.size)

gcj_pts = [list(wgs2gcj(p[0], p[1])) for p in track]

UA = {'User-Agent': 'BikeMS-coord-check/1.0 (db course project)'}
build('https://tile.openstreetmap.org/{z}/{x}/{y}.png', UA, track, '.zcode/tmp/cmp_osm_raw.png')
build('https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}',
      {'User-Agent': UA['User-Agent'], 'Referer': 'https://www.amap.com/'}, track, '.zcode/tmp/cmp_amap_raw.png')
build('https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}',
      {'User-Agent': UA['User-Agent'], 'Referer': 'https://www.amap.com/'}, gcj_pts, '.zcode/tmp/cmp_amap_gcj.png')
