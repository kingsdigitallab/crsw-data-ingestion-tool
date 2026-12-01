"""What a deposit means, independent of how bytes move.

The orchestration that was inside the CLI's perform_deposits: which
keys a batch lands at, how the dataset record is assembled from the
batch plus any existing record, the exact bytes the record is written
as, and the completion check that proves every manifest entry is in
the store. The CLI (rclone) and the web service (boto3) both call
these so the record and labels are byte-identical whichever route a
researcher used.

No user I/O, no network. Stdlib only. Time and identity are passed
in, never looked up, so tests are deterministic."""
import json
from typing import Callable, Dict, List, Optional, Tuple

from . import keys
from . import record


def parse_provenance_file(text: str) -> Tuple[List[Dict], List[Dict]]:
    """A `--provenance FILE` (r8 §3): either a JSON list of activities,
    or an object with `provenance` and/or `derived_from`. Returns
    (provenance, derived_from), each possibly empty. Shape errors raise
    ValueError naming the entry; the full activity and reference checks
    run in validate_record once the manifest exists. Strings in
    `derived_from` become references by the shared rule."""
    try:
        doc = json.loads(text)
    except ValueError as e:
        raise ValueError("provenance file is not JSON: %s" % e)
    if isinstance(doc, list):
        doc = {"provenance": doc}
    if not isinstance(doc, dict):
        raise ValueError("provenance file must be a list of activities or "
                         "an object with provenance and/or derived_from")
    unknown = sorted(set(doc) - {"provenance", "derived_from"})
    if unknown:
        raise ValueError("provenance file has unknown key(s): %s"
                         % ", ".join(unknown))
    provenance = doc.get("provenance") or []
    if not isinstance(provenance, list):
        raise ValueError("provenance must be a list of activities")
    for i, act in enumerate(provenance):
        if not isinstance(act, dict) or not act.get("activity"):
            raise ValueError("provenance[%d] must be an object with an "
                             "activity" % (i + 1))
    derived = doc.get("derived_from") or []
    if isinstance(derived, str):
        derived = [derived]
    if not isinstance(derived, list):
        raise ValueError("derived_from must be a list")
    refs = []
    for i, item in enumerate(derived):
        if isinstance(item, str):
            refs.extend(record.references_from_lines([item]))
        elif isinstance(item, dict):
            refs.append(item)
        else:
            raise ValueError("derived_from[%d] must be a reference object "
                             "or a string" % (i + 1))
    return provenance, refs

# A "meta" dict is the validated interview/form result. Required keys:
# strand, project, sensitivity, state, dataset, domain (a list, primary
# first; a bare code is wrapped), version, abstract, subject (list),
# coverage_start, coverage_end. Optional: vocabulary_version, creator,
# source_type, source_detail, provider (list of slugs), license,
# steward, derived_from (list of references), provenance (list of
# activities), spatial (list of place codes), spatial_note, notes,
# language, ethics_ref.


def plan_keys(meta: Dict, members: List[str],
              display: Optional[List[str]] = None) -> List[Tuple[str, str]]:
    """(member, key) for every member, in input order. Raises ValueError
    when two members would land at the same key - that would be a
    silent overwrite inside one batch. build_key does the per-part
    validation (red, reserved names, member-path grammar).

    `display`, aligned with `members`, is what to call each one in the
    collision message (the CLI passes local paths; the web route can
    pass the browser's relative names)."""
    display = list(display) if display is not None else list(members)
    out = []
    seen = {}
    for member, name in zip(members, display):
        key = keys.build_key(meta["strand"], meta["project"],
                             meta["sensitivity"], meta["state"],
                             meta["dataset"], member)
        if key in seen:
            raise ValueError(
                "%s and %s would land at the same key (%s) - rename one "
                "and re-run" % (seen[key], name, key))
        seen[key] = name
        out.append((member, key))
    return out


def dataset_prefix(meta: Dict) -> str:
    return keys.dataset_prefix(meta["strand"], meta["project"],
                               meta["sensitivity"], meta["state"],
                               meta["dataset"])


def dataset_uuid_for(existing: Optional[Dict], mint=record.mint_uuid) -> str:
    """The existing record's UUID, or a fresh one for a first deposit
    (r5 Q1: minted once per prefix, stable across moves)."""
    return existing["dataset_uuid"] if existing else mint()


