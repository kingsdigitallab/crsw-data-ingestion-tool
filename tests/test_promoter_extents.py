"""The bounding box of a dataset's spatial files (promoter/extents.py):
read with GDAL from bytes in memory, always WGS84, never guessed."""
import io
import json
import os
import struct
import tempfile
import unittest
from unittest import mock

from tests.test_promoter import HAVE_WEB, PromoterBase, DEST, VOCAB

try:
    from promoter import extents
    HAVE_PROMOTER = True
    HAVE_GDAL = extents.available()
except ImportError:
    HAVE_PROMOTER = HAVE_GDAL = False

from crsw_deposit import record

KINGSTON = [(-76.80, 17.97), (-76.75, 18.02)]
# A kilometre square by the Thames, in British National Grid (EPSG:27700).
LONDON = [(530000, 180000), (531000, 181000)]
LONDON_BOX = [-0.1284, 51.5038, -0.1136, 51.513]
KINGSTON_BOX = [-76.8, 17.97, -76.75, 18.02]


def geojson(points):
    feats = ",".join('{"type":"Feature","properties":{},"geometry":{"type":"Point",'
                     '"coordinates":[%f,%f]}}' % p for p in points)
    return ('{"type":"FeatureCollection","features":[%s]}' % feats).encode()


def kml(points):
    marks = "".join("<Placemark><Point><coordinates>%f,%f</coordinates></Point></Placemark>" % p
                    for p in points)
    return ('<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2">'
            "<Document>%s</Document></kml>" % marks).encode()


def written(name, driver, crs, points):
    """A vector file of points made by GDAL itself: {extension: bytes}
    of everything it wrote (a shapefile is several files)."""
    import numpy as np
    pyogrio = extents.gdal()[0]
    with tempfile.TemporaryDirectory() as tmp:
        wkb = np.array([struct.pack("<BIdd", 1, 1, x, y) for x, y in points], dtype=object)
        pyogrio.raw.write(os.path.join(tmp, name), wkb, [], [], driver=driver,
                          geometry_type="Point", crs=crs)
        return {n.rsplit(".", 1)[1]: open(os.path.join(tmp, n), "rb").read()
                for n in os.listdir(tmp)}


def geotiff(crs, pixels=20):
    import numpy as np
    from rasterio.transform import from_origin
    with extents.gdal()[1]() as mem:
        with mem.open(driver="GTiff", height=pixels, width=pixels, count=1, dtype="uint8",
                      crs=crs, transform=from_origin(530000, 181000, 1000 / pixels,
                                                     1000 / pixels)) as dst:
            dst.write(np.zeros((1, pixels, pixels), dtype="uint8"))
        return mem.read()


class Store:
    """Files by member path, a record over them, and a `fetch` that
    remembers what was asked for."""
    def __init__(self, files):
        self.files = dict(files)
        self.asked = []

    def rec(self, **extra):
        return dict({"dataset_uuid": "u", "sensitivity": "green",
                     "files": [record.manifest_entry(p, "%064x" % (hash(b) & (2 ** 64 - 1)),
                                                     len(b))
                               for p, b in self.files.items()]}, **extra)

    def fetch(self, member, limit=None):
        self.asked.append((member, limit))
        return self.files[member][:limit] if limit else self.files[member]

    def build(self, previous=None, cap=10 ** 7):
        return extents.build("rs2/p/green/0_raw/d", self.rec(), self.fetch, previous, cap,
                             now="2026-11-26T00:00:00Z")


