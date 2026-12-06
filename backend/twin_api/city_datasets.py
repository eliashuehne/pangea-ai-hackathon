"""Canonical dataset identities and mappings to existing revision storage keys."""

from dataclasses import dataclass, replace
from typing import Literal

StorageKind = Literal["band", "layer", "asset", "city"]


@dataclass(frozen=True)
class OpenOutput:
    provider: str
    key: str
    kind: StorageKind
    country: str | None = None


@dataclass(frozen=True)
class CityDataset:
    id: str
    title: str
    band: str | None = None
    feature: str | None = None
    scene: str | None = None
    open_output: OpenOutput | None = None
    aliases: tuple[str, ...] = ()
    extra_storage: tuple[tuple[StorageKind, str], ...] = ()

    @property
    def public_layer(self) -> str:
        return f"public.{self.id}"

    def storage_keys(self, kind: StorageKind) -> tuple[str, ...]:
        keys = [key for storage_kind, key in self.extra_storage if storage_kind == kind]
        if self.band and kind == "band":
            keys.append(self.band)
        if self.feature and kind == "layer":
            keys.append(f"osm.{self.feature}")
        if self.open_output and self.open_output.kind == kind:
            keys.append(self.open_output.key)
        return tuple(keys)


# The original import slugs are stable, independently of the display title.
DISCOVERY_CATEGORIES = {
    "Terrain and imagery": (
        CityDataset("elevation", "Elevation", band="elevation"),
        CityDataset("slope", "Slope", band="slope"),
        CityDataset("aspect", "Aspect"),
        CityDataset("contours", "Contours"),
        CityDataset("terrain-roughness", "Terrain roughness"),
        CityDataset("soil-type", "Soil type"),
        CityDataset("bedrock", "Bedrock"),
        CityDataset("lidar", "LiDAR"),
        CityDataset("aerial-imagery", "Aerial imagery",
                    open_output=OpenOutput("Spanish IGN / PNOA", "ortho", "city", "ES")),
        CityDataset("satellite-imagery", "Satellite imagery",
                    scene="find_scenes",
                    extra_storage=(("city", "ortho/sentinel2.png"),)),
    ),
    "Roads and streets": (
        CityDataset("road-centerlines", "Road centerlines", feature="roads"),
        CityDataset("road-class", "Road class"),
        CityDataset("intersections", "Intersections"),
        CityDataset("bridges", "Bridges"),
        CityDataset("tunnels", "Tunnels"),
        CityDataset("speed-limits", "Speed limits"),
        CityDataset("lanes", "Lanes"),
        CityDataset("sidewalks", "Sidewalks"),
        CityDataset("cycleways", "Cycleways", aliases=('carril bici', 'carriles bici', 'pistes cyclables', 'radwege')),
        CityDataset("pedestrian-crossings", "Pedestrian crossings"),
    ),
    "Public transport": (
        CityDataset("transit-stops", "Transit stops",
                    open_output=OpenOutput("OpenStreetMap via Overpass", "osm.transit_stops", "layer")),
        CityDataset("bus-routes", "Bus routes"),
        CityDataset("rail-lines", "Rail lines", feature="railways"),
        CityDataset("tram-lines", "Tram lines"),
        CityDataset("metro-lines", "Metro lines"),
        CityDataset("stations", "Stations"),
        CityDataset("timetables", "Timetables"),
        CityDataset("service-frequency", "Service frequency"),
        CityDataset("ridership", "Ridership"),
        CityDataset("transit-depots", "Transit depots"),
    ),
    "Rivers and coast": (
        CityDataset("river-centerlines", "River centerlines", feature="waterways"),
        CityDataset("canals", "Canals"),
        CityDataset("streams", "Streams"),
        CityDataset("lakes", "Lakes"),
        CityDataset("shoreline", "Shoreline"),
        CityDataset("tidal-extent", "Tidal extent"),
        CityDataset("catchments", "Catchments"),
        CityDataset("wetlands", "Wetlands", aliases=('humedales', 'zones humides')),
        CityDataset("flood-storage", "Flood storage"),
        CityDataset("surface-water-occurrence", "Surface water occurrence", band="water_occurrence"),
    ),
    "Drinking water and drainage": (
        CityDataset("water-mains", "Water mains", aliases=('red de abastecimiento', 'réseau d’eau potable')),
        CityDataset("water-sources", "Water sources"),
        CityDataset("reservoirs", "Reservoirs"),
        CityDataset("pumping-stations", "Pumping stations"),
        CityDataset("treatment-plants", "Treatment plants"),
        CityDataset("sewer-network", "Sewer network", aliases=('red de saneamiento', 'réseau d’assainissement')),
        CityDataset("storm-drains", "Storm drains", aliases=('desagües pluviales', 'eaux pluviales', 'regenwasserkanäle')),
        CityDataset("outfalls", "Outfalls"),
        CityDataset("service-areas", "Service areas"),
        CityDataset("water-quality", "Water quality"),
    ),
    "Electricity and energy": (
        CityDataset("power-lines", "Power lines", feature="power_lines"),
        CityDataset("distribution-lines", "Distribution lines"),
        CityDataset("substations", "Substations", feature="substations"),
        CityDataset("power-plants", "Power plants"),
        CityDataset("line-voltage", "Line voltage"),
        CityDataset("grid-capacity", "Grid capacity"),
        CityDataset("solar-potential", "Solar potential", band="solar_pvout"),
        CityDataset("wind-potential", "Wind potential", band="wind_power_100m"),
        CityDataset("energy-demand", "Energy demand"),
        CityDataset("storage-sites", "Storage sites"),
    ),
    "Population and housing": (
        CityDataset("population", "Population", band="population"),
        CityDataset("housing-footprints", "Housing footprints", feature="buildings"),
        CityDataset("building-heights", "Building heights", band="building_height_100m"),
        CityDataset("building-parts", "Building parts",
                    open_output=OpenOutput("Spanish Cadastre", "catastro.parts", "asset", "ES")),
        CityDataset("households", "Households"),
        CityDataset("residential-density", "Residential density"),
        CityDataset("building-use", "Building use"),
        CityDataset("floor-area", "Floor area"),
        CityDataset("housing-tenure", "Housing tenure"),
        CityDataset("vacancy", "Vacancy"),
        CityDataset("age-distribution", "Age distribution"),
    ),
    "Land use and buildings": (
        CityDataset("land-cover", "Land cover", band="land_cover"),
        CityDataset("land-parcels", "Land parcels", aliases=('parcelas catastrales', 'parcelles cadastrales')),
        CityDataset("cadastral-building-footprints", "Cadastral building footprints",
                    open_output=OpenOutput("Spanish Cadastre", "es.catastro.buildings", "layer", "ES")),
        CityDataset("zoning", "Zoning"),
        CityDataset("building-permits", "Building permits", aliases=('licencias de obra', 'permis de construire')),
        CityDataset("impervious-surface", "Impervious surface"),
        CityDataset("industrial-areas", "Industrial areas"),
        CityDataset("commercial-areas", "Commercial areas"),
        CityDataset("heritage-sites", "Heritage sites"),
        CityDataset("protected-areas", "Protected areas", feature="protected_areas"),
        CityDataset("brownfields", "Brownfields"),
    ),
    "Parks and ecology": (
        CityDataset("park-boundaries", "Park boundaries",
                    open_output=OpenOutput("OpenStreetMap via Overpass", "osm.parks", "layer")),
        CityDataset("street-trees", "Street trees",
                    open_output=OpenOutput("OpenStreetMap via Overpass", "osm.trees", "layer")),
        CityDataset("tree-canopy", "Tree canopy"),
        CityDataset("tree-height", "Tree height", band="tree_height"),
        CityDataset("greenness", "Greenness", band="greenness"),
        CityDataset("biomass", "Biomass", band="biomass"),
        CityDataset("soil-carbon", "Soil carbon"),
        CityDataset("habitat-areas", "Habitat areas"),
        CityDataset("green-corridors", "Green corridors"),
        CityDataset("playgrounds", "Playgrounds"),
        CityDataset("sports-facilities", "Sports facilities"),
    ),
    "Hazards and climate": (
        CityDataset("river-flood-depth", "River flood depth", band="flood_river"),
        CityDataset("coastal-flood-depth", "Coastal flood depth", band="flood_coast"),
        CityDataset("heat-projections", "Heat projections",
                    band="hot_days",
                    extra_storage=(("band", "cooling_degree_days"),)),
        CityDataset("wildfire-zones", "Wildfire zones", band="wildfire"),
        CityDataset("seismic-shaking", "Seismic shaking", band="quake_pga"),
        CityDataset("liquefaction", "Liquefaction", band="liquefaction"),
        CityDataset("landslides", "Landslides", band="landslide"),
        CityDataset("rainfall", "Rainfall"),
        CityDataset("wind-climate", "Wind climate"),
        CityDataset("air-quality", "Air quality", open_output=OpenOutput("Open-Meteo", "air.openmeteo", "asset")),
    ),
    "Public services": (
        CityDataset("hospitals", "Hospitals", aliases=('hospitales', 'hôpitaux', 'krankenhäuser')),
        CityDataset("clinics", "Clinics"),
        CityDataset("schools", "Schools", aliases=('centros educativos', 'écoles', 'schulen')),
        CityDataset("emergency-shelters", "Emergency shelters", extra_storage=(("layer", "osm.shelters"),)),
        CityDataset("fire-stations", "Fire stations"),
        CityDataset("police-stations", "Police stations"),
        CityDataset("cooling-centers", "Cooling centers"),
        CityDataset("libraries", "Libraries"),
        CityDataset("emergency-routes", "Emergency routes"),
        CityDataset("service-catchments", "Service catchments"),
    ),
    "Economy and utilities": (
        CityDataset("employment-centers", "Employment centers"),
        CityDataset("freight-terminals", "Freight terminals"),
        CityDataset("ports", "Ports"),
        CityDataset("airports", "Airports"),
        CityDataset("waste-facilities", "Waste facilities"),
        CityDataset("waste-collection-routes", "Waste collection routes"),
        CityDataset("telecommunications", "Telecommunications"),
        CityDataset("broadband-coverage", "Broadband coverage"),
        CityDataset("district-heating", "District heating"),
        CityDataset("fuel-networks", "Fuel networks"),
    ),
}

