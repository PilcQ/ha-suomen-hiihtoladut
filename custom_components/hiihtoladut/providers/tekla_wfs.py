"""Municipal map services built on Trimble (Tekla) OGC WFS.

Several Finnish towns publish their map layers through Tekla's OGC web
service (``/TeklaOGCWeb/WFS.ashx``). Riihimäki has a ``GIS:Ladut`` layer in
which every trail segment carries a ``Kentantila`` field ("Käytössä" or
"Ei käytössä"). Segments are grouped into trails by name and type, and a
trail counts as open only when enough of it is in use, so that one stray
segment does not flip the whole trail.

The layer has no grooming time. The data is refreshed hourly at the source.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from itertools import pairwise
from math import hypot
import re
from urllib.parse import quote, urlencode
from xml.etree import ElementTree as ET

from . import register
from .base import (
    Area,
    ProviderDataError,
    ProviderError,
    Trail,
    TrailProvider,
    TrailStatus,
    unrecognised,
)

GML = "{http://www.opengis.net/gml}"
GIS = "{http://www.tekla.com/schemas/GIS}"
FEATURE_MEMBER = f"{GML}featureMember"

STATE_IN_USE = "käytössä"
STATES = (STATE_IN_USE, "ei käytössä")
#: A trail is open when at least this share of its length is in use ...
OPEN_SHARE = 0.6
#: ... or at least this many kilometres of it, for long partly open trails.
OPEN_KM = 2.0

#: Zoom levels of the city map in metres per pixel, and the part of the
#: screen in pixels that a trail should fit in when its map is opened.
MAP_ZOOMS = (1, 2, 4, 8, 16)
MAP_FIT_PX = (700, 500)

LAJI_LABELS = {
    "t_Latu": "latu",
    "t_Valaistu_latu": "valaistu latu",
    "t_Valaistu_yhdyslatu": "valaistu yhdyslatu",
    "t_Tykkilatu": "tykkilatu",
    "t_Siirtymalatu": "siirtymälatu",
}


@dataclass(frozen=True, slots=True)
class TeklaSite:
    """One municipality's Tekla WFS service and trail layer."""

    id: str
    name: str
    wfs_url: str
    typename: str
    map_url: str | None = None
    map_base: str | None = None
    #: Layers to turn on. The map ignores the ones it does not have right now.
    map_layers: tuple[str, ...] = ()


SITES: dict[str, TeklaSite] = {
    site.id: site
    for site in (
        TeklaSite(
            id="riihimaki",
            name="Riihimäki",
            wfs_url="https://kartta.riihimaki.fi/TeklaOGCWeb/WFS.ashx",
            typename="GIS:Ladut",
            map_url="https://kartta.riihimaki.fi/IMS/",
            map_base="Opaskartta",
            # The city links to the first one, but shows it only at times.
            map_layers=("Latujen kunnossapitotieto", "Kuntopolut/Hiihtoladut"),
        ),
    )
}


def _slug(text: str) -> str:
    text = text.lower().translate(str.maketrans("äöå", "aoa"))
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _label(laji: str) -> str:
    return LAJI_LABELS.get(laji) or laji.removeprefix("t_").replace("_", " ").lower()


def trail_name(nimi: str, laji: str) -> str:
    """Readable trail name, e.g. "Riuttan kuntorata, tykkilatu"."""
    return f"{nimi.split('/')[0].strip()}, {_label(laji)}"


def _points(coordinates: str) -> list[tuple[float, float]]:
    """East and north of each point in a GML 2 coordinate string."""
    points = []
    for pair in coordinates.split():
        x, y, *_ = pair.split(",")
        points.append((float(x), float(y)))
    return points


def _length_m(points: list[tuple[float, float]]) -> float:
    """Length of a line in metres (projected CRS)."""
    return sum(hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in pairwise(points))


def map_link(site: TeklaSite, points: list[tuple[float, float]]) -> str | None:
    """Link that opens the city map at the trail with the trail layers on."""
    if not site.map_url or not site.map_base:
        return site.map_url
    query = [("layers", site.map_base), *(("lon", layer) for layer in site.map_layers)]
    if points:
        east, north = zip(*points, strict=True)
        need = max(
            (max(east) - min(east)) / MAP_FIT_PX[0], (max(north) - min(north)) / MAP_FIT_PX[1]
        )
        zoom = next((z for z in MAP_ZOOMS if z >= need), MAP_ZOOMS[-1])
        centre = f"{(min(north) + max(north)) / 2:.0f},{(min(east) + max(east)) / 2:.0f}"
        query += [("cp", centre), ("z", str(zoom))]
    return f"{site.map_url}?{urlencode(query, quote_via=quote, safe=',')}"


