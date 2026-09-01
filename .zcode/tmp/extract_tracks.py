import csv, json

tracks = []
with open('data/mobike_shanghai_sample_updated.csv', encoding='utf-8') as f:
    for row in csv.DictReader(f):
        raw = row['track'].strip().strip('"').replace('\\', '')
        pts = []
        for p in raw.split('#'):
            parts = p.split(',')
            if len(parts) == 2:
                try:
                    pts.append([float(parts[0]), float(parts[1])])
                except ValueError:
                    pass
        if len(pts) >= 2:
            tracks.append((len(pts), row['orderid'], pts))

tracks.sort(key=lambda t: -t[0])
sel = [{'orderid': oid, 'points': pts} for _, oid, pts in tracks[:3]]
with open('.zcode/tmp/tracks.json', 'w', encoding='utf-8') as f:
    json.dump(sel, f)
for s in sel:
    print(s['orderid'], len(s['points']), s['points'][0], s['points'][-1])