# Descriptive fields a deposit to an existing dataset starts from (r5 §4).
# Not derived_from: assemble_record keeps the existing list unless this
# deposit supplies one (r8 §3), so a form must not echo it back.
INHERITED_FIELDS = ("domain", "steward", "version", "subject", "abstract", "license",
                    "source_type", "source_detail", "creator", "provider",
                    "spatial", "spatial_note", "notes")

# r11: the optional descriptive fields a re-deposit must never drop.
# Since r14 they follow the stricter rule below with the rest of the
# description: the stored value stands, whatever the deposit supplies.
# (The name is from r11, when a deposit that supplied one replaced it.)
KEPT_UNLESS_SUPPLIED = ("provider", "spatial", "spatial_note", "notes",
                        "language", "ethics_ref")

# r14: a dataset's description. A deposit to a dataset that exists adds
# files and never changes these: assemble_record takes each from the
# stored record. A change to one is a deliberate act with its own route
# (promoter recategorise --changes), never a side effect of a deposit.
REQUIRED_DESCRIPTION = ("abstract", "subject", "domain")
DESCRIPTION_FIELDS = REQUIRED_DESCRIPTION + (
    "steward", "license", "creator", "source_type",
    "source_detail") + KEPT_UNLESS_SUPPLIED


def defaults_from_record(existing: Optional[Dict]) -> Dict:
    """The values a new deposit to an existing dataset begins with: the
    record's descriptive fields, and its coverage as coverage_start and
    coverage_end. Blank fields are left out. The CLI offers these as its
    prompt defaults and the web form prefills from them, so the two
    routes inherit the same things."""
    if not existing:
        return {}
    out: Dict = {}
    for field in INHERITED_FIELDS:
        value = existing.get(field)
        if value:
            out[field] = list(value) if isinstance(value, list) else value
    temporal = existing.get("temporal") or {}
    for part, field in (("start", "coverage_start"), ("end", "coverage_end")):
        if temporal.get(part):
            out[field] = temporal[part]
    return out


def _version_tuple(value) -> Optional[Tuple[int, int]]:
    normalised = record.normalise_version(value) if isinstance(value, str) else None
    if normalised is None:
        return None
    major, minor = normalised.split("-")
    return int(major), int(minor)


def version_not_lower(new, existing) -> bool:
    """False when `new` is a lower version than the record's (a re-deposit
    with the form's default 1-0 over a dataset at 3-0). Anything that is
    not a version compares as fine: the validators say what is wrong."""
    a, b = _version_tuple(new), _version_tuple(existing)
    if a is None or b is None:
        return True
    return a >= b


def kept_version(new, existing):
    """The version a deposit to an existing dataset leaves it at (r14):
    the stored one, unless the deposit's is higher. A stored value that
    is not a version gives way to the deposit's."""
    a, b = _version_tuple(new), _version_tuple(existing)
    if b is None:
        return new
    if a is None or a < b:
        return existing
    return new


def stored_description(meta: Dict, existing: Dict) -> Dict:
    """`meta` as a deposit to `existing` may use it (r14): every field
    of the description as the stored record has it, an optional one
    the record lacks left empty and never filled from the deposit. A
    required field the stored record lacks (no valid record does) is
    the deposit's, so a damaged record cannot empty the new one.
    Subjects come with their vocabulary_version and without this
    deposit's category_history, which is about subjects not used."""
    out = dict(meta)
    for field in DESCRIPTION_FIELDS:
        stored = existing.get(field)
        if stored or field not in REQUIRED_DESCRIPTION:
            out[field] = list(stored) if isinstance(stored, list) else stored
    if existing.get("subject"):
        out["vocabulary_version"] = existing.get("vocabulary_version")
        out["category_history"] = []
    out["version"] = kept_version(meta.get("version"), existing.get("version"))
    return out


