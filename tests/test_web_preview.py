"""The top of a file as text or as a table (crsw_web/preview.py): pure
functions over the first bytes, no store and no browser."""
import unittest
from unittest import mock

from crsw_deposit import record
from crsw_web import preview
from tests.test_web_catalogue import HAVE_WEB, CatalogueBase, META, AMBER


class TestKind(unittest.TestCase):
    def test_by_extension_whatever_the_case_or_folder(self):
        self.assertEqual(preview.kind("a/b/Events.CSV"), "table")
        self.assertEqual(preview.kind("x.tsv"), "table")
        self.assertEqual(preview.kind("notes/readme.md"), "text")
        self.assertEqual(preview.kind("area.geojson"), "text")
        self.assertEqual(preview.kind("clean.R"), "text")

    def test_everything_else_has_no_preview(self):
        for member in ("p.png", "paper.pdf", "book.xlsx", "all.zip", "README", "run.sh",
                       "data.parquet", ".csv"):
            self.assertIsNone(preview.kind(member), member)


class TestDecode(unittest.TestCase):
    def test_utf8_with_or_without_its_mark(self):
        self.assertEqual(preview.decode("café\n".encode("utf-8"), False), "café\n")
        self.assertEqual(preview.decode(b"\xef\xbb\xbfa,b\n", False), "a,b\n")

    def test_windows_1252_when_it_is_not_utf8(self):
        self.assertEqual(preview.decode("café £5\n".encode("cp1252"), False), "café £5\n")

    def test_utf16_by_its_mark(self):
        self.assertEqual(preview.decode("a\tb\n".encode("utf-16"), False), "a\tb\n")

    def test_a_nul_byte_is_not_text(self):
        self.assertIsNone(preview.decode(b"PK\x03\x04\x00\x00", False))

    def test_a_cut_sample_loses_its_last_line(self):
        cut = "one\ntwo\ncaf".encode("utf-8") + b"\xc3"     # cut inside a character
        self.assertEqual(preview.decode(cut, True), "one\ntwo\n")
        # The whole file keeps its last line, newline or not.
        self.assertEqual(preview.decode(b"one\ntwo", False), "one\ntwo")
        # One long line with no break at all is kept as it is.
        self.assertEqual(preview.decode(b"abc", True), "abc")


class TestText(unittest.TestCase):
    def test_a_short_file_is_shown_whole(self):
        got = preview.sample("readme.txt", b"one\r\ntwo\r\n", False)
        self.assertEqual(got, {"kind": "text", "text": "one\ntwo", "lines": 2, "more": False})

    def test_a_long_file_stops_at_the_cap(self):
        data = "".join("line %d\n" % i for i in range(500)).encode()
        got = preview.sample("run.log", data, False)
        self.assertEqual(got["lines"], preview.PREVIEW_LINES)
        self.assertTrue(got["text"].endswith("line 199"))
        self.assertTrue(got["more"])

    def test_a_cut_sample_says_there_is_more(self):
        self.assertTrue(preview.sample("a.txt", b"one\ntw", True)["more"])

    def test_binary_and_empty_files_have_no_preview(self):
        self.assertEqual(preview.sample("a.txt", b"\x00\x01", False),
                         {"kind": "none", "why": preview.NOT_TEXT})
        self.assertEqual(preview.sample("a.csv", b"", False)["kind"], "none")
        self.assertEqual(preview.sample("a.csv", b" \n\n", False)["why"], "This file is empty.")