OSM_PROVIDER = "OpenStreetMap via Overpass"
# Checklist items without a PangeAI band or feature that OpenStreetMap maps for any city.
# twin_api.opendata.osm_catalog holds one tag rule per id and writes layer osm.<id>.
OSM_DATASETS = frozenset({
    "bridges", "tunnels", "sidewalks", "cycleways", "pedestrian-crossings", "speed-limits", "lanes",
    "bus-routes", "tram-lines", "metro-lines", "stations", "transit-depots",
    "canals", "streams", "lakes", "shoreline", "wetlands", "reservoirs",
    "water-mains", "water-sources", "pumping-stations", "treatment-plants", "sewer-network", "storm-drains",
    "outfalls", "distribution-lines", "power-plants", "storage-sites",
    "industrial-areas", "commercial-areas", "heritage-sites", "brownfields",
    "tree-canopy", "habitat-areas", "playgrounds", "sports-facilities",
    "hospitals", "clinics", "schools", "fire-stations", "police-stations", "libraries", "cooling-centers",
    "freight-terminals", "ports", "airports", "waste-facilities", "telecommunications", "district-heating",
    "fuel-networks",
})


def _with_osm(dataset: CityDataset) -> CityDataset:
    if dataset.id not in OSM_DATASETS or dataset.open_output or dataset.band or dataset.feature:
        return dataset
    return replace(dataset, open_output=OpenOutput(OSM_PROVIDER, f"osm.{dataset.id}", "layer"))


