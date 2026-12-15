"""Place each company on the globe at its headquarters (city if known, else state/country centre)."""
import hashlib
import math

US_STATES = {
    "AL": (32.8, -86.8), "AK": (61.4, -152.3), "AZ": (34.2, -111.7), "AR": (34.9, -92.4),
    "CA": (36.8, -119.4), "CO": (39.0, -105.5), "CT": (41.6, -72.7), "DE": (39.0, -75.5),
    "FL": (28.6, -82.4), "GA": (32.7, -83.4), "HI": (20.8, -156.3), "ID": (44.2, -114.6),
    "IL": (40.0, -89.2), "IN": (39.9, -86.3), "IA": (42.1, -93.5), "KS": (38.5, -98.4),
    "KY": (37.5, -85.3), "LA": (31.1, -92.0), "ME": (45.4, -69.2), "MD": (39.0, -76.8),
    "MA": (42.3, -71.8), "MI": (43.3, -84.5), "MN": (46.3, -94.3), "MS": (32.7, -89.7),
    "MO": (38.4, -92.5), "MT": (47.0, -109.6), "NE": (41.5, -99.8), "NV": (39.3, -116.6),
    "NH": (43.7, -71.6), "NJ": (40.2, -74.7), "NM": (34.4, -106.1), "NY": (42.9, -75.5),
    "NC": (35.6, -79.4), "ND": (47.5, -100.5), "OH": (40.3, -82.8), "OK": (35.6, -97.5),
    "OR": (43.9, -120.6), "PA": (40.9, -77.8), "RI": (41.7, -71.5), "SC": (33.9, -80.9),
    "SD": (44.4, -100.2), "TN": (35.9, -86.4), "TX": (31.5, -99.3), "UT": (39.3, -111.7),
    "VT": (44.1, -72.7), "VA": (37.5, -78.9), "WA": (47.4, -120.5), "WV": (38.6, -80.6),
    "WI": (44.6, -89.9), "WY": (43.0, -107.6), "DC": (38.9, -77.0),
}

