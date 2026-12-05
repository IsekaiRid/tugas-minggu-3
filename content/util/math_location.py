import math

EARTH_R = 6_371_000.0
METERS_PER_DEGREE = 111320.0
DEFAULT_WEIGHT_KG = 60.0
MAX_STEP_DT = 60.0
MAX_SPEED_KMH = 25.0

MET_TABLE = (
    (1.0, 1.3),
    (3.2, 2.0),
    (4.8, 3.0),
    (5.6, 3.5),
    (6.4, 4.3),
    (8.0, 7.0),
    (9.7, 9.0),
    (11.3, 10.5),
    (12.9, 12.0),
    (14.5, 13.5),
)
MET_MAX = 15.0


def distance_m(lat1, lon1, lat2, lon2):
    dy = (lat2 - lat1) * METERS_PER_DEGREE
    dx = (lon2 - lon1) * METERS_PER_DEGREE * math.cos(math.radians((lat1 + lat2) * 0.5))
    return math.hypot(dx, dy)


def path_length(segments):
    total = 0.0
    for seg in segments:
        for (la1, lo1), (la2, lo2) in zip(seg, seg[1:]):
            total += distance_m(la1, lo1, la2, lo2)
    return total


def is_valid_coord(lat, lon):
    return -90 <= lat <= 90 and -180 <= lon <= 180


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    )
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def met_for_speed(kmh):
    for limit, met in MET_TABLE:
        if kmh < limit:
            return met
    return MET_MAX


def calories_from_movement(distance_m, seconds, weight_kg):
    if distance_m <= 0 or seconds <= 0:
        return 0.0
    effective_seconds = min(seconds, MAX_STEP_DT)
    speed_kmh = distance_m / seconds * 3.6
    if speed_kmh > MAX_SPEED_KMH:
        return 0.0
    return met_for_speed(speed_kmh) * weight_kg * effective_seconds / 3600.0


def valid_weight(kg):
    try:
        kg = float(kg)
        return kg if 20 <= kg <= 300 else DEFAULT_WEIGHT_KG
    except (TypeError, ValueError):
        return DEFAULT_WEIGHT_KG


def fmt_distance(meters):
    return f"{meters / 1000:.2f} km"


def fmt_clock(seconds, paused=False):
    h, rem = divmod(int(max(0, seconds)), 3600)
    m, s = divmod(rem, 60)
    suffix = "  (jeda otomatis)" if paused else ""
    return f"{h:02d}:{m:02d}:{s:02d}{suffix}"


def path_length_haversine(segments):
    total = 0.0
    for seg in segments:
        for (lat1, lon1), (lat2, lon2) in zip(seg, seg[1:]):
            total += haversine_m(lat1, lon1, lat2, lon2)
    return total


def movement_meters_calories(lat1, lon1, lat2, lon2, seconds, weight_kg):
    if seconds <= 0:
        return 0.0, 0.0
    distance = haversine_m(lat1, lon1, lat2, lon2)
    calories = calories_from_movement(distance, seconds, weight_kg)
    speed_kmh = distance / seconds * 3.6
    if speed_kmh > MAX_SPEED_KMH:
        return 0.0, 0.0
    return distance, calories