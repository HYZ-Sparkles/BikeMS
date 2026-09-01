import json

TRACKS = json.load(open('.zcode/tmp/tracks.json', encoding='utf-8'))

TEMPLATE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<link rel="stylesheet" href="https://cdn.bootcdn.net/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<style>
  html, body { margin: 0; height: 100%; }
  #wrap { display: flex; width: 100vw; height: 100vh; }
  .map { width: 50%; height: 100%; position: relative; }
  .map h4 { position: absolute; z-index: 999; top: 4px; left: 46px; margin: 0; background: #fff; padding: 2px 8px; }
</style>
</head>
<body>
<div id="wrap">
  <div class="map" id="osm"><h4>Left: OpenStreetMap (WGS84)</h4></div>
  <div class="map" id="amap"><h4>Right: AMap tiles (GCJ-02)</h4></div>
</div>
<script src="https://cdn.bootcdn.net/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<script>
  var m1 = L.map('osm');
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19}).addTo(m1);
  var m2 = L.map('amap');
  L.tileLayer('https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}', {maxZoom: 18}).addTo(m2);
  var tracks = __TRACKS__;
  var colors = ['#e11d48', '#2563eb', '#059669'];
  tracks.forEach(function (t, i) {
    L.polyline(t.points, {color: colors[i], weight: 3, opacity: 0.9}).addTo(m1);
    L.polyline(t.points, {color: colors[i], weight: 3, opacity: 0.9}).addTo(m2);
    L.circleMarker(t.points[0], {radius: 6, color: colors[i], fillColor: colors[i], fillOpacity: 1}).addTo(m1).addTo(m2);
    L.circleMarker(t.points[t.points.length - 1], {radius: 6, color: colors[i], fillColor: colors[i], fillOpacity: 1, stroke: false}).addTo(m1).addTo(m2);
  });
  m1.fitBounds(L.latLngBounds(tracks[0].points));
  m2.fitBounds(L.latLngBounds(tracks[0].points));
</script>
</body>
</html>
'''

html = TEMPLATE.replace('__TRACKS__', json.dumps(TRACKS, separators=(',', ':')))
path = '.zcode/tmp/coord_test_standalone.html'
open(path, 'w', encoding='utf-8').write(html)
print('written:', path, len(html), 'bytes')
