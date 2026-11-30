import unittest

from crsw_deposit import deposit_logic, record

META = {
    "strand": "rs2", "project": "csac", "sensitivity": "green",
    "state": "2_final", "dataset": "poc", "domain": "quant",
    "version": "1-0", "abstract": "words " * 60,
    "subject": ["forced-labour"],
    "coverage_start": "2020", "coverage_end": "2021",
    "license": "CC-BY-4.0",
}
NOW = "2026-09-18T10:00:00Z"
LATER = "2026-09-19T10:00:00Z"
UUID = "12345678-1234-4123-8123-123456789abc"


def entry(path, checksum="a" * 64, size=1, temporal=None):
    return record.manifest_entry(path, checksum, size, temporal=temporal)


class TestPlanKeys(unittest.TestCase):
    def test_keys_in_input_order(self):
        out = deposit_logic.plan_keys(META, ["b.csv", "sub/a.csv"])
        self.assertEqual(out, [
            ("b.csv", "rs2/csac/green/2_final/poc/b.csv"),
            ("sub/a.csv", "rs2/csac/green/2_final/poc/sub/a.csv"),
        ])

    def test_collision_names_display_labels(self):
        with self.assertRaises(ValueError) as cm:
            deposit_logic.plan_keys(META, ["x.csv", "x.csv"],
                                    display=["a/x.csv", "b/x.csv"])
        self.assertIn("a/x.csv and b/x.csv", str(cm.exception))

    def test_collision_defaults_to_member_names(self):
        with self.assertRaises(ValueError) as cm:
            deposit_logic.plan_keys(META, ["x.csv", "x.csv"])
        self.assertIn("x.csv and x.csv", str(cm.exception))

    def test_red_refused(self):
        from crsw_deposit import keys
        with self.assertRaises(keys.RedDataError):
            deposit_logic.plan_keys(dict(META, sensitivity="red"), ["a"])


class TestDatasetUuid(unittest.TestCase):
    def test_first_deposit_mints(self):
        self.assertEqual(
            deposit_logic.dataset_uuid_for(None, mint=lambda: "new"), "new")

    def test_existing_record_keeps_uuid(self):
        self.assertEqual(
            deposit_logic.dataset_uuid_for({"dataset_uuid": "old"},
                                           mint=lambda: "new"), "old")


