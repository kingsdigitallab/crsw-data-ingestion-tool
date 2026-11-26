"""Where a dataset is, as one box: the bounding box of its spatial files
in latitude and longitude (WGS84), kept beside the index as
`<index_prefix>/extents.jsonl`, one line per dataset.

A derived layer, like the passages: worked out from the files in place,
rebuilt at any time, never part of the dataset record. Off unless
PROMOTER_EXTENTS=1, and then only for the sensitivities on
PROMOTER_EXTENT_SENSITIVITIES, because a tight box around sensitive
sites says where they are.

The reading is GDAL's, through two packages that each carry their own
copy of it: pyogrio for vector files, rasterio for raster files and for
converting any coordinate system to WGS84. They are imported only when
a file is read (`gdal`), so the rest of the promoter never needs them,
and where they are not installed the layer is off, not broken.

What is never done here: guessing. A file that does not say what
coordinate system it is in is skipped with that reason, and so is one
whose box does not land on the Earth. Archives are not opened (r13)."""
import io
import json
import math
import os
import warnings
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from botocore.exceptions import ClientError

from crsw_deposit import filetypes, record

EXTENTS_NAME = "extents.jsonl"
# Raised when the rules below change in a way that makes an old line
# wrong: every file is then read again on the next build.
RULES = 1

VECTOR_TYPES = frozenset(("shp", "gpkg", "geojson", "json", "kml", "gml", "gpx", "fgb"))
RASTER_TYPES = frozenset(("tif", "tiff"))
# A shapefile is several files with one stem; GDAL needs them together.
SHAPEFILE_PARTS = ("shx", "dbf", "prj", "cpg")
# A .json is looked at because GeoJSON is often named so; one that is
# not GeoJSON is not a failure and is not reported as one.
MAYBE_SPATIAL = frozenset(("json",))
# A GeoTIFF says where it is in its opening bytes, so that much is
# fetched first and the whole file only if that was not enough.
RASTER_HEAD_BYTES = 1024 * 1024
DECIMALS = 4                      # about 11 metres
WGS84 = "EPSG:4326"

NO_CRS = "no coordinate system"
NO_FEATURES = "no features"
TOO_LARGE = "too large"
NOT_READABLE = "not readable"
NOT_SPATIAL = "not spatial"
NOT_ON_EARTH = "box is not on the Earth"

Box = List[float]                 # west, south, east, north
Fetch = Callable[..., bytes]      # fetch(member, limit=None)

_gdal = None                      # (pyogrio, rasterio.io.MemoryFile, transform_bounds) or False


def gdal():
    """The GDAL packages, imported on first use; None when they are not
    installed. A PROJ or GDAL data folder named in the environment
    belongs to some other installation (PostGIS sets them on a
    developer's laptop) and makes the bundled copies fail, so those
    variables are dropped from this process first."""
    global _gdal
    if _gdal is None:
        for name in ("PROJ_LIB", "PROJ_DATA", "GDAL_DATA"):
            os.environ.pop(name, None)
        try:
            import pyogrio
            from rasterio.io import MemoryFile
            from rasterio.warp import transform_bounds
            _gdal = (pyogrio, MemoryFile, transform_bounds)
        except ImportError:
            _gdal = False
    return _gdal or None


def available() -> bool:
    return gdal() is not None


def extents_key(prefix: str) -> str:
    return prefix.strip("/") + "/" + EXTENTS_NAME


def kind(member: str) -> Optional[str]:
    """`"vector"` or `"raster"` for a member path this layer reads, None
    for any other."""
    ext = filetypes.extension(member)
    if ext in VECTOR_TYPES:
        return "vector"
    if ext in RASTER_TYPES:
        return "raster"
    return None


def to_wgs84(crs: Optional[str], bounds: Sequence[float]) -> Tuple[Optional[Box], Optional[str]]:
    """A box in `crs` as a WGS84 box rounded to `DECIMALS`, or the reason
    there is none."""
    if not crs:
        return None, NO_CRS
    if len(bounds) != 4 or not all(math.isfinite(v) for v in bounds):
        return None, NO_FEATURES
    try:
        west, south, east, north = gdal()[2](crs, WGS84, *bounds)
    except Exception:
        return None, NOT_READABLE
    box = [round(float(v), DECIMALS) for v in (west, south, east, north)]
    if not (all(math.isfinite(v) for v in box)
            and -180 <= box[0] <= box[2] <= 180 and -90 <= box[1] <= box[3] <= 90):
        return None, NOT_ON_EARTH
    return box, None