class TestTable(unittest.TestCase):
    def test_header_and_rows(self):
        got = preview.sample("events.csv", b"id,place\n1,\"Lagos, NG\"\n2,Accra\n", False)
        self.assertEqual(got["kind"], "table")
        self.assertEqual(got["header"], ["id", "place"])
        self.assertEqual(got["rows"], [["1", "Lagos, NG"], ["2", "Accra"]])
        self.assertFalse(got["more"])

    def test_semicolons_and_tabs(self):
        self.assertEqual(preview.sample("a.csv", b"a;b;c\n1,5;2;3\n", False)["rows"],
                         [["1,5", "2", "3"]])
        self.assertEqual(preview.sample("a.csv", b"a\tb\n1\t2\n", False)["rows"], [["1", "2"]])
        # A .tsv is tabs whatever else its first line holds.
        self.assertEqual(preview.sample("a.tsv", b"a,x\tb\n1\t2\n", False)["header"],
                         ["a,x", "b"])

    def test_ragged_rows_are_padded_and_blank_lines_dropped(self):
        got = preview.sample("a.csv", b"a,b,c\n1\n\n1,2,3\n", False)
        self.assertEqual(got["rows"], [["1", "", ""], ["1", "2", "3"]])

    def test_a_quoted_field_may_hold_a_line_break(self):
        got = preview.sample("a.csv", b'a,b\r\n"one\r\ntwo",2\r\n', False)
        self.assertEqual(got["rows"], [["one\r\ntwo", "2"]])

    def test_the_row_cap(self):
        data = b"n\n" + b"".join(b"%d\n" % i for i in range(200))
        got = preview.sample("a.csv", data, False)
        self.assertEqual(len(got["rows"]), preview.PREVIEW_ROWS)
        self.assertEqual(got["rows"][-1], ["49"])
        self.assertTrue(got["more"])
        # Exactly the cap is the whole file.
        data = b"n\n" + b"".join(b"%d\n" % i for i in range(preview.PREVIEW_ROWS))
        self.assertFalse(preview.sample("a.csv", data, False)["more"])

    def test_the_column_cap(self):
        data = (",".join("c%d" % i for i in range(80)) + "\n").encode()
        got = preview.sample("a.csv", data, False)
        self.assertEqual((got["columns"], got["columns_shown"]), (80, preview.PREVIEW_COLUMNS))
        self.assertEqual(len(got["header"]), preview.PREVIEW_COLUMNS)

    def test_a_cut_sample_drops_the_half_row(self):
        got = preview.sample("a.csv", b"a,b\n1,2\n3,", True)
        self.assertEqual(got["rows"], [["1", "2"]])
        self.assertTrue(got["more"])