class TestAssembleRecord(unittest.TestCase):
    def test_first_deposit(self):
        rec, union, added, updated = deposit_logic.assemble_record(
            META, None, [entry("a.csv")], "k1234567", NOW, UUID)
        self.assertEqual(rec["dataset_uuid"], UUID)
        self.assertEqual(rec["identifier"], "rs2/csac/green/2_final/poc")
        self.assertEqual(rec["created"], NOW)
        self.assertEqual(rec["modified"], NOW)
        self.assertEqual(rec["depositors"], ["k1234567"])
        self.assertEqual(rec["temporal"], {"start": "2020", "end": "2021"})
        self.assertEqual([e["path"] for e in union], ["a.csv"])
        self.assertEqual(added, ["a.csv"])
        self.assertEqual(updated, [])
        errors, _ = record.validate_record(rec, {"forced-labour"})
        self.assertEqual(errors, [])

    def test_repeat_deposit_preserves_created_and_accumulates(self):
        existing = {
            "dataset_uuid": UUID, "created": NOW,
            "depositors": ["alice"],
            "temporal": {"start": "2019", "end": "2021"},
            "files": [entry("a.csv", checksum="b" * 64)],
        }
        rec, union, added, updated = deposit_logic.assemble_record(
            META, existing, [entry("a.csv"), entry("c.csv")],
            "k1234567", LATER, UUID)
        self.assertEqual(rec["created"], NOW)
        self.assertEqual(rec["modified"], LATER)
        self.assertEqual(rec["depositors"], ["alice", "k1234567"])
        # Old envelope kept containment: 2019 < meta's 2020.
        self.assertEqual(rec["temporal"], {"start": "2019", "end": "2021"})
        self.assertEqual([e["path"] for e in union], ["a.csv", "c.csv"])
        self.assertEqual(added, ["c.csv"])
        self.assertEqual(updated, ["a.csv"])

    def test_created_hint_used_only_for_first_deposit(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            META, None, [entry("a.csv")], "d", LATER, UUID, created=NOW)
        self.assertEqual((rec["created"], rec["modified"]), (NOW, LATER))
        existing = {"dataset_uuid": UUID, "created": "2020-01-01T00:00:00Z",
                    "temporal": {"start": "2020", "end": "2021"},
                    "files": [entry("old.csv")]}
        rec, _, _, _ = deposit_logic.assemble_record(
            META, existing, [entry("a.csv")], "d", LATER, UUID, created=NOW)
        self.assertEqual(rec["created"], "2020-01-01T00:00:00Z")

    # r8 §3 (decided): the provenance merge rule lives here for every route.
    REF_A = {"kind": "external", "url": "https://a.example"}
    REF_B = {"kind": "dataset", "identifier": "rs2/csac/amber/1_interim/b"}
    ACT_1 = {"activity": "clean", "tool": {"name": "t1"}}
    ACT_2 = {"activity": "convert", "tool": {"name": "t2"}}

    def _existing(self, **more):
        base = {"dataset_uuid": UUID, "created": NOW,
                "temporal": {"start": "2020", "end": "2021"},
                "files": [entry("old.csv")]}
        base.update(more)
        return base

    def test_activities_append_to_existing(self):
        existing = self._existing(provenance=[self.ACT_1])
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, provenance=[self.ACT_2]), existing, [entry("a.csv")], "d", LATER, UUID)
        self.assertEqual(rec["provenance"], [self.ACT_1, self.ACT_2])
        # The same pipeline run twice is two activities; nothing is de-duplicated.
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, provenance=[self.ACT_1]), existing, [entry("a.csv")], "d", LATER, UUID)
        self.assertEqual(rec["provenance"], [self.ACT_1, self.ACT_1])

    def test_existing_activities_carry_over_when_none_supplied(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            META, self._existing(provenance=[self.ACT_1]), [entry("a.csv")], "d", LATER, UUID)
        self.assertEqual(rec["provenance"], [self.ACT_1])
        rec, _, _, _ = deposit_logic.assemble_record(META, None, [entry("a.csv")], "d", NOW, UUID)
        self.assertNotIn("provenance", rec)

    def test_derived_from_replaced_only_when_supplied(self):
        existing = self._existing(derived_from=[self.REF_A])
        rec, _, _, _ = deposit_logic.assemble_record(
            META, existing, [entry("a.csv")], "d", LATER, UUID)
        self.assertEqual(rec["derived_from"], [self.REF_A])
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, derived_from=[self.REF_B]), existing, [entry("a.csv")], "d", LATER, UUID)
        self.assertEqual(rec["derived_from"], [self.REF_B])
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, derived_from=[self.REF_B]), None, [entry("a.csv")], "d", NOW, UUID)
        self.assertEqual(rec["derived_from"], [self.REF_B])

    def test_envelope_widens_over_member_coverage(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            META, None,
            [entry("a.csv", temporal={"start": "1990", "end": "2025-06-30"})],
            "d", NOW, UUID)
        self.assertEqual(rec["temporal"],
                         {"start": "1990", "end": "2025-06-30"})

    def test_never_removes_existing_members(self):
        existing = {"dataset_uuid": UUID, "created": NOW,
                    "temporal": {"start": "2020", "end": "2021"},
                    "files": [entry("old.csv")]}
        rec, _, _, _ = deposit_logic.assemble_record(
            META, existing, [entry("new.csv")], "d", LATER, UUID)
        self.assertEqual([e["path"] for e in rec["files"]],
                         ["new.csv", "old.csv"])


class TestR11Fields(unittest.TestCase):
    """r11: domain is a list, primary first; provider, spatial,
    spatial_note, notes, language and ethics_ref are kept from the
    existing record (since r14, whatever this deposit supplies)."""

    def test_domain_string_is_wrapped_and_list_kept(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            META, None, [entry("a.csv")], "k1", NOW, UUID)
        self.assertEqual(rec["domain"], ["quant"])
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, domain=["geo", "quant"]), None, [entry("a.csv")], "k1", NOW, UUID)
        self.assertEqual(rec["domain"], ["geo", "quant"])

    def test_redeposit_keeps_the_fields_whatever_is_supplied(self):
        first, _, _, _ = deposit_logic.assemble_record(
            dict(META, provider=["acled"], spatial=["m49:419"], spatial_note="admin1",
                 notes="aggregated", language=["en"], ethics_ref="E1"),
            None, [entry("a.csv")], "k1", NOW, UUID)
        again, _, _, _ = deposit_logic.assemble_record(
            META, first, [entry("b.csv")], "k2", LATER, UUID)
        for field in ("provider", "spatial", "spatial_note", "notes", "language",
                      "ethics_ref"):
            self.assertEqual(again[field], first[field], field)
        third, _, _, _ = deposit_logic.assemble_record(
            dict(META, spatial=["iso:CO"], notes="new note"), again,
            [entry("c.csv")], "k2", LATER, UUID)
        # r14: a supplied value no longer replaces the stored one.
        self.assertEqual((third["spatial"], third["notes"], third["provider"]),
                         (["m49:419"], "aggregated", ["acled"]))