def vector_extent(data: bytes) -> Tuple[Optional[Box], Optional[str]]:
    """The box of every layer of a vector file held in memory. A
    shapefile arrives as a zip of its parts (`shapefile_bytes`)."""
    pyogrio = gdal()[0]
    boxes = []
    reason = NO_FEATURES
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            # By position: a file in memory has no lasting layer names.
            for layer in range(len(pyogrio.list_layers(data))):
                info = pyogrio.read_info(data, layer=layer, force_total_bounds=True)
                if info.get("total_bounds") is None:
                    continue
                box, why = to_wgs84(info.get("crs"), info["total_bounds"])
                if box:
                    boxes.append(box)
                else:
                    reason = why
        except Exception:
            return None, NOT_READABLE
    if not boxes:
        return None, reason
    return union(boxes), None


def raster_extent(data: bytes) -> Tuple[Optional[Box], Optional[str]]:
    """The box of a raster file, or of the opening bytes of one."""
    memory_file = gdal()[1]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            with memory_file(data) as mem, mem.open() as src:
                crs = src.crs.to_wkt() if src.crs else None
                bounds = tuple(src.bounds)
        except Exception:
            return None, NOT_READABLE
    return to_wgs84(crs, bounds)


def union(boxes: Sequence[Box]) -> Box:
    """The smallest box holding them all. A dataset that straddles the
    180th meridian comes out as a box round the whole globe; that is
    accepted as a rarity."""
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def shapefile_parts(member: str, sizes: Dict[str, int]) -> List[str]:
    """The manifest's other members that belong to the shapefile
    `member`: the same folder and stem, whatever the case."""
    stem = member[:-len("shp")].lower()
    return sorted(m for m in sizes
                  if m.lower().startswith(stem) and m != member
                  and m.lower()[len(stem):] in SHAPEFILE_PARTS)