@unittest.skipUnless(HAVE_WEB, "web extras not installed")
class TestPreviewRoute(CatalogueBase):
    """The top of a file through the service: the download's own checks,
    64 KB asked of the store at most, and everything escaped."""
    DOCS = "rs2/csac/green/0_raw/papers"
    FILES = {
        "events.csv": b"id,place\n1,Lagos\n2,<b>Accra</b>\n",
        "notes/read me.md": b"# Notes\n<script>alert(1)</script>\n",
        "big.csv": b"n,v\n" + b"".join(b"%d,x\n" % i for i in range(40000)),
        "empty.txt": b"",
        "scan.png": b"\x89PNG\r\n",
        "wrong.txt": b"\x00\x01\x02",
    }

    def seed(self):
        self.put_record(self.DOCS, dict(META, dataset="papers"),
                        [record.manifest_entry(p, "a" * 64, len(b))
                         for p, b in self.FILES.items()],
                        "k1234567", "77777777-7777-4777-8777-777777777777")
        for path, body in self.FILES.items():
            self.s3.put_object(Bucket="crsw", Key=self.DOCS + "/" + path, Body=body)
        super().seed()

    def url(self, member, dataset=None):
        return "/preview/%s/files/%s" % (dataset or self.DOCS, member)

    def test_a_table_as_a_page(self):
        r = self.app().get(self.url("events.csv"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/html"))
        self.assertIn("<th>id</th><th>place</th>", r.text)
        self.assertIn("<td>1</td><td>Lagos</td>", r.text)
        self.assertIn("The whole file: 2 rows.", r.text)
        self.assertIn('<a href="/datasets/%s">Back to the dataset</a>' % self.DOCS, r.text)
        self.assertIn('href="/datasets/%s/files/events.csv" download' % self.DOCS, r.text)

    def test_what_the_file_holds_is_escaped(self):
        c = self.app()
        self.assertIn("&lt;b&gt;Accra&lt;/b&gt;", c.get(self.url("events.csv")).text)
        text = c.get(self.url("notes/read me.md")).text
        self.assertIn("# Notes\n&lt;script&gt;alert(1)&lt;/script&gt;</pre>", text)
        self.assertNotIn("<script", text)
        self.assertIn("The whole file.", text)

    def test_the_fragment_is_the_sample_alone(self):
        r = self.app().get(self.url("events.csv"), params={"fragment": "1"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.text.lstrip().startswith('<div class="sample">'))
        self.assertNotIn("<html", r.text)
        self.assertNotIn("Back to the dataset", r.text)
        self.assertIn("<td>1</td><td>Lagos</td>", r.text)

    def test_only_the_top_of_a_large_file_is_asked_for(self):
        self.assertGreater(len(self.FILES["big.csv"]), 3 * preview.PREVIEW_BYTES)
        c = self.app()
        with mock.patch.object(self.s3, "get_object", wraps=self.s3.get_object) as spy:
            r = c.get(self.url("big.csv"))
        ranges = [k.kwargs.get("Range") for k in spy.call_args_list
                  if k.kwargs.get("Key", "").endswith("/big.csv")]
        self.assertEqual(ranges, ["bytes=0-%d" % (preview.PREVIEW_BYTES - 1)])
        self.assertIn("<td>49</td><td>x</td>", r.text)
        self.assertNotIn("<td>50</td>", r.text)
        self.assertIn("The first 50 rows. Download the file for the rest.", r.text)

    def test_an_empty_file_is_never_fetched(self):
        c = self.app()
        with mock.patch.object(self.s3, "get_object", wraps=self.s3.get_object) as spy:
            r = c.get(self.url("empty.txt"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("This file is empty.", r.text)
        self.assertFalse([k for k in spy.call_args_list
                          if k.kwargs.get("Key", "").endswith("/empty.txt")])

    def test_a_text_name_on_a_binary_file(self):
        r = self.app().get(self.url("wrong.txt"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("does not look like text", r.text)

    def test_the_checks_are_the_downloads(self):
        c = self.app()
        self.assertEqual(c.get(self.url("t1.txt", AMBER)).status_code, 403)
        self.assertEqual(c.get(self.url("nope.csv")).status_code, 404)
        self.assertEqual(c.get(self.url("a.csv", "rs2/csac/green/0_raw/nothing")).status_code, 404)
        r = c.get(self.url("scan.png"))
        self.assertEqual((r.status_code, r.json()["detail"]),
                         (404, "no preview for this kind of file"))
        # Named by the record, gone from the store.
        self.s3.delete_object(Bucket="crsw", Key=self.DOCS + "/events.csv")
        self.assertEqual(c.get(self.url("events.csv")).status_code, 404)

    def test_no_read_role_no_preview(self):
        from fastapi.testclient import TestClient
        from crsw_web.app import create_app
        from crsw_web.config import Settings
        from tests.test_web_catalogue import SETTINGS, VOCAB
        c = TestClient(create_app(Settings(**SETTINGS), s3_client=self.s3, vocab_dict=VOCAB))
        self.assertEqual(c.get(self.url("events.csv")).status_code,
                         c.get("/datasets/%s/files/events.csv" % self.DOCS).status_code)

    def test_the_dataset_page_offers_view_on_text_and_tables(self):
        c = self.app()
        page = c.get("/datasets/" + self.DOCS).text
        self.assertEqual(page.count("<details class=\"view\" data-preview="), 5)
        self.assertIn('data-preview="/preview/%s/files/notes/read%%20me.md?fragment=1"'
                      % self.DOCS, page)
        self.assertIn('<a href="/preview/%s/files/events.csv">Open the preview</a>'
                      % self.DOCS, page)
        self.assertNotIn("files/scan.png?fragment", page)
        self.assertEqual(page.count("<script"), 1)
        self.assertIn('<script src="/static/dataset.js" defer></script>', page)
        self.assertEqual(c.get("/static/dataset.js").status_code, 200)
        # Where the files may not be downloaded there is nothing to open.
        locked = c.get("/datasets/" + AMBER).text
        self.assertNotIn("data-preview", locked)
        self.assertNotIn("<script", locked)


@unittest.skipUnless(HAVE_WEB, "web extras not installed")
class TestPdfView(CatalogueBase):
    """A PDF is sent for display when the page asks, for the browser's
    own viewer in a new tab; the access rule is the download's."""
    PAPERS = "rs2/csac/green/0_raw/reports"

    def seed(self):
        self.put_record(self.PAPERS, dict(META, dataset="reports"),
                        [record.manifest_entry("annual report.PDF", "a" * 64, 20),
                         record.manifest_entry("drawing.svg", "b" * 64, 5)],
                        "k1234567", "88888888-8888-4888-8888-888888888888")
        super().seed()

    def url(self, member):
        return "/datasets/%s/files/%s" % (self.PAPERS, member)

    def test_inline_sends_it_as_a_pdf_and_a_range_still_works(self):
        c = self.app()
        r = c.get(self.url("annual report.PDF"), params={"inline": "1"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "application/pdf")
        self.assertEqual(r.headers["content-disposition"], "inline")
        r = c.get(self.url("annual report.PDF"), params={"inline": "1"},
                  headers={"Range": "bytes=0-3"})
        self.assertEqual((r.status_code, r.content), (206, b"xxxx"))

    def test_without_the_asking_it_is_an_attachment(self):
        c = self.app()
        for member, params in (("annual report.PDF", {}), ("drawing.svg", {"inline": "1"})):
            r = c.get(self.url(member), params=params)
            self.assertEqual(r.headers["content-type"], "application/octet-stream")
            self.assertTrue(r.headers["content-disposition"].startswith("attachment"))

    def test_the_page_links_view_to_a_new_tab(self):
        page = self.app().get("/datasets/" + self.PAPERS).text
        self.assertIn('<a class="view" href="/datasets/%s/files/annual%%20report.PDF?inline=1" '
                      'target="_blank" rel="noopener">View</a>' % self.PAPERS, page)
        self.assertEqual(page.count('class="view"'), 1)
        self.assertNotIn("<script", page)


if __name__ == "__main__":
    unittest.main()