class TestStoredDescriptionStands(unittest.TestCase):
    """r14: a deposit to a dataset that exists adds files and never
    changes its description, whatever the deposit sent."""
    STORED = dict(META, abstract="stored " * 60, subject=["forced-labour"],
                  domain=["geo", "quant"], steward="Sam", license="CC-BY-NC-4.0",
                  creator="The archive", source_type="archive",
                  source_detail="Box 12, the county record office", version="2-1",
                  vocabulary_version="2026-10-01")
    SENT = dict(META, abstract="sent " * 60, subject=["kilns"], domain=["qual"],
                steward="Someone else", license="CC-BY-4.0", creator="Me",
                source_type="other", source_detail="typed in a hurry",
                provider=["acled"], spatial=["iso:CO"], spatial_note="n", notes="n",
                language=["es"], ethics_ref="E9", vocabulary_version="2026-11-01",
                category_history=[{"kind": "rename", "from": ["a"], "to": ["kilns"]}])

    def stored(self, **more):
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(self.STORED, **more), None, [entry("a.csv")], "k1", NOW, UUID)
        return rec

    def again(self, sent, stored=None):
        rec, _, _, _ = deposit_logic.assemble_record(
            sent, stored or self.stored(), [entry("b.csv")], "k2", LATER, UUID)
        return rec

    def test_every_field_of_the_description_is_the_stored_one(self):
        stored = self.stored()
        rec = self.again(self.SENT, stored)
        for field in deposit_logic.DESCRIPTION_FIELDS:
            self.assertEqual(rec.get(field), stored.get(field), field)
        self.assertEqual(rec["vocabulary_version"], "2026-10-01")
        self.assertNotIn("category_history", rec)
        # What a deposit is for still happens.
        self.assertEqual([e["path"] for e in rec["files"]], ["a.csv", "b.csv"])
        self.assertEqual(rec["depositors"], ["k1", "k2"])
        self.assertEqual(rec["modified"], LATER)

    def test_a_blank_licence_does_not_become_the_default(self):
        # The fault this rule was written for: the form sends its default
        # licence when the box is left blank.
        rec = self.again(dict(META, license="CC-BY-4.0"))
        self.assertEqual(rec["license"], "CC-BY-NC-4.0")
        rec = self.again({k: v for k, v in META.items() if k != "license"})
        self.assertEqual(rec["license"], "CC-BY-NC-4.0")

    def test_an_empty_stored_field_is_not_filled(self):
        rec = self.again(self.SENT)
        for field in ("provider", "spatial", "spatial_note", "notes", "language",
                      "ethics_ref"):
            self.assertFalse(rec.get(field), field)
        stored = self.stored()
        for field in ("creator", "steward", "license"):
            stored.pop(field)
        rec = self.again(self.SENT, stored)
        for field in ("creator", "steward", "license"):
            self.assertFalse(rec.get(field), field)

    def test_the_stored_history_is_kept_and_not_added_to(self):
        entry_1 = {"kind": "rename", "from": ["x"], "to": ["forced-labour"]}
        stored = self.stored(category_history=[entry_1])
        self.assertEqual(self.again(self.SENT, stored)["category_history"], [entry_1])

    def test_the_version_is_kept_or_raised_and_never_lowered(self):
        self.assertEqual(self.again(dict(META, version="1-0"))["version"], "2-1")
        self.assertEqual(self.again(dict(META, version="2-1"))["version"], "2-1")
        self.assertEqual(self.again(dict(META, version="3-0"))["version"], "3-0")
        self.assertEqual(deposit_logic.kept_version("1-0", None), "1-0")
        self.assertEqual(deposit_logic.kept_version("1-0", "not a version"), "1-0")
        self.assertEqual(deposit_logic.kept_version("nonsense", "2-0"), "2-0")

    def test_coverage_still_widens_and_never_narrows(self):
        rec = self.again(dict(META, coverage_start="1990", coverage_end="2021"))
        self.assertEqual(rec["temporal"], {"start": "1990", "end": "2021"})
        rec = self.again(dict(META, coverage_start="2021", coverage_end="2021"))
        self.assertEqual(rec["temporal"], {"start": "2020", "end": "2021"})

    def test_origin_keeps_its_own_rules(self):
        ref = {"kind": "external", "url": "https://a.example"}
        act = {"activity": "clean", "tool": {"name": "t1"}}
        rec = self.again(dict(META, derived_from=[ref], provenance=[act]))
        self.assertEqual((rec["derived_from"], rec["provenance"]), ([ref], [act]))

    def test_a_first_deposit_is_described_by_itself(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            self.SENT, None, [entry("a.csv")], "k1", NOW, UUID)
        self.assertEqual((rec["license"], rec["abstract"], rec["subject"], rec["notes"]),
                         ("CC-BY-4.0", self.SENT["abstract"], ["kilns"], "n"))
        self.assertEqual(len(rec["category_history"]), 1)

    def test_a_stored_record_with_no_required_field_cannot_empty_the_new_one(self):
        damaged = {"dataset_uuid": UUID, "created": NOW,
                   "temporal": {"start": "2020", "end": "2021"}, "files": [entry("a.csv")]}
        rec = self.again(self.SENT, damaged)
        self.assertEqual((rec["abstract"], rec["subject"], rec["domain"]),
                         (self.SENT["abstract"], ["kilns"], ["qual"]))
        self.assertFalse(rec.get("license"))

    def test_merged_record_errors_are_found_before_anything_is_written(self):
        check = lambda rec: record.validate_record(rec, {"forced-labour", "kilns"})
        # A first deposit has nothing stored to fail.
        self.assertEqual(deposit_logic.merged_record_errors(
            self.SENT, None, [entry("b.csv")], "k2", check), [])
        self.assertEqual(deposit_logic.merged_record_errors(
            self.SENT, self.stored(), [entry("b.csv")], "k2", check), [])
        # The stored subject has since left the vocabulary: the deposit's
        # own subject is valid, and does not rescue it.
        stale = lambda rec: record.validate_record(rec, {"kilns"})
        errors = deposit_logic.merged_record_errors(
            self.SENT, self.stored(), [entry("b.csv")], "k2", stale)
        self.assertEqual(len(errors), 1)
        self.assertIn("forced-labour", errors[0])

    def test_the_stored_lists_are_copied_not_shared(self):
        stored = self.stored()
        rec = self.again(self.SENT, stored)
        rec["subject"].append("x")
        self.assertEqual(stored["subject"], ["forced-labour"])


