"""Place each company on the globe at its headquarters (city if known, else state/country centre)."""
import hashlib
import math

from markets import MARKETS, home_countries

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

CITIES.update({
    # China, Hong Kong, Taiwan
    "shanghai": (31.23, 121.47), "beijing": (39.90, 116.40), "shenzhen": (22.54, 114.06), "guangzhou": (23.13, 113.26),
    "hangzhou": (30.27, 120.16), "nanjing": (32.06, 118.80), "suzhou": (31.30, 120.59), "wuhan": (30.59, 114.31),
    "chengdu": (30.57, 104.07), "chongqing": (29.56, 106.55), "tianjin": (39.34, 117.36), "xiamen": (24.48, 118.09),
    "qingdao": (36.07, 120.38), "ningbo": (29.87, 121.54), "xi'an": (34.34, 108.94), "jinan": (36.65, 117.12),
    "zhengzhou": (34.75, 113.63), "changsha": (28.23, 112.94), "hefei": (31.82, 117.23), "fuzhou": (26.07, 119.30),
    "kunming": (25.04, 102.71), "dalian": (38.91, 121.61), "shenyang": (41.81, 123.43), "foshan": (23.02, 113.12),
    "dongguan": (23.02, 113.75), "zhuhai": (22.27, 113.58), "yibin": (28.77, 104.64), "renhuai": (27.81, 106.41),
    "hong kong": (22.32, 114.17), "kowloon": (22.32, 114.18), "central": (22.28, 114.16), "wan chai": (22.28, 114.17),
    "quarry bay": (22.29, 114.21), "taipei": (25.03, 121.57), "new taipei": (25.01, 121.47), "new taipei city": (25.01, 121.47),
    "hsinchu": (24.80, 120.97), "taoyuan": (24.99, 121.30), "taichung": (24.15, 120.67), "kaohsiung": (22.63, 120.30), "tainan": (22.99, 120.21),
    # Japan, Korea
    "tokyo": (35.68, 139.69), "osaka": (34.69, 135.50), "nagoya": (35.18, 136.91), "yokohama": (35.44, 139.64),
    "kyoto": (35.01, 135.77), "kobe": (34.69, 135.20), "toyota": (35.08, 137.16), "kawasaki": (35.53, 139.70),
    "fukuoka": (33.59, 130.40), "sapporo": (43.06, 141.35), "hiroshima": (34.39, 132.46), "saitama": (35.86, 139.65),
    "kariya": (34.99, 136.99), "hamamatsu": (34.71, 137.73), "sendai": (38.27, 140.87),
    "seoul": (37.57, 126.98), "suwon": (37.26, 127.03), "seongnam": (37.42, 127.13), "incheon": (37.46, 126.71),
    "busan": (35.18, 129.08), "pohang": (36.02, 129.34), "ulsan": (35.54, 129.31), "daejeon": (36.35, 127.38), "icheon": (37.27, 127.44),
    # Europe
    "london": (51.51, -0.13), "edinburgh": (55.95, -3.19), "manchester": (53.48, -2.24), "birmingham": (52.49, -1.89),
    "glasgow": (55.86, -4.25), "leeds": (53.80, -1.55), "bristol": (51.45, -2.59), "reading": (51.45, -0.98),
    "frankfurt": (50.11, 8.68), "munich": (48.14, 11.58), "berlin": (52.52, 13.40), "hamburg": (53.55, 9.99),
    "stuttgart": (48.78, 9.18), "düsseldorf": (51.23, 6.77), "dusseldorf": (51.23, 6.77), "cologne": (50.94, 6.96),
    "bonn": (50.74, 7.10), "walldorf": (49.31, 8.64), "wolfsburg": (52.42, 10.79), "leverkusen": (51.03, 6.98),
    "ludwigshafen": (49.48, 8.44), "darmstadt": (49.87, 8.65), "hanover": (52.38, 9.73), "hannover": (52.38, 9.73), "essen": (51.46, 7.01),
    "herzogenaurach": (49.57, 10.89), "bad homburg": (50.23, 8.62), "heidelberg": (49.40, 8.67),
    "paris": (48.86, 2.35), "courbevoie": (48.90, 2.26), "puteaux": (48.88, 2.24), "la défense": (48.89, 2.24), "lyon": (45.76, 4.84),
    "clermont-ferrand": (45.78, 3.09), "toulouse": (43.60, 1.44), "boulogne-billancourt": (48.84, 2.24), "rueil-malmaison": (48.88, 2.19),
    "issy-les-moulineaux": (48.82, 2.27), "levallois-perret": (48.89, 2.29), "saint-cloud": (48.84, 2.22), "marseille": (43.30, 5.37),
    "amsterdam": (52.37, 4.90), "rotterdam": (51.92, 4.48), "the hague": (52.08, 4.30), "eindhoven": (51.44, 5.48),
    "veldhoven": (51.42, 5.40), "almere": (52.37, 5.21), "heerlen": (50.89, 5.98), "utrecht": (52.09, 5.12),
    "zurich": (47.37, 8.54), "zürich": (47.37, 8.54), "basel": (47.56, 7.59), "geneva": (46.20, 6.14), "vevey": (46.46, 6.84),
    "zug": (47.17, 8.52), "baar": (47.20, 8.53), "schaffhausen": (47.70, 8.63), "lausanne": (46.52, 6.63),
    "milan": (45.46, 9.19), "rome": (41.90, 12.50), "turin": (45.07, 7.69), "trieste": (45.65, 13.78), "genoa": (44.41, 8.93),
    "bologna": (44.49, 11.34), "verona": (45.44, 10.99), "san donato milanese": (45.41, 9.27),
    "madrid": (40.42, -3.70), "barcelona": (41.39, 2.17), "bilbao": (43.26, -2.93), "valencia": (39.47, -0.38),
    "arteixo": (43.30, -8.51), "santander": (43.46, -3.81), "alcobendas": (40.54, -3.64),
    "stockholm": (59.33, 18.07), "gothenburg": (57.71, 11.97), "göteborg": (57.71, 11.97), "malmö": (55.60, 13.00),
    "solna": (59.36, 18.00), "sandviken": (60.62, 16.78), "södertälje": (59.20, 17.63),
    # Americas
    "toronto": (43.65, -79.38), "montreal": (45.50, -73.57), "montréal": (45.50, -73.57), "calgary": (51.05, -114.07),
    "vancouver": (49.28, -123.12), "ottawa": (45.42, -75.70), "waterloo": (43.46, -80.52), "laval": (45.61, -73.71), "edmonton": (53.55, -113.49),
    "são paulo": (-23.55, -46.63), "sao paulo": (-23.55, -46.63), "rio de janeiro": (-22.91, -43.17), "belo horizonte": (-19.92, -43.94),
    "curitiba": (-25.43, -49.27), "porto alegre": (-30.03, -51.23), "brasília": (-15.79, -47.88), "brasilia": (-15.79, -47.88),
    "osasco": (-23.53, -46.79), "barueri": (-23.51, -46.88), "jaraguá do sul": (-26.49, -49.07), "recife": (-8.05, -34.88),
    "mexico city": (19.43, -99.13), "ciudad de méxico": (19.43, -99.13), "monterrey": (25.69, -100.32), "san pedro garza garcía": (25.66, -100.40),
    "guadalajara": (20.66, -103.35), "zapopan": (20.72, -103.39),
    # Asia-Pacific, Middle East, Africa
    "sydney": (-33.87, 151.21), "melbourne": (-37.81, 144.96), "brisbane": (-27.47, 153.03), "perth": (-31.95, 115.86),
    "adelaide": (-34.93, 138.60), "canberra": (-35.28, 149.13), "north sydney": (-33.84, 151.21),
    "singapore": (1.29, 103.85),
    "riyadh": (24.71, 46.68), "jeddah": (21.49, 39.19), "dhahran": (26.29, 50.11), "al khobar": (26.22, 50.20), "dammam": (26.43, 50.10), "jubail": (27.01, 49.66),
    "johannesburg": (-26.20, 28.05), "sandton": (-26.11, 28.06), "cape town": (-33.92, 18.42), "durban": (-29.86, 31.02),
    "pretoria": (-25.75, 28.19), "stellenbosch": (-33.93, 18.86), "rosebank": (-26.15, 28.04),
    "jakarta": (-6.21, 106.85), "surabaya": (-7.25, 112.75), "bandung": (-6.92, 107.61), "tangerang": (-6.18, 106.63),
})

COUNTRIES = {
    "United States": (39.8, -98.6), "India": (22.0, 79.0), "Ireland": (53.35, -6.26),
    "United Kingdom": (51.51, -0.13), "Switzerland": (47.37, 8.54), "Netherlands": (52.37, 4.90),
    "Bermuda": (32.30, -64.78), "Jersey": (49.21, -2.13), "Canada": (43.65, -79.38),
    "Bahamas": (25.04, -77.35), "Singapore": (1.35, 103.82), "Israel": (32.09, 34.78),
    "Luxembourg": (49.61, 6.13), "Cayman Islands": (19.29, -81.37), "Belgium": (50.85, 4.35), "Austria": (48.21, 16.37),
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
    elif country in COUNTRIES and country not in home_countries(market):
        base, spread = COUNTRIES[country], 0.8
    else:  # somewhere in the market's own country, spread by its size
        v = MARKETS[market]["view"]
        base, spread = (v[0], v[1]), 3.0 * MARKETS[market]["step"] / 0.75
    dy, dx = _jitter(ticker, spread)
    return round(base[0] + dy, 3), round(base[1] + dx, 3)