DISCOVERY_CATEGORIES = {category: tuple(_with_osm(d) for d in datasets)
                        for category, datasets in DISCOVERY_CATEGORIES.items()}

# Stored inputs with no standalone item in the import checklist.
STORED_ONLY = (
    CityDataset("built-surface", "Built surface", extra_storage=(("band", "built_surface"),)),
    CityDataset("transit-routes", "Public transport routes", extra_storage=(("layer", "osm.transit_routes"),)),
    CityDataset("service-locations", "Public service locations", extra_storage=(("layer", "osm.amenities"),)),
)

DATASETS = {
    dataset.id: dataset
    for group in (*DISCOVERY_CATEGORIES.values(), STORED_ONLY)
    for dataset in group
}
STORAGE_DATASETS = {
    (kind, key): dataset.id
    for dataset in DATASETS.values()
    for kind in ("band", "layer", "asset", "city")
    for key in dataset.storage_keys(kind)
}


def dataset_id_for_storage(kind: StorageKind, key: str) -> str | None:
    """Resolve a revision layer, asset, city part or base raster band to a dataset."""
    if kind == "layer" and key.startswith("public."):
        dataset_id = key.removeprefix("public.")
        return dataset_id if dataset_id in DATASETS else None
    if kind == "band":
        key = key.split(":", 1)[0]
    return STORAGE_DATASETS.get((kind, key))