class TestDefaultsFromRecord(unittest.TestCase):
    """What a deposit to an existing dataset starts from (r5 §4), the
    same for the CLI's prompts and the web form's prefill."""

    def test_descriptive_fields_and_coverage_carry_over(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, steward="Cy", creator="Cy", source_type="archive",
                 source_detail="The CSAC database", version="3-0"),
            None, [entry("a.csv")], "k1", NOW, UUID)
        d = deposit_logic.defaults_from_record(rec)
        self.assertEqual(d, {
            "domain": ["quant"], "steward": "Cy", "version": "3-0",
            "subject": ["forced-labour"], "abstract": META["abstract"],
            "coverage_start": "2020", "coverage_end": "2021",
            "license": "CC-BY-4.0", "source_type": "archive",
            "source_detail": "The CSAC database", "creator": "Cy"})

    def test_r11_fields_carry_over_too(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, provider=["acled"], spatial=["m49:419"],
                 spatial_note="admin1", notes="aggregated"),
            None, [entry("a.csv")], "k1", NOW, UUID)
        d = deposit_logic.defaults_from_record(rec)
        self.assertEqual((d["provider"], d["spatial"], d["spatial_note"], d["notes"]),
                         (["acled"], ["m49:419"], "admin1", "aggregated"))
        d["provider"].append("x")
        self.assertEqual(rec["provider"], ["acled"])
        # A copy, never the record's own list.
        d["subject"].append("x")
        self.assertEqual(rec["subject"], ["forced-labour"])

    def test_blank_fields_are_left_out_and_derived_from_is_not_copied(self):
        rec = {"version": "", "abstract": None, "temporal": {"start": "1990"},
               "derived_from": [{"identifier": "rs1/x/green/0_raw/y"}], "license": "x"}
        self.assertEqual(deposit_logic.defaults_from_record(rec),
                         {"coverage_start": "1990", "license": "x"})
        self.assertEqual(deposit_logic.defaults_from_record(None), {})