@unittest.skipUnless(HAVE_PROMOTER, "web extras not installed")
class TestKind(unittest.TestCase):
    def test_by_extension(self):
        ex = extents
        self.assertEqual(ex.kind("maps/Roads.SHP"), "vector")
        self.assertEqual(ex.kind("a.gpkg"), "vector")
        self.assertEqual(ex.kind("a.geojson"), "vector")
        self.assertEqual(ex.kind("scan.TIF"), "raster")
        for member in ("a.csv", "roads.dbf", "roads.prj", "all.zip", "a.kmz", "README"):
            self.assertIsNone(ex.kind(member), member)

    def test_the_parts_of_a_shapefile(self):
        ex = extents
        sizes = dict.fromkeys(["m/roads.shp", "m/roads.SHX", "m/roads.dbf", "m/roads.prj",
                               "m/roads.shp.xml", "m/roads2.dbf", "roads.dbf", "m/roads.csv"], 1)
        self.assertEqual(ex.shapefile_parts("m/roads.shp", sizes),
                         ["m/roads.SHX", "m/roads.dbf", "m/roads.prj"])


@unittest.skipUnless(HAVE_GDAL, "GDAL packages not installed")
class TestExtentOfAFile(unittest.TestCase):
    def test_geojson_and_kml_are_already_wgs84(self):
        self.assertEqual(extents.vector_extent(geojson(KINGSTON)), (KINGSTON_BOX, None))
        self.assertEqual(extents.vector_extent(kml(KINGSTON)), (KINGSTON_BOX, None))

    def test_another_coordinate_system_is_converted(self):
        gpkg = written("a.gpkg", "GPKG", "EPSG:27700", LONDON)["gpkg"]
        self.assertEqual(extents.vector_extent(gpkg), (LONDON_BOX, None))
        self.assertEqual(extents.raster_extent(geotiff("EPSG:27700")), (LONDON_BOX, None))

    def test_a_shapefile_is_read_from_its_header_and_its_prj(self):
        parts = written("s.shp", "ESRI Shapefile", "EPSG:27700", LONDON)
        head = parts["shp"][:extents.SHP_HEAD_BYTES]
        self.assertEqual(extents.shapefile_extent(head, parts["prj"]), (LONDON_BOX, None))
        # The header's box is the one GDAL reports from the whole file.
        with tempfile.TemporaryDirectory() as tmp:
            for e, b in parts.items():
                with open(os.path.join(tmp, "s." + e), "wb") as f:
                    f.write(b)
            info = extents.gdal()[0].read_info(os.path.join(tmp, "s.shp"),
                                               force_total_bounds=True)
        self.assertEqual(extents.to_wgs84(info["crs"], info["total_bounds"]), (LONDON_BOX, None))
        # Not a shapefile, cut short, or with nothing in it.
        self.assertEqual(extents.shapefile_extent(b"x" * 100, parts["prj"]),
                         (None, extents.NOT_READABLE))
        self.assertEqual(extents.shapefile_extent(head[:60], parts["prj"]),
                         (None, extents.NOT_READABLE))
        empty = written("s.shp", "ESRI Shapefile", "EPSG:27700", [])
        self.assertEqual(extents.shapefile_extent(empty["shp"][:100], empty["prj"]),
                         (None, extents.NO_FEATURES))

    def test_no_coordinate_system_is_never_guessed(self):
        parts = written("s.shp", "ESRI Shapefile", None, LONDON)
        self.assertNotIn("prj", parts)
        head = parts["shp"][:extents.SHP_HEAD_BYTES]
        self.assertEqual(extents.shapefile_extent(head, None), (None, extents.NO_CRS))
        self.assertEqual(extents.shapefile_extent(head, b"  \n"), (None, extents.NO_CRS))
        self.assertEqual(extents.shapefile_extent(head, b"not a coordinate system"),
                         (None, extents.NOT_READABLE))
        self.assertEqual(extents.raster_extent(geotiff(None)), (None, extents.NO_CRS))

    def test_nothing_in_it_and_not_spatial_at_all(self):
        self.assertEqual(extents.vector_extent(geojson([])), (None, extents.NO_FEATURES))
        self.assertEqual(extents.vector_extent(b'{"hello": [1, 2]}'),
                         (None, extents.NOT_READABLE))
        self.assertEqual(extents.raster_extent(b"II*\x00 not a tiff"),
                         (None, extents.NOT_READABLE))

    def test_a_box_that_is_not_on_the_earth(self):
        # Metres declared as degrees: a wrong label, not a place.
        self.assertEqual(extents.vector_extent(geojson(LONDON)), (None, extents.NOT_ON_EARTH))

    def test_union(self):
        self.assertEqual(extents.union([KINGSTON_BOX, LONDON_BOX]),
                         [-76.8, 17.97, -0.1136, 51.513])