CITIES = {
    # USA
    "new york": (40.71, -74.01), "san francisco": (37.77, -122.42), "san jose": (37.34, -121.89),
    "cupertino": (37.32, -122.03), "mountain view": (37.39, -122.08), "menlo park": (37.45, -122.18),
    "palo alto": (37.44, -122.14), "santa clara": (37.35, -121.95), "sunnyvale": (37.37, -122.04),
    "redmond": (47.67, -122.12), "seattle": (47.61, -122.33), "austin": (30.27, -97.74),
    "houston": (29.76, -95.37), "dallas": (32.78, -96.80), "irving": (32.81, -96.95),
    "chicago": (41.88, -87.63), "boston": (42.36, -71.06), "cambridge": (42.37, -71.11),
    "atlanta": (33.75, -84.39), "charlotte": (35.23, -80.84), "omaha": (41.26, -95.93),
    "minneapolis": (44.98, -93.27), "los angeles": (34.05, -118.24), "san diego": (32.72, -117.16),
    "denver": (39.74, -104.99), "philadelphia": (39.95, -75.17), "pittsburgh": (40.44, -79.99),
    "detroit": (42.33, -83.05), "cincinnati": (39.10, -84.51), "columbus": (39.96, -83.00),
    "miami": (25.76, -80.19), "phoenix": (33.45, -112.07), "las vegas": (36.17, -115.14),
    "st. louis": (38.63, -90.20), "indianapolis": (39.77, -86.16), "nashville": (36.16, -86.78),
    "washington": (38.91, -77.04), "arlington": (38.88, -77.10), "mclean": (38.93, -77.18),
    "stamford": (41.05, -73.54), "greenwich": (41.03, -73.63), "bentonville": (36.37, -94.21),
    "beaverton": (45.49, -122.80), "armonk": (41.13, -73.71), "purchase": (41.04, -73.71),
    "new brunswick": (40.49, -74.45), "rahway": (40.61, -74.28), "north chicago": (42.33, -87.84),
    "indianapolis, in": (39.77, -86.16), "foster city": (37.56, -122.27), "burbank": (34.18, -118.31),
    "salt lake city": (40.76, -111.89), "portland": (45.52, -122.68), "milwaukee": (43.04, -87.91),
    "richmond": (37.54, -77.44), "baltimore": (39.29, -76.61), "tampa": (27.95, -82.46),
    # India
    "mumbai": (19.08, 72.88), "navi mumbai": (19.03, 73.03), "thane": (19.22, 72.98),
    "pune": (18.52, 73.86), "bengaluru": (12.97, 77.59), "bangalore": (12.97, 77.59),
    "chennai": (13.08, 80.27), "hyderabad": (17.39, 78.49), "secunderabad": (17.44, 78.50),
    "new delhi": (28.61, 77.21), "delhi": (28.70, 77.10), "gurugram": (28.46, 77.03),
    "gurgaon": (28.46, 77.03), "noida": (28.54, 77.39), "faridabad": (28.41, 77.32),
    "kolkata": (22.57, 88.36), "ahmedabad": (23.02, 72.57), "gandhinagar": (23.22, 72.65),
    "vadodara": (22.31, 73.18), "surat": (21.17, 72.83), "jaipur": (26.91, 75.79),
    "lucknow": (26.85, 80.95), "kochi": (9.93, 76.27), "thrissur": (10.53, 76.21),
    "coimbatore": (11.02, 76.96), "chandigarh": (30.73, 76.78), "mohali": (30.70, 76.72),
    "ludhiana": (30.90, 75.86), "indore": (22.72, 75.86), "bhubaneswar": (20.30, 85.82),
    "visakhapatnam": (17.69, 83.22), "nagpur": (21.15, 79.09), "goa": (15.30, 74.12),
    "panaji": (15.49, 73.83), "mangaluru": (12.91, 74.86), "mangalore": (12.91, 74.86),
    "madurai": (9.93, 78.12), "kanpur": (26.45, 80.33), "raipur": (21.25, 81.63),
    "bhopal": (23.26, 77.41), "guwahati": (26.14, 91.74), "thiruvananthapuram": (8.52, 76.94),
    "jamshedpur": (22.80, 86.20), "aurangabad": (19.88, 75.34), "nashik": (19.99, 73.79),
    "rajkot": (22.30, 70.80), "vapi": (20.37, 72.90), "manipal": (13.35, 74.79),
    "valsad": (20.61, 72.93), "palwal": (28.14, 77.33), "dhanbad": (23.80, 86.43), "ranchi": (23.34, 85.31),
    "kumbakonam": (10.96, 79.38), "ernakulam": (9.98, 76.28), "gautam buddha nagar": (28.47, 77.51),
    "ghaziabad": (28.67, 77.45), "vallabh vidya nagar": (22.55, 72.92), "aluva": (10.11, 76.35),
    "gorakhpur": (26.76, 83.37), "udaipur": (24.59, 73.71), "srinagar": (34.08, 74.80), "karur": (10.96, 78.08),
    "mysore": (12.30, 76.64), "mysuru": (12.30, 76.64), "cuddalore": (11.75, 79.75), "greater noida": (28.47, 77.50),
    "shimla": (31.10, 77.17), "barnala": (30.38, 75.55), "panjim": (15.49, 73.83),
}

COUNTRIES = {
    "United States": (39.8, -98.6), "India": (22.0, 79.0), "Ireland": (53.35, -6.26),
    "United Kingdom": (51.51, -0.13), "Switzerland": (47.37, 8.54), "Netherlands": (52.37, 4.90),
    "Bermuda": (32.30, -64.78), "Jersey": (49.21, -2.13), "Canada": (43.65, -79.38),
    "Bahamas": (25.04, -77.35), "Singapore": (1.35, 103.82), "Israel": (32.09, 34.78),
}


def _jitter(ticker: str, spread: float) -> tuple[float, float]:
    """Deterministic small offset so companies in the same city don't sit on top of each other."""
    h = int(hashlib.md5(ticker.encode()).hexdigest(), 16)
    ang = (h % 3600) / 3600 * 2 * math.pi
    rad = spread * math.sqrt(((h >> 12) % 1000) / 1000)
    return rad * math.sin(ang), rad * math.cos(ang)


def locate(ticker: str, city: str | None, state: str | None, country: str | None, market: str):
    city_key = (city or "").strip().lower()
    if city_key in CITIES:
        base, spread = CITIES[city_key], 0.6
    elif market == "US" and state in US_STATES:
        base, spread = US_STATES[state], 1.6
    elif country in COUNTRIES and country not in ("United States", "India"):
        base, spread = COUNTRIES[country], 0.8
    else:
        base, spread = (COUNTRIES["United States"] if market == "US" else COUNTRIES["India"]), 3.0
    dy, dx = _jitter(ticker, spread)
    return round(base[0] + dy, 3), round(base[1] + dx, 3)