def shapefile_bytes(parts: Dict[str, bytes]) -> bytes:
    """A shapefile's parts as one zip in memory, named alike, which is
    how GDAL takes them without a disk."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for member, data in parts.items():
            z.writestr("s." + filetypes.extension(member), data)
    return buf.getvalue()


@dataclass
class Summary:
    identifier: str
    files: int = 0                   # members in the record
    spatial: int = 0                 # of a type this layer reads
    read: int = 0                    # fetched and looked at this time
    kept: int = 0                    # unchanged since last time, not fetched
    located: int = 0                 # gave a box
    skipped: Dict[str, int] = field(default_factory=dict)   # reason -> files
    bbox: Optional[Box] = None

    def as_dict(self) -> Dict:
        return dict(self.__dict__)


def build(identifier: str, rec: Dict, fetch: Fetch, previous: Optional[Dict],
          max_file_bytes: int, now: Optional[str] = None) -> Tuple[Optional[Dict], Summary]:
    """The dataset's line for the extents file, or None when it holds no
    spatial file, and a summary. `fetch(member, limit)` returns a
    member's bytes, the first `limit` when given; it is called only for
    files whose checksum is not the one `previous` (the dataset's line
    from last time) was made from."""
    s = Summary(identifier=identifier)
    members = [f for f in rec.get("files") or [] if isinstance(f.get("path"), str)]
    s.files = len(members)
    sizes = {f["path"]: int(f.get("bytes") or 0) for f in members}
    sums = {f["path"]: f.get("checksum_sha256") or "" for f in members}
    before = {}
    if previous and previous.get("rules") == RULES:
        before = {f.get("member"): f for f in previous.get("files") or []}
    lines = []
    for member in sorted(sizes):
        what = kind(member)
        if what is None:
            continue
        s.spatial += 1
        parts = [member]
        if filetypes.extension(member) == "shp":
            parts += shapefile_parts(member, sizes)
        mark = "|".join(sums[p] for p in parts)
        old = before.get(member)
        if old and old.get("checksum") == mark:
            line = old
            s.kept += 1
        else:
            box, why = _read(what, parts, sizes, fetch, max_file_bytes)
            line = {"member": member, "checksum": mark}
            line.update({"bbox": box} if box else {"skipped": why})
            s.read += 1
        if line.get("bbox"):
            s.located += 1
        else:
            why = line.get("skipped") or NOT_READABLE
            s.skipped[why] = s.skipped.get(why, 0) + 1
        lines.append(line)
    if not lines:
        return None, s
    boxes = [f["bbox"] for f in lines if f.get("bbox")]
    s.bbox = union(boxes) if boxes else None
    if not s.read and len(lines) == len(before):
        # Nothing was fetched and nothing is new: the line is as it was,
        # date and all, so the caller can tell there is nothing to write.
        return previous, s
    return {"identifier": identifier, "dataset_uuid": rec.get("dataset_uuid"),
            "sensitivity": rec.get("sensitivity"), "bbox": s.bbox, "files": lines,
            "rules": RULES, "built": now or record.utc_now_iso()}, s


def _read(what: str, parts: List[str], sizes: Dict[str, int], fetch: Fetch,
          max_file_bytes: int) -> Tuple[Optional[Box], Optional[str]]:
    """Fetch one spatial file (a shapefile with its parts) and read its
    box. Nothing over the size cap is fetched whole."""
    member = parts[0]
    size = sum(sizes[p] for p in parts)
    if what == "raster":
        if sizes[member] > RASTER_HEAD_BYTES:
            box, why = raster_extent(fetch(member, RASTER_HEAD_BYTES))
            if box or why != NOT_READABLE:
                return box, why
        if size > max_file_bytes:
            return None, TOO_LARGE
        return raster_extent(fetch(member))
    if size > max_file_bytes:
        return None, TOO_LARGE
    if len(parts) > 1 or filetypes.extension(member) == "shp":
        data = shapefile_bytes({p: fetch(p) for p in parts})
    else:
        data = fetch(member)
    box, why = vector_extent(data)
    if why == NOT_READABLE and filetypes.extension(member) in MAYBE_SPATIAL:
        why = NOT_SPATIAL
    return box, why


def fetcher(client, bucket: str, identifier: str) -> Fetch:
    """`fetch` for `build`, over the promoter's own client."""
    def fetch(member: str, limit: Optional[int] = None) -> bytes:
        args = {"Bucket": bucket, "Key": identifier + "/" + member}
        if limit:
            args["Range"] = "bytes=0-%d" % (limit - 1)
        return client.get_object(**args)["Body"].read()
    return fetch


def read(client, bucket: str, prefix: str) -> Dict[str, Dict]:
    """identifier -> line, of the extents file in place; {} when there
    is none yet."""
    try:
        body = client.get_object(Bucket=bucket, Key=extents_key(prefix))["Body"].read()
    except ClientError as e:
        if e.response.get("Error", {}).get("Code", "") in ("NoSuchKey", "404", "NotFound"):
            return {}
        raise
    lines = [json.loads(x) for x in body.decode("utf-8").splitlines() if x.strip()]
    return {x["identifier"]: x for x in lines if x.get("identifier")}


def write(client, bucket: str, prefix: str, lines: Dict[str, Dict]) -> str:
    """Put the extents file, datasets in order. Returns its key."""
    key = extents_key(prefix)
    body = "".join(json.dumps(lines[i], ensure_ascii=False) + "\n" for i in sorted(lines))
    client.put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"),
                      ContentType="application/x-ndjson")
    return key


def refresh(client, bucket: str, lines: Dict[str, Dict], identifier: str, rec: Dict,
            max_file_bytes: int) -> Summary:
    """Rebuild one dataset's line in `lines` (as `read` gave them) from
    the files in place. The caller writes `lines` back once it has done
    every dataset it means to."""
    line, s = build(identifier, rec, fetcher(client, bucket, identifier),
                    lines.get(identifier), max_file_bytes)
    if line is None:
        lines.pop(identifier, None)
    else:
        lines[identifier] = line
    return s


def attach(rows: Sequence[Dict], lines: Dict[str, Dict], sensitivities: Sequence[str]) -> int:
    """Set `bbox` on the index rows whose dataset has a box, checking the
    row's own sensitivity against the list, so a dataset that has turned
    amber since its line was built shows nothing. Returns how many."""
    n = 0
    for row in rows:
        line = lines.get(row.get("identifier")) or {}
        if line.get("bbox") and row.get("sensitivity") in sensitivities:
            row["bbox"] = line["bbox"]
            n += 1
    return n