@unittest.skipUnless(HAVE_GDAL, "GDAL packages not installed")
class TestBuild(unittest.TestCase):
    def test_the_dataset_box_is_the_union_of_its_files(self):
        shp = written("s.shp", "ESRI Shapefile", "EPSG:27700", LONDON)
        files = {"maps/roads." + e: b for e, b in shp.items()}
        files.update({"points.geojson": geojson(KINGSTON), "readme.txt": b"hello",
                      "config.json": b'{"a": 1}'})
        store = Store(files)
        line, s = store.build()
        self.assertEqual(line["bbox"], [-76.8, 17.97, -0.1136, 51.513])
        self.assertEqual((line["identifier"], line["sensitivity"], line["rules"]),
                         ("rs2/p/green/0_raw/d", "green", extents.RULES))
        got = {f["member"]: f.get("bbox") or f.get("skipped") for f in line["files"]}
        self.assertEqual(got, {"maps/roads.shp": LONDON_BOX, "points.geojson": KINGSTON_BOX,
                               "config.json": extents.NOT_SPATIAL})
        self.assertEqual((s.files, s.spatial, s.read, s.kept, s.located),
                         (len(files), 3, 3, 0, 2))
        self.assertEqual(s.skipped, {extents.NOT_SPATIAL: 1})
        # The text file was never fetched. Of the shapefile, only the
        # opening bytes of the .shp and the .prj were.
        asked = {m for m, _ in store.asked}
        self.assertNotIn("readme.txt", asked)
        self.assertIn(("maps/roads.shp", extents.SHP_HEAD_BYTES), store.asked)
        self.assertIn(("maps/roads.prj", None), store.asked)
        self.assertEqual({m for m in asked if m.startswith("maps/")},
                         {"maps/roads.shp", "maps/roads.prj"})

    def test_no_spatial_file_no_line(self):
        line, s = Store({"a.csv": b"a,b\n"}).build()
        self.assertIsNone(line)
        self.assertEqual((s.spatial, s.bbox), (0, None))

    def test_spatial_files_with_no_box_keep_a_line_saying_why(self):
        line, s = Store({"empty.geojson": geojson([])}).build()
        self.assertIsNone(line["bbox"])
        self.assertEqual(line["files"][0]["skipped"], extents.NO_FEATURES)

    def test_an_unchanged_file_is_not_fetched_again(self):
        store = Store({"a.geojson": geojson(KINGSTON), "b.geojson": geojson(KINGSTON)})
        first, _ = store.build()
        store.asked = []
        store.files["b.geojson"] = geojson([(-77.0, 18.0)])
        second, s = store.build(previous=first)
        self.assertEqual(store.asked, [("b.geojson", None)])
        self.assertEqual((s.read, s.kept), (1, 1))
        self.assertEqual(second["bbox"], [-77.0, 17.97, -76.75, 18.02])
        # A line made under other rules is not trusted.
        store.asked = []
        store.build(previous=dict(second, rules=extents.RULES - 1))
        self.assertEqual(len(store.asked), 2)

    def test_a_changed_part_of_a_shapefile_is_a_change(self):
        shp = written("s.shp", "ESRI Shapefile", "EPSG:27700", LONDON)
        store = Store({"s." + e: b for e, b in shp.items()})
        first, _ = store.build()
        store.asked = []
        del store.files["s.prj"]
        second, _ = store.build(previous=first)
        self.assertTrue(store.asked)
        self.assertEqual(second["files"][0]["skipped"], extents.NO_CRS)

    def test_the_size_cap(self):
        store = Store({"a.geojson": geojson(KINGSTON)})
        line, s = store.build(cap=10)
        self.assertEqual(line["files"][0]["skipped"], extents.TOO_LARGE)
        self.assertEqual(store.asked, [])

    def test_a_shapefile_of_any_size_is_read_from_its_opening_bytes(self):
        shp = written("s.shp", "ESRI Shapefile", "EPSG:27700", LONDON)
        store = Store({"maps/Big." + e: b for e, b in shp.items()})
        store.files["maps/Big.shp"] += b"\0" * 50000      # shapes that are never fetched
        line, s = store.build(cap=10)             # far over the cap, and it does not matter
        self.assertEqual(line["bbox"], LONDON_BOX)
        self.assertEqual(sorted(store.asked), [("maps/Big.prj", None),
                                               ("maps/Big.shp", extents.SHP_HEAD_BYTES)])
        # A .shp with no .prj beside it is still not guessed.
        del store.files["maps/Big.prj"]
        line, _ = store.build()
        self.assertEqual(line["files"][0]["skipped"], extents.NO_CRS)

    def test_a_large_raster_is_read_from_its_opening_bytes(self):
        tif = geotiff("EPSG:27700", pixels=1500)
        self.assertGreater(len(tif), extents.RASTER_HEAD_BYTES)
        store = Store({"scan.tif": tif})
        line, _ = store.build(cap=10)             # far over the cap, and it does not matter
        self.assertEqual(line["bbox"], LONDON_BOX)
        self.assertEqual(store.asked, [("scan.tif", extents.RASTER_HEAD_BYTES)])


