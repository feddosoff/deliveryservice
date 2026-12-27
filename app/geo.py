from __future__ import annotations

import math

from app.config import DEFAULT_CONFIG, ServiceConfig
from app.models import GeoPoint, TransportMode

EARTH_RADIUS_KM = 6371.0


def haversine_km(a: GeoPoint, b: GeoPoint) -> float:
    """Great-circle distance between two lat/lon points in kilometers."""
    lat1 = math.radians(a.lat)
    lat2 = math.radians(b.lat)
    dlat = math.radians(b.lat - a.lat)
    dlon = math.radians(b.lon - a.lon)
    sin_dlat = math.sin(dlat / 2.0)
    sin_dlon = math.sin(dlon / 2.0)
    h = sin_dlat * sin_dlat + math.cos(lat1) * math.cos(lat2) * sin_dlon * sin_dlon
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def urban_distance_km(
    a: GeoPoint,
    b: GeoPoint,
    config: ServiceConfig = DEFAULT_CONFIG,
) -> float:
    """Estimated urban street distance using road detour factor."""
    return haversine_km(a, b) * config.city_road_factor


def travel_time_min(
    a: GeoPoint,
    b: GeoPoint,
    transport: TransportMode,
    config: ServiceConfig = DEFAULT_CONFIG,
) -> tuple[float, float]:
    """Returns (distance_km, travel_minutes) for urban delivery."""
    dist_km = urban_distance_km(a, b, config)
    speed_kmh = config.speeds_kmh[transport]
    minutes = (dist_km / speed_kmh) * 60.0
    return dist_km, minutes


def midpoint(points: list[GeoPoint]) -> GeoPoint:
    """Arithmetic centroid of a list of coordinates (good for small city clusters)."""
    if not points:
        raise ValueError("Cannot compute midpoint of empty list")
    return GeoPoint(
        lat=sum(p.lat for p in points) / len(points),
        lon=sum(p.lon for p in points) / len(points),
    )