class TestVersionNotLower(unittest.TestCase):
    def test_compares_as_numbers(self):
        f = deposit_logic.version_not_lower
        self.assertTrue(f("3-0", "3-0"))
        self.assertTrue(f("3-1", "3-0"))
        self.assertTrue(f("10-0", "9-5"))
        self.assertFalse(f("2-9", "3-0"))
        self.assertFalse(f("3-0", "3-1"))
        self.assertFalse(f("1-0", "3-0"))

    def test_unreadable_values_do_not_block(self):
        f = deposit_logic.version_not_lower
        self.assertTrue(f("3-0", None))
        self.assertTrue(f("3-0", "draft"))
        self.assertTrue(f(None, "3-0"))


class TestRecordBytes(unittest.TestCase):
    def test_lf_only_utf8_trailing_newline(self):
        rec, _, _, _ = deposit_logic.assemble_record(
            dict(META, abstract="café " * 60), None, [entry("a.csv")],
            "d", NOW, UUID)
        data = deposit_logic.record_bytes(rec)
        self.assertNotIn(b"\r", data)
        self.assertTrue(data.endswith(b"\n"))
        self.assertIn("café".encode("utf-8"), data)  # ensure_ascii off
        self.assertEqual(data.decode("utf-8"), record.record_json(rec))


class TestCompletionProblems(unittest.TestCase):
    def test_complete(self):
        sizes = {"p/a.csv": 3, "p/b.csv": 5}
        problems = deposit_logic.completion_problems(
            "p", [entry("a.csv", size=3), entry("b.csv", size=5)], sizes.get)
        self.assertEqual(problems, [])

    def test_missing_and_mismatch_reported_per_key(self):
        sizes = {"p/a.csv": 4}
        problems = deposit_logic.completion_problems(
            "p", [entry("a.csv", size=3), entry("b.csv", size=5)], sizes.get)
        self.assertEqual(problems, [
            "size mismatch at p/a.csv: expected 3, stored 4",
            "no object at p/b.csv",
        ])


class TestProvenanceFile(unittest.TestCase):
    """`--provenance FILE` (r8 §3): a list of activities, or an object
    with provenance and/or derived_from."""

    def test_bare_list_is_activities(self):
        prov, refs = deposit_logic.parse_provenance_file(
            '[{"activity": "clean", "tool": {"name": "x"}}]')
        self.assertEqual(prov[0]["activity"], "clean")
        self.assertEqual(refs, [])

    def test_object_with_both_keys_and_string_references(self):
        prov, refs = deposit_logic.parse_provenance_file(
            '{"provenance": [{"activity": "harmonise"}], '
            '"derived_from": ["rs2/csac/amber/1_interim/csac", '
            '{"kind": "external", "url": "https://x.org"}]}')
        self.assertEqual(len(prov), 1)
        self.assertEqual(refs[0], {"kind": "dataset",
                                   "identifier": "rs2/csac/amber/1_interim/csac"})
        self.assertEqual(refs[1]["url"], "https://x.org")

    def test_errors_name_the_entry(self):
        with self.assertRaises(ValueError) as ctx:
            deposit_logic.parse_provenance_file(
                '[{"activity": "clean"}, {"tool": {"name": "no activity"}}]')
        self.assertIn("provenance[2]", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            deposit_logic.parse_provenance_file('{"derived_from": [3]}')
        self.assertIn("derived_from[1]", str(ctx.exception))
        with self.assertRaises(ValueError):
            deposit_logic.parse_provenance_file("not json")
        with self.assertRaises(ValueError) as ctx:
            deposit_logic.parse_provenance_file('{"activities": []}')
        self.assertIn("unknown key", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
