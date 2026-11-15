import math


class LocationChecker:
    @staticmethod
    def valid(lat, lng) -> bool:
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            return False
        return (math.isfinite(lat) and math.isfinite(lng)
                and -90 <= lat <= 90 and -180 <= lng <= 180)

    @staticmethod
    def distance_m(lat1, lng1, lat2, lng2) -> float:
        r = 6371008.8
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp, dl = p2 - p1, math.radians(lng2 - lng1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * r * math.asin(min(1.0, math.sqrt(a)))

    def is_inside(self, lat, lng, point):
        """point: any mapping with lat, lng, radius_m. Returns (inside, distance_m).
        A point without coordinates or radius never matches."""
        if not self.valid(lat, lng):
            return False, None
        if point["lat"] is None or point["lng"] is None or point["radius_m"] is None:
            return False, None
        d = self.distance_m(float(lat), float(lng), point["lat"], point["lng"])
        return d <= point["radius_m"], d