@unittest.skipUnless(HAVE_WEB and HAVE_GDAL, "web extras or GDAL packages not installed")
class TestPromoterExtents(PromoterBase):
    """The layer through the promoter's commands, over moto: written
    after a promotion and by `extents`, carried into the index, behind
    its switch and its sensitivity list, gone with its dataset."""
    ENV = {"PROMOTER_S3_ENDPOINT": "https://rgw.example", "PROMOTER_S3_ACCESS_KEY": "t",
           "PROMOTER_S3_SECRET_KEY": "t", "PROMOTER_S3_BUCKET": "crsw",
           "PROMOTER_STAGING_PREFIX": "staging/_test", "PROMOTER_LOG_PATH": "",
           "PROMOTER_AUDIT_PREFIX": ""}
    ON = {"PROMOTER_EXTENTS": "1"}
    AMBER = "rs2/csac/amber/0_raw/promo"
    KEY = "index/extents.jsonl"

    def cli(self, argv, env=None):
        from promoter import __main__ as cli
        with mock.patch.dict(os.environ, dict(self.ENV, **(env or {}))), \
             mock.patch("promoter.__main__.s3mod.make_client", return_value=self.s3), \
             mock.patch("promoter.__main__.vocab.load_vocabulary",
                        return_value=(VOCAB, "bundled")), \
             mock.patch("builtins.print") as printed:
            code = cli.main(argv + ["--env-file", os.devnull])
        lines = []
        for c in printed.call_args_list:
            try:
                lines.append(json.loads(c.args[0]))
            except (ValueError, IndexError, TypeError):
                pass
        return code, lines

    def spatial(self, **overrides):
        return self.stage(files=(("points.geojson", geojson(KINGSTON)),
                                 ("notes.txt", b"hello\n")), **overrides)

    def lines(self):
        body = self.s3.get_object(Bucket="crsw", Key=self.KEY)["Body"].read().decode()
        return {x["identifier"]: x for x in map(json.loads, body.splitlines())}

    def index(self):
        body = self.s3.get_object(Bucket="crsw", Key="index/datasets.jsonl")["Body"].read()
        return {x["identifier"]: x for x in map(json.loads, body.decode().splitlines())}

    def actions(self, lines):
        return [x.get("action") for x in lines]

    def test_off_by_default(self):
        self.spatial()
        code, out = self.cli(["run"])
        self.assertEqual(code, 0)
        self.assertEqual(self.keys_under("index/extents"), [])
        self.assertIsNone(self.index()[DEST]["bbox"])
        self.assertFalse([a for a in self.actions(out) if a.startswith("extents")])
        self.assertEqual(self.cli(["extents"])[0], 2)

    def test_a_promotion_writes_the_box_and_the_index_carries_it(self):
        self.spatial()
        code, out = self.cli(["run"], env=self.ON)
        self.assertEqual(code, 0)
        line = self.lines()[DEST]
        self.assertEqual(line["bbox"], KINGSTON_BOX)
        self.assertEqual([f["member"] for f in line["files"]], ["points.geojson"])
        written = [x for x in out if x.get("action") == "extents_read"]
        self.assertEqual((written[0]["identifier"], written[0]["located"]), (DEST, 1))
        self.assertEqual(self.index()[DEST]["bbox"], KINGSTON_BOX)
        import pyarrow.parquet as pq
        body = self.s3.get_object(Bucket="crsw", Key="index/datasets.parquet")["Body"].read()
        table = pq.read_table(io.BytesIO(body))
        kind = str(table.schema.field("bbox").type)
        self.assertTrue(kind.startswith("list<") and kind.endswith("double>"), kind)
        self.assertEqual(table.to_pylist()[0]["bbox"], KINGSTON_BOX)

    def test_a_dry_run_writes_nothing(self):
        self.spatial()
        self.cli(["run", "--dry-run"], env=self.ON)
        self.assertEqual(self.keys_under("index/extents"), [])

    def test_a_dataset_with_no_spatial_file_is_passed_over_quietly(self):
        self.stage()
        code, out = self.cli(["run"], env=self.ON)
        self.assertEqual(code, 0)
        self.assertEqual(self.keys_under("index/extents"), [])
        self.assertFalse([a for a in self.actions(out) if a.startswith("extents")])

    def test_amber_only_when_the_list_says_so(self):
        self.spatial(sensitivity="amber")
        code, out = self.cli(["run"], env=self.ON)
        self.assertEqual(code, 0)
        self.assertEqual(self.keys_under("index/extents"), [])
        self.assertIsNone(self.index()[self.AMBER]["bbox"])
        both = dict(self.ON, PROMOTER_EXTENT_SENSITIVITIES="green, amber")
        code, out = self.cli(["extents"], env=both)
        self.assertEqual(code, 0)
        self.assertEqual(self.lines()[self.AMBER]["bbox"], KINGSTON_BOX)
        self.assertEqual(self.index()[self.AMBER]["bbox"], KINGSTON_BOX)
        # Taken off the list again: the line and the index's box both go.
        code, out = self.cli(["extents"], env=self.ON)
        removed = [x for x in out if x.get("action") == "extents_removed"]
        self.assertEqual([x["prefix"] for x in removed], [self.AMBER])
        self.assertEqual(self.lines(), {})
        self.assertIsNone(self.index()[self.AMBER]["bbox"])

    def test_extents_covers_what_was_there_before_and_then_rests(self):
        self.spatial()
        self.cli(["run"])                                    # promoted with the layer off
        code, out = self.cli(["extents", "--dry-run"], env=self.ON)
        self.assertEqual(code, 0)
        self.assertEqual(self.keys_under("index/extents"), [])
        self.assertIn("extents_read", self.actions(out))
        code, out = self.cli(["extents"], env=self.ON)
        self.assertEqual(self.index()[DEST]["bbox"], KINGSTON_BOX)
        done = out[-1]
        self.assertEqual((done["action"], done["failed"], done["changed"], done["located"],
                          done["files_read"]),
                         ("extents_finished", 0, True, 1, 1))
        # Again: nothing is fetched, nothing is written.
        with mock.patch.object(self.s3, "put_object", wraps=self.s3.put_object) as put:
            code, out = self.cli(["extents"], env=self.ON)
        self.assertEqual(put.call_count, 0)
        self.assertEqual((out[-1]["changed"], out[-1]["files_read"], out[-1]["files_kept"]),
                         (False, 0, 1))
        self.assertEqual(self.cli(["extents", "--dataset", DEST], env=self.ON)[0], 0)
        self.assertEqual(self.cli(["extents", "--strand", "nope"], env=self.ON)[0], 2)

    def test_the_line_goes_with_its_dataset(self):
        self.spatial()
        self.cli(["run"], env=self.ON)
        self.s3.put_bucket_versioning(Bucket="crsw",
                                      VersioningConfiguration={"Status": "Enabled"})
        code, out = self.cli(["remove", "--dataset", DEST, "--confirm", DEST], env=self.ON)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.lines(), {})
        self.assertIn("extents_removed", self.actions(out))

    def test_a_dataset_that_cannot_be_read_keeps_its_old_line(self):
        self.spatial()
        self.cli(["run"], env=self.ON)
        self.s3.put_object(Bucket="crsw", Key=DEST + "/points.geojson", Body=b"changed")
        rec_key = DEST + "/dataset.promo.json"
        rec = json.loads(self.s3.get_object(Bucket="crsw", Key=rec_key)["Body"].read())
        rec["files"][0 if rec["files"][0]["path"] == "points.geojson" else 1][
            "checksum_sha256"] = "f" * 64
        self.s3.put_object(Bucket="crsw", Key=rec_key, Body=json.dumps(rec).encode())
        with mock.patch("promoter.extents.fetcher", side_effect=RuntimeError("store down")):
            code, out = self.cli(["extents"], env=self.ON)
        self.assertEqual(code, 1)
        self.assertIn("extents_failed", self.actions(out))
        self.assertEqual(self.lines()[DEST]["bbox"], KINGSTON_BOX)

    def test_settings(self):
        from promoter.config import ConfigError, PromoterConfig
        env = dict(self.ENV, PROMOTER_EXTENTS="1", PROMOTER_EXTENT_SENSITIVITIES="green,amber",
                   PROMOTER_EXTENTS_MAX_FILE_BYTES="10")
        cfg = PromoterConfig.from_env(env)
        self.assertEqual((cfg.extents_enabled, cfg.extent_sensitivities,
                          cfg.extents_max_file_bytes), (True, ("green", "amber"), 10))
        self.assertFalse(PromoterConfig.from_env(dict(env, PROMOTER_INDEX_PREFIX="")).extents_enabled)
        self.assertEqual(PromoterConfig.from_env(self.ENV).extent_sensitivities, ("green",))
        with self.assertRaises(ConfigError):
            PromoterConfig.from_env(dict(env, PROMOTER_EXTENT_SENSITIVITIES="green,red-ish"))


@unittest.skipUnless(HAVE_PROMOTER, "web extras not installed")
class TestAttach(unittest.TestCase):
    def test_only_rows_with_a_box_and_an_allowed_sensitivity(self):
        ex = extents
        rows = [{"identifier": "a", "sensitivity": "green"},
                {"identifier": "b", "sensitivity": "amber"},
                {"identifier": "c", "sensitivity": "green"},
                {"identifier": "d", "sensitivity": "green"}]
        lines = {"a": {"bbox": [1, 2, 3, 4]}, "b": {"bbox": [5, 6, 7, 8]}, "c": {"bbox": None}}
        self.assertEqual(ex.attach(rows, lines, ("green",)), 1)
        self.assertEqual(rows[0]["bbox"], [1, 2, 3, 4])
        self.assertFalse(any("bbox" in r for r in rows[1:]))
        self.assertEqual(ex.attach(rows, lines, ("green", "amber")), 2)


if __name__ == "__main__":
    unittest.main()