def assemble_record(meta: Dict, existing: Optional[Dict],
                    entries: List[Dict], depositor: str, now: str,
                    dataset_uuid: str, created: Optional[str] = None
                    ) -> Tuple[Dict, List[Dict], List[str], List[str]]:
    """The record for this deposit, plus (union, added, updated) for
    the caller's report.

    Rules carried over from the CLI unchanged (r5 Q4, Q5):
    - manifest is the union of existing and batch; nothing is removed
    - the coverage envelope widens over every member's own range AND the
      old envelope, so legacy members whose per-file coverage was never
      recorded stay contained
    - `created` is preserved from the existing record, else `created`
      if the caller knows when the dataset first came into being (the
      promoter passes the staged record's), else now; `modified` is now
    - depositors accumulate, first-seen order, no repeats
    - provenance activities accumulate too: the existing list followed by
      whatever this deposit supplies (r8 §3, decided); derived_from is
      this deposit's list if it supplies one, else the existing one
    - r14: the description of a dataset that exists stands
      (DESCRIPTION_FIELDS, stored_description), whatever this deposit
      sent, and its version is never lowered (kept_version). A first
      deposit's description is its own.
    The result is NOT validated here: callers run record.validate_record
    with their vocabulary and treat errors as fatal before writing."""
    existing = existing or {}
    if existing:
        meta = stored_description(meta, existing)
    existing_files = existing.get("files") or None
    provenance = list(existing.get("provenance") or []) + list(
        meta.get("provenance") or [])
    derived_from = meta.get("derived_from") or existing.get("derived_from")
    kept = {name: meta.get(name) for name in KEPT_UNLESS_SUPPLIED}
    # r9: category history accumulates the same way (the promoter adds
    # entries when it maps a staged record's stale terms).
    category_history = list(existing.get("category_history") or []) + list(
        meta.get("category_history") or [])
    union, added, updated = record.merge_manifest(existing_files, entries)
    pairs = [record.temporal_pair(e.get("temporal")) for e in union]
    if existing:
        pairs.append(record.temporal_pair(existing.get("temporal")))
    cov_start, cov_end = record.widen(
        (meta["coverage_start"], meta["coverage_end"]), pairs)
    rec = record.build_record(
        dataset_uuid=dataset_uuid,
        identifier=dataset_prefix(meta),
        strand=meta["strand"], domain=meta["domain"],
        project=meta["project"], dataset=meta["dataset"],
        state=meta["state"], sensitivity=meta["sensitivity"],
        temporal=record.temporal_object(cov_start, cov_end),
        version=meta["version"], abstract=meta["abstract"],
        subject=list(meta["subject"]), files=union,
        created=existing.get("created") or created or now,
        modified=now,
        vocabulary_version=meta.get("vocabulary_version"),
        creator=meta.get("creator"),
        source_type=meta.get("source_type"),
        source_detail=meta.get("source_detail"),
        provider=kept["provider"],
        license=meta.get("license"), steward=meta.get("steward"),
        depositors=record.append_depositor(
            existing.get("depositors"), depositor),
        derived_from=derived_from, provenance=provenance,
        category_history=category_history,
        language=kept["language"], ethics_ref=kept["ethics_ref"],
        spatial=kept["spatial"], spatial_note=kept["spatial_note"],
        notes=kept["notes"])
    return rec, union, added, updated


def merged_record_errors(meta: Dict, existing: Optional[Dict],
                         entries: List[Dict], depositor: str, validate) -> List[str]:
    """What is wrong with the record a deposit to `existing` would write,
    found before anything is copied or uploaded (r14). The stored
    description stands in that record, so a stored record that no
    longer passes (a subject since retired, say) makes the merged one
    fail whatever the deposit sent; the caller refuses the deposit whole
    instead of leaving files in place with no record that lists them.
    `validate` is the caller's record.validate_record with its own
    vocabulary: a record in, (errors, warnings) out. Nothing is written."""
    if not existing:
        return []
    rec, _, _, _ = assemble_record(meta, existing, entries, depositor,
                                   record.utc_now_iso(), dataset_uuid_for(existing))
    return list(validate(rec)[0])


def record_bytes(rec: Dict) -> bytes:
    """The exact bytes a record is stored as: UTF-8, LF only, trailing
    newline. The record's own checksum label is computed from these
    bytes, so they must not vary by platform (r7 §4) or by route."""
    return record.record_json(rec).encode("utf-8")


def completion_problems(prefix: str, entries: List[Dict],
                        stored_size: Callable[[str], Optional[int]]
                        ) -> List[str]:
    """Completion check (r5 Q4): every manifest entry exists at
    prefix + '/' + path with the recorded size. Sizes only, never
    checksum-vs-ETag (r2 §0). `stored_size` maps an object key to its
    size in the store, or None when absent. Returns problems, empty
    when the deposit is complete."""
    problems = []
    for entry in entries:
        key = prefix + "/" + entry["path"]
        size = stored_size(key)
        if size is None:
            problems.append("no object at %s" % key)
        elif size != entry["bytes"]:
            problems.append("size mismatch at %s: expected %d, stored %s"
                            % (key, entry["bytes"], size))
    return problems
