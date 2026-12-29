"""Tiny local stand-in for the OSRM /route endpoint, for offline demos and tests.

    python scripts/mock_osrm.py            # listens on :5001
    OSRM_BASE_URL=http://localhost:5001 python manage.py runserver

Returns a smooth fake road (straight line, +15% distance) in the real OSRM response format.
"""
import json
import math
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from routing.services import polyline  # noqa: E402


def hav(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * 3958.7613 * math.asin(math.sqrt(h))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        m = re.search(r"/route/v1/driving/([-\d.]+),([-\d.]+);([-\d.]+),([-\d.]+)", self.path)
        if not m:
            self.send_response(400); self.end_headers(); return
        lon1, lat1, lon2, lat2 = map(float, m.groups())
        n = 4000
        pts = [(lat1 + (lat2 - lat1) * i / n, lon1 + (lon2 - lon1) * i / n) for i in range(n + 1)]
        miles = hav(pts[0], pts[-1]) * 1.15
        body = json.dumps({"code": "Ok", "routes": [{
            "distance": miles * 1609.344, "duration": miles / 60 * 3600,
            "geometry": polyline.encode(pts, 6)}], "waypoints": []}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 5001), Handler).serve_forever()
