"""Find a city's position and time zone in the bundled GeoNames list (offline)."""
from __future__ import annotations

import gzip
from dataclasses import dataclass
from pathlib import Path

from assistant.core.matching import normalize

CITIES = Path(__file__).resolve().parent.parent / "data" / "cities.tsv.gz"


@dataclass(frozen=True)
class Place:
    name: str
    country: str     # two letters, e.g. "PK"
    lat: float
    lon: float
    zone: str


def find_place(spoken: str, country: str | None = None, home: str | None = None) -> Place | None:
    """The place with this name or spelling: in `country` if given, else in the user's `home`
    country if there is one, else the biggest. The file is sorted by population."""
    wanted = normalize(spoken)
    if not wanted:
        return None
    first = wanted.split()[0]
    ranked: dict[int, Place] = {}
    with gzip.open(CITIES, "rt", encoding="utf-8") as lines:
        for line in lines:
            if first not in line.lower():              # skip most lines before the slower checks
                continue
            name, code, lat, lon, zone, others = line.rstrip("\n").split("\t")
            if country and code != country.upper():
                continue
            own_name = normalize(name) in (wanted, f"{wanted} city")
            if not own_name and wanted not in [normalize(o) for o in others.split("|")]:
                continue
            place = Place(name, code, float(lat), float(lon), zone)
            rank = (0 if home and code == home.upper() else 2) + (0 if own_name else 1)
            ranked.setdefault(rank, place)
    return ranked[min(ranked)] if ranked else None
