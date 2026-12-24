"""Distance and ETA. The user's address point is the lat/lng saved with their address. Without one (eval tokens only
send a city) it falls back to the city centre. No external geocoding.

ETA (minutes) = prep_minutes + travel_minutes
travel_minutes = ceil(haversine_km * ROAD_FACTOR / RIDER_SPEED_KMPH * 60)
"""
import math

from app.config import RIDER_SPEED_KMPH, ROAD_FACTOR

CITY_CENTRES = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}
CITY_ALIASES = {"bangalore": "bengaluru", "bombay": "mumbai", "new delhi": "delhi", "madras": "chennai"}
CITY_NAMES = {"bengaluru": "Bengaluru", "mumbai": "Mumbai", "delhi": "Delhi",
              "hyderabad": "Hyderabad", "chennai": "Chennai", "pune": "Pune"}


def normalise_city(city: str) -> str | None:
    key = (city or "").strip().lower()
    key = CITY_ALIASES.get(key, key)
    return CITY_NAMES.get(key)


def city_centre(city: str) -> tuple[float, float]:
    name = normalise_city(city)
    if not name:
        raise ValueError(f"Twiggy delivers in {', '.join(CITY_NAMES.values())} only")
    return CITY_CENTRES[name.lower()]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def travel_minutes(km: float) -> int:
    return math.ceil(km * ROAD_FACTOR / RIDER_SPEED_KMPH * 60)


MAX_KM_FROM_CENTRE = 50


def address_point(city: str, lat: float | None, lng: float | None) -> tuple[float, float]:
    """Where to measure delivery distance to. A given point must really be in the chosen city."""
    centre = city_centre(city)
    if lat is None and lng is None:
        return centre
    if lat is None or lng is None:
        raise ValueError("Send both lat and lng")
    if haversine_km(*centre, lat, lng) > MAX_KM_FROM_CENTRE:
        raise ValueError(f"That location is not in {normalise_city(city)}")
    return lat, lng
