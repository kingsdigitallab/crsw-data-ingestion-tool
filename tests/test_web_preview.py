"""The top of a file as text or as a table (crsw_web/preview.py): pure
functions over the first bytes, no store and no browser."""
import unittest

from crsw_web import preview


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


if __name__ == "__main__":
    unittest.main()