def _field(feature: ET.Element, name: str) -> str | None:
    element = feature.find(f"{GIS}{name}")
    text = element.text.strip() if element is not None and element.text else ""
    return text or None


@dataclass
class _Group:
    nimi: str
    laji: str
    total_m: float = 0.0
    open_m: float = 0.0
    segments: int = 0
    segments_open: int = 0
    segments_known: int = 0
    points: list[tuple[float, float]] = field(default_factory=list)


def is_open(open_km: float, total_km: float) -> bool:
    """Decide from open and total length whether a trail is in use."""
    if total_km <= 0:
        return False
    return open_km / total_km >= OPEN_SHARE or open_km >= OPEN_KM


def parse_trails(xml: str, site: TeklaSite) -> tuple[list[Trail], str | None]:
    """Group the trail segments of a WFS response into trails.

    Also returns a description of the problem when no segment has a known state.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as err:
        raise ProviderDataError(f"Tekla WFS: invalid XML: {err}") from err
    if root.tag.endswith("ExceptionReport") or root.tag.endswith("ServiceExceptionReport"):
        raise ProviderDataError(f"Tekla WFS: service error: {''.join(root.itertext()).strip()}")

    groups: dict[tuple[str, str], _Group] = defaultdict(lambda: _Group("", ""))
    states: set[str | None] = set()
    fields: set[str] = set()
    for member in root.iter(FEATURE_MEMBER):
        feature = next(iter(member), None)
        if feature is None:
            continue
        fields.update(child.tag.rpartition("}")[2] for child in feature)
        nimi = _field(feature, "Nimi")
        laji = _field(feature, "Laji") or ""
        if not nimi:  # short unnamed connectors, not trails of their own
            continue
        coords = feature.find(f".//{GML}coordinates")
        points = _points(coords.text) if coords is not None and coords.text else []
        length = _length_m(points)
        group = groups[(nimi, laji)]
        group.nimi, group.laji = nimi, laji
        group.total_m += length
        group.points += points
        group.segments += 1
        state = (_field(feature, "Kentantila") or "").lower()
        states.add(state)
        group.segments_known += state in STATES
        if state == STATE_IN_USE:
            group.open_m += length
            group.segments_open += 1

    if fields and not groups:
        raise ProviderDataError(f"Tekla WFS: no named trails, fields: {', '.join(sorted(fields))}")
    problem = unrecognised(states, STATES, "trail states")
    if groups and not any(states):
        problem = "the trail state field is missing or empty"

    trails = []
    for group in groups.values():
        total_km = group.total_m / 1000
        open_km = group.open_m / 1000
        status = TrailStatus.OPEN if is_open(open_km, total_km) else TrailStatus.CLOSED
        if not group.segments_known:  # never claim closed without knowing
            status = TrailStatus.UNKNOWN
        trails.append(
            Trail(
                id=_slug(f"{group.nimi.split('/')[0]} {group.laji.removeprefix('t_')}"),
                name=trail_name(group.nimi, group.laji),
                status=status,
                length_km=round(total_km, 2),
                open_km=round(open_km, 2) if group.segments_known else None,
                lit="valaistu" in group.laji.lower(),
                url=map_link(site, group.points),
                extra={
                    "segments": group.segments,
                    "segments_open": group.segments_open,
                },
            )
        )
    return sorted(trails, key=lambda t: t.name), problem


@register
class TeklaWfsProvider(TrailProvider):
    """Municipal Tekla OGC WFS map services (Riihimäki)."""

    key = "tekla_wfs"
    name = "Kunnan karttapalvelu (Tekla WFS)"
    default_scan_interval = timedelta(hours=1)

    async def async_get_areas(self) -> list[Area]:
        """Return the configured municipalities."""
        return [Area(site.id, site.name) for site in SITES.values()]

    async def async_get_trails(self, area_id: str) -> list[Trail]:
        """Fetch every segment of the trail layer and group them."""
        try:
            site = SITES[area_id]
        except KeyError as err:
            raise ProviderError(f"Tekla WFS: unknown area {area_id}") from err
        self.data_problem = None
        xml = await self._get_text(
            site.wfs_url,
            params={
                "SERVICE": "WFS",
                "VERSION": "1.0.0",
                "REQUEST": "GetFeature",
                "TYPENAME": site.typename,
                # The service returns only 100 features without this.
                "MAXFEATURES": "5000",
            },
        )
        # Up to 5000 map features: too slow for the event loop.
        trails, self.data_problem = await asyncio.to_thread(parse_trails, xml, site)
        return trails
