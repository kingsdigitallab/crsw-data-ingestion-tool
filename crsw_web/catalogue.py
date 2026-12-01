"""What is in the store, read through the read-only key.

The promoter writes `<index_prefix>/datasets.jsonl`, one row per dataset
record in place (promoter/index.py). This cache reads it once, re-reads
at most once per `refresh_seconds`, and keeps the rows in hand when a
re-read fails, so the find page never goes blank because of one bad
request. Records and members are read live, never cached: the record
is the truth and the index only says where to look.

Beside the index the promoter may write `embeddings.parquet` (one
vector per dataset, promoter/embed.py). When it is there, `ask` ranks
datasets by how close their vector is to the question's, after the
question has been turned into ordinary filters (finding-and-reuse.md
§5). Every step of `ask` degrades on its own: no vectors, or the
platform down, and the answer is the ordinary search with a notice."""
import datetime
import io
import json
import logging
import re
import threading
import time
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from botocore.exceptions import ClientError

from crsw_deposit import authority, keys, places as places_mod, record

try:                                    # ranking needs both; optional
    import numpy as np
    import pyarrow.parquet as pq
except ImportError:                      # pragma: no cover
    np = pq = None

log = logging.getLogger("crsw.catalogue")

INDEX_NAME = "datasets.jsonl"
EMBEDDINGS_NAME = "embeddings.parquet"
EXTENTS_NAME = "extents.jsonl"      # promoter/extents.py writes it beside the index
SEARCH_FIELDS = ("identifier", "dataset", "project", "abstract", "creator",
                 "source_detail", "depositor")
RERANK_TOP = 20          # how many candidates the reranker reads
PER_CHOICES = (10, 25, 50)   # projects a page on the find page
PER_DEFAULT = 10


def many(value) -> List[str]:
    """A filter's values as a list: one string, several, or none. Blank
    entries (a form's "any") are dropped, so an empty list means the
    filter is not in use."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def either(values: Sequence[str]) -> str:
    """"a", "a or b", "a, b or c": how the count line names the values
    of one filter, any of which a dataset may match."""
    values = list(values)
    if len(values) <= 1:
        return "".join(values)
    return ", ".join(values[:-1]) + " or " + values[-1]


def _last_sunday(year: int, month: int) -> datetime.datetime:
    """01:00 UTC on the last Sunday of the month: when UK clocks change."""
    day = datetime.datetime(year, month, 31, 1, 0)
    return day - datetime.timedelta(days=(day.weekday() + 1) % 7)


def uk_time(stamp) -> str:
    """A record's UTC timestamp as the date and time in the UK, e.g.
    "2026-11-27 14:05". British Summer Time runs from 01:00 UTC on the
    last Sunday of March to 01:00 UTC on the last Sunday of October; the
    rule is applied here so neither the image nor a Windows laptop needs
    time zone data. Anything that is not a timestamp is shown as far as
    its date."""
    text = stamp if isinstance(stamp, str) else ""
    try:
        utc = datetime.datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return text[:10]
    summer = _last_sunday(utc.year, 3) <= utc < _last_sunday(utc.year, 10)
    return (utc + datetime.timedelta(hours=1 if summer else 0)).strftime("%Y-%m-%d %H:%M")


def group_projects(rows: Sequence[Dict]) -> List[Dict]:
    """The find page's list, projects first: one group per (strand,
    project) in order of first appearance, so a newest-first list stays
    newest-first and an answer's ranking puts the best match's project
    at the top. Rows keep their order inside the group. `datasets` is
    the same rows folded by dataset name, so a dataset held at two
    states is shown under one name; `counted` says how many."""
    groups: Dict[Tuple[str, str], Dict] = {}
    for r in rows:
        key = (r.get("strand") or "", r.get("project") or "")
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"strand": key[0], "project": key[1], "rows": [],
                               "files": 0, "bytes": 0, "modified": ""}
        g["rows"].append(r)
        g["files"] += int(r.get("files") or 0)
        g["bytes"] += int(r.get("bytes") or 0)
        g["modified"] = max(g["modified"], r.get("modified") or "")
    for g in groups.values():
        g["datasets"] = fold_datasets(g["rows"])
        g["counted"] = counted(g["datasets"])
    return list(groups.values())


def fold_datasets(rows: Sequence[Dict]) -> List[Dict]:
    """Rows of one project folded by dataset name, in order of first
    appearance: [{"dataset": name, "rows": [...]}]. Each row is still
    its own record; this is for display only."""
    by_name: Dict[str, Dict] = {}
    for r in rows:
        name = r.get("dataset") or r.get("identifier") or ""
        by_name.setdefault(name, {"dataset": name, "rows": []})["rows"].append(r)
    return list(by_name.values())


def extent_words(bbox) -> Optional[str]:
    """An index row's `bbox` (west, south, east, north in WGS84, from
    the promoter's extents layer) as the dataset page says it:
    "17.97°N to 18.02°N, 76.8°W to 76.75°W". None when there is no box
    or it is not four numbers."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in bbox):
        return None

    def degrees(value, positive, negative):
        number = ("%.4f" % abs(value)).rstrip("0").rstrip(".")
        return "%s°%s" % (number, positive if value >= 0 else negative)

    west, south, east, north = bbox
    return "%s to %s, %s to %s" % (degrees(south, "N", "S"), degrees(north, "N", "S"),
                                   degrees(west, "E", "W"), degrees(east, "E", "W"))


def counted(datasets: Sequence[Dict]) -> str:
    """How many datasets a folded list holds, in words: "2 datasets",
    "1 dataset in 2 states", or "2 datasets, 3 records" when names and
    records differ in any other way."""
    names = len(datasets)
    records = sum(len(d["rows"]) for d in datasets)
    text = "%d dataset%s" % (names, "" if names == 1 else "s")
    if records == names:
        return text
    if names == 1 and len({r.get("state") for r in datasets[0]["rows"]}) == records:
        return text + " in %d states" % records
    return text + ", %d records" % records


def page_of(items: Sequence, page, per) -> Tuple[List, int, int, int]:
    """One page of `items`: (the slice, the page shown, how many pages,
    the size used). A size that is not a choice is the default; a page
    past the end is the last one, before the start the first."""
    per = per if per in PER_CHOICES else PER_DEFAULT
    pages = max(1, (len(items) + per - 1) // per)
    try:
        page = int(page or 1)
    except (TypeError, ValueError):
        page = 1
    page = min(max(page, 1), pages)
    return list(items[(page - 1) * per:page * per]), page, pages, per


def _plain_term(slug: str) -> Dict:
    return {"facet": "", "slug": slug, "depth": 0, "label": slug, "scope": ""}


def _plain_place(code: str) -> Dict:
    return {"code": code, "depth": 0, "label": code, "kind": ""}


def _not_modified(e: ClientError) -> bool:
    code = e.response.get("Error", {}).get("Code", "")
    status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in ("304", "NotModified") or status == 304


class Catalogue:
    def __init__(self, client, bucket: str, index_prefix: str = "index",
                 refresh_seconds: int = 60,
                 clock: Callable[[], float] = time.monotonic,
                 vocabulary: Optional[Callable[[], Dict]] = None,
                 places: Optional[Callable[[], Dict]] = None):
        self._client = client
        self._bucket = bucket
        self._index_key = index_prefix.strip("/") + "/" + INDEX_NAME
        self._embed_key = index_prefix.strip("/") + "/" + EMBEDDINGS_NAME
        # The promoter's bounding boxes, file by file (promoter/extents.py):
        # read only when a dataset page with a box asks, then kept like
        # the index is.
        self._extents_key = index_prefix.strip("/") + "/" + EXTENTS_NAME
        self._extents: Dict[str, List[Dict]] = {}
        self._extents_etag: Optional[str] = None
        self._extents_at: Optional[float] = None
        self.refresh_seconds = refresh_seconds
        self._clock = clock
        # The vocabulary of the moment (the app's cache), asked for at
        # query time so a merged change reaches the subject filter without
        # a restart. None: subjects match as typed.
        self._vocabulary = vocabulary
        # The places of the moment (r11 §4), the same way: a place filter
        # follows the hierarchy of the file in hand. None: codes match as
        # typed.
        self._places = places
        self._place_cache: Tuple[Optional[Dict], List[Dict]] = (None, [])
        self._lock = threading.Lock()
        self._rows: Optional[List[Dict]] = None
        self._loaded_at: Optional[float] = None
        # ETags of the copies in hand: a refresh asks for the files only
        # if they changed (If-None-Match), so an unchanged index costs a
        # 304 and no parse.
        self._index_etag: Optional[str] = None
        self._embed_etag: Optional[str] = None
        self.error: Optional[str] = None
        # (identifiers, unit rows one per identifier, the model each row
        # was made with), replaced whole so a ranking in another thread
        # never sees one without the others.
        self._vectors: Tuple[List[str], object, List[str]] = ([], None, [])
        # term_tree's result for the vocabulary document it was built from
        # (the cache swaps the document whole, so identity is the key).
        self._tree_cache: Tuple[Optional[Dict], List[Dict]] = (None, [])

    # --- the index ------------------------------------------------------

    def _fetch(self, key: str, etag: Optional[str]) -> Optional[Tuple[bytes, str]]:
        """The object's bytes and ETag, or None when the copy with `etag`
        is still current (304). Other errors propagate."""
        kw = {"Bucket": self._bucket, "Key": key}
        if etag:
            kw["IfNoneMatch"] = etag
        try:
            obj = self._client.get_object(**kw)
        except ClientError as e:
            if _not_modified(e):
                return None
            raise
        return obj["Body"].read(), obj.get("ETag") or ""

    def _load(self) -> None:
        self._load_index()
        self._load_vectors()
        self._loaded_at = self._clock()

    def _load_index(self) -> None:
        try:
            got = self._fetch(self._index_key, self._index_etag)
            if got is None:                       # unchanged: keep the rows in hand
                self.error = None
                return
            body, etag = got
            rows = [json.loads(line) for line in body.decode("utf-8").splitlines()
                    if line.strip()]
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            self.error = ("no index at %s yet (the promoter writes it after its "
                          "first promotion)" % self._index_key
                          if code in ("NoSuchKey", "404", "NotFound") else str(e))
            if self._rows is None:
                self._rows = []
        except Exception as e:
            self.error = str(e)
            if self._rows is None:
                self._rows = []
        else:
            self.error = None
            self._rows = sorted(rows, key=lambda r: r.get("identifier") or "")
            self._index_etag = etag

    def _load_vectors(self) -> None:
        """The embeddings file, into one unit-normalised matrix. Missing
        or unreadable means no ranking by meaning, nothing worse; unchanged
        means the matrix in hand."""
        read = self._read_vectors()
        if read is not None:
            self._vectors = read

    def _read_vectors(self) -> Optional[Tuple[List[str], object, List[str]]]:
        if np is None or pq is None:
            return [], None, []
        try:
            got = self._fetch(self._embed_key, self._embed_etag)
            if got is None:
                return None
            body, etag = got
            ids, vecs, models = [], [], []
            for r in pq.read_table(io.BytesIO(body)).to_pylist():
                if r.get("identifier") and r.get("embedding"):
                    ids.append(r["identifier"])
                    vecs.append(r["embedding"])
                    models.append(r.get("model") or "")
            self._embed_etag = etag
            if not ids:
                return [], None, []
            m = np.asarray(vecs, dtype=np.float32)
            norms = np.linalg.norm(m, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            return ids, m / norms, models
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code not in ("NoSuchKey", "404", "NotFound"):
                log.warning("embeddings unreadable at %s: %s", self._embed_key, e)
        except Exception as e:                   # ragged rows, bad parquet
            log.warning("embeddings unusable at %s: %s", self._embed_key, e)
        self._embed_etag = None
        return [], None, []

    def stale(self) -> bool:
        return (self._loaded_at is None or
                (self.refresh_seconds > 0 and
                 self._clock() - self._loaded_at >= self.refresh_seconds))

    def _maybe_load(self) -> None:
        if not self.stale():
            return
        with self._lock:
            if self.stale():
                self._load()

    def rows(self) -> List[Dict]:
        self._maybe_load()
        return list(self._rows or [])

    def built_at(self) -> Optional[str]:
        rows = self.rows()
        return rows[0].get("indexed_at") if rows else None

    def get(self, identifier: str) -> Optional[Dict]:
        for r in self.rows():
            if r.get("identifier") == identifier:
                return r
        return None

    def extent_files(self, identifier: str) -> List[Dict]:
        """[{member, bbox}] for the dataset's spatial files that gave a
        box, from the promoter's extents file. Empty unless the index
        row carries the dataset's own box: the promoter sets that only
        for the sensitivities it is allowed to locate, and this follows
        it rather than deciding again."""
        if extent_words((self.get(identifier) or {}).get("bbox")) is None:
            return []
        self._load_extents()
        return self._extents.get(identifier, [])

    def _load_extents(self) -> None:
        now = self._clock()
        if self._extents_at is not None and not (
                self.refresh_seconds > 0 and now - self._extents_at >= self.refresh_seconds):
            return
        self._extents_at = now
        try:
            got = self._fetch(self._extents_key, self._extents_etag)
            if got is None:                       # unchanged
                return
            body, etag = got
            found: Dict[str, List[Dict]] = {}
            for line in body.decode("utf-8").splitlines():
                if not line.strip():
                    continue
                entry = json.loads(line)
                files = [{"member": f["member"], "bbox": f["bbox"]}
                         for f in entry.get("files") or []
                         if isinstance(f, dict) and isinstance(f.get("member"), str)
                         and extent_words(f.get("bbox")) is not None]
                if entry.get("identifier") and files:
                    found[entry["identifier"]] = files
            self._extents, self._extents_etag = found, etag
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code not in ("NoSuchKey", "404", "NotFound"):
                log.warning("extents unreadable at %s: %s", self._extents_key, e)
            self._extents, self._extents_etag = {}, None
        except Exception as e:                    # a damaged line
            log.warning("extents unusable at %s: %s", self._extents_key, e)
            self._extents, self._extents_etag = {}, None

    def search(self, q: Optional[str] = None, strand=None, state=None,
               sensitivity=None, subject=None, project=None,
               limit: Optional[int] = None, place=None, filetype=None,
               domain=None) -> List[Dict]:
        """Case-insensitive substring match over the descriptive fields,
        and the filters. Each filter takes one value or several (`many`):
        a dataset passes a filter when it matches ANY of its values, and
        is listed when it passes EVERY filter in use.
        `subject` follows the vocabulary (`expand`: the term and every
        term under it, or a retired term's successors); `place` follows
        the places hierarchy (`expand_place`: the place, what contains it
        and what it contains); `filetype` is an extension, with or
        without its dot, that at least one of the dataset's files has;
        `domain` is any of the dataset's domains, not only its primary;
        the other filters are exact. Newest modified first."""
        needle = (q or "").strip().lower()
        strands, states = set(many(strand)), set(many(state))
        sensitivities, projects = set(many(sensitivity)), set(many(project))
        domains = set(many(domain))
        exts = {e.lstrip(".").lower() for e in many(filetype)}
        subjects, places = many(subject), many(place)
        wanted = ({s for one in subjects for s in self.expand(one)[0]}
                  if subjects else None)
        wanted_places = ({c for one in places for c in self.expand_place(one)[0]}
                         if places else None)
        out = []
        for r in self.rows():
            if strands and r.get("strand") not in strands:
                continue
            if states and r.get("state") not in states:
                continue
            if sensitivities and r.get("sensitivity") not in sensitivities:
                continue
            if projects and r.get("project") not in projects:
                continue
            if domains and not domains.intersection(
                    r.get("domains") or ([r["domain"]] if r.get("domain") else [])):
                continue
            if wanted is not None and not wanted.intersection(r.get("subject") or []):
                continue
            if wanted_places is not None and not wanted_places.intersection(
                    r.get("spatial") or []):
                continue
            # A row from an index written before the column existed has
            # no extensions and matches no file type.
            if exts and not exts.intersection(r.get("extensions") or []):
                continue
            if needle:
                hay = " ".join(str(r.get(f) or "") for f in SEARCH_FIELDS)
                hay += " " + " ".join(r.get("subject") or [])
                if needle not in hay.lower():
                    continue
            out.append(r)
        out.sort(key=lambda r: r.get("modified") or "", reverse=True)
        return out[:limit] if limit else out

    def _rows_of(self, sensitivities: Optional[Sequence[str]]) -> List[Dict]:
        rows = self.rows()
        if sensitivities is None:
            return rows
        return [r for r in rows if r.get("sensitivity") in sensitivities]

    def subjects(self, sensitivities: Optional[Sequence[str]] = None) -> List[str]:
        """Subject terms in use; with `sensitivities`, only on those rows."""
        seen = set()
        for r in self._rows_of(sensitivities):
            seen.update(r.get("subject") or [])
        return sorted(seen)

    def extensions(self) -> List[str]:
        """File extensions in use across the index, sorted, no dot."""
        seen = set()
        for r in self.rows():
            seen.update(r.get("extensions") or [])
        return sorted(seen)

    def projects(self, sensitivities: Optional[Sequence[str]] = None) -> List[str]:
        return sorted({r.get("project") for r in self._rows_of(sensitivities)
                       if r.get("project")})

    # --- the vocabulary's view of the subjects ------------------------------

    def expand(self, subject: str) -> Tuple[List[str], str]:
        """What a subject filter matches, from the vocabulary of the
        moment (authority.expand_subject): the term and every term under
        it, or a retired term's successors. Without a vocabulary, the
        term as typed."""
        if self._vocabulary is None:
            return [subject], "exact"
        return authority.expand_subject(self._vocabulary(), subject)

    def term_tree(self) -> List[Dict]:
        """Every current term of the vocabulary, in its order and with
        its depth, for the subject select: the whole tree is offered, a
        term nobody has used yet too, so the page and the dropdown agree
        about what exists. Terms in use that the vocabulary does not
        know follow, flat. Built once per vocabulary document. Without
        a vocabulary, or with a flat pre-r9 file, the terms in use at
        depth 0."""
        doc = self._vocabulary() if self._vocabulary is not None else None
        if not authority.is_authority(doc):
            return [_plain_term(s) for s in self.subjects()]
        cached_doc, cached = self._tree_cache
        if cached_doc is None or cached_doc is not doc:
            by_slug = authority.terms_by_slug(doc)
            cached = []
            for facet in authority.facet_order(doc):
                for slug, depth in authority.tree(doc, facet):
                    t = by_slug[slug]
                    cached.append({"facet": facet, "slug": slug, "depth": depth,
                                   "label": t.get("label") or slug,
                                   "scope": t.get("scope") or ""})
            self._tree_cache = (doc, cached)
        known = {o["slug"] for o in cached}
        unknown = [_plain_term(s) for s in self.subjects() if s not in known]
        return cached + unknown if unknown else cached

    # --- the places' view of spatial (r11 §4) --------------------------------

    def places_in_use(self, sensitivities: Optional[Sequence[str]] = None) -> List[str]:
        seen = set()
        for r in self._rows_of(sensitivities):
            seen.update(r.get("spatial") or [])
        return sorted(seen)

    def _places_doc(self) -> Optional[Dict]:
        return self._places() if self._places is not None else None

    def expand_place(self, code: str) -> Tuple[List[str], str]:
        """What a place filter matches (places.expand_place): the place,
        what contains it and what it contains. Without a places file,
        the code as typed."""
        return places_mod.expand_place(self._places_doc(), code)

    def place_options(self) -> List[Dict]:
        """Every place in the file, tree order with depth, for the place
        select: built once per places document, codes in use that the
        file does not know appended flat."""
        doc = self._places_doc()
        by_code = places_mod.places_by_code(doc)
        if not by_code:
            return [_plain_place(c) for c in self.places_in_use()]
        cached_doc, cached = self._place_cache
        if cached_doc is None or cached_doc is not doc:
            cached = [{"code": c, "depth": d, "label": by_code[c].get("label") or c,
                       "kind": by_code[c].get("kind") or ""}
                      for c, d in places_mod.tree(doc)]
            self._place_cache = (doc, cached)
        known = {o["code"] for o in cached}
        unknown = [_plain_place(c) for c in self.places_in_use() if c not in known]
        return cached + unknown if unknown else cached

    # --- ranking by meaning (finding-and-reuse.md §5) -----------------------

    def has_vectors(self) -> bool:
        self._maybe_load()
        return self._vectors[1] is not None

    def vectors_for(self, model: str) -> int:
        """How many vectors were made with `model` (the fingerprint the
        promoter keyed them to): the ones a question embedded by that
        model can be scored against."""
        self._maybe_load()
        return sum(1 for m in self._vectors[2] if m == model)

    def rank(self, vector: Sequence[float], within: Optional[Set[str]] = None,
             model: Optional[str] = None) -> List[Tuple[str, float]]:
        """Datasets with a vector, best match first, as (identifier,
        cosine). With `model`, only vectors made with that fingerprint
        take part: a vector from another model is never scored against
        the question, since the numbers would mean nothing. Empty when
        there are no vectors or the question's vector has another
        length."""
        self._maybe_load()
        vec_ids, matrix, models = self._vectors
        if matrix is None:
            return []
        q = np.asarray(list(vector), dtype=np.float32)
        if q.ndim != 1 or q.shape[0] != matrix.shape[1]:
            return []
        n = float(np.linalg.norm(q)) or 1.0
        scores = matrix @ (q / n)
        out = []
        for i in np.argsort(-scores):
            ident = vec_ids[int(i)]
            if model is not None and models[int(i)] != model:
                continue
            if within is None or ident in within:
                out.append((ident, float(scores[int(i)])))
        return out

    def rank_datasets(self, q: str, vector: Optional[Sequence[float]] = None,
                      model: Optional[str] = None, stems: Sequence[str] = (),
                      by_meaning: bool = False, limit: Optional[int] = None) -> List[Dict]:
        """Datasets for the search page, each row a copy of the index row
        plus `why` and `score`, in the order passages use: rows whose
        name or abstract contains the words as typed (`phrase`), then
        rows holding every stem (`words`), then the rest by the cosine
        of `vector` against their own (`meaning`), which needs a vector
        made with `model`. A row found by its words needs no vector and
        then has no score. By meaning alone, one list by score, so a
        row with no vector cannot be placed and is left out."""
        q_low = (q or "").lower()
        pats = [re.compile(r"\b" + re.escape(s), re.IGNORECASE) for s in stems]
        scores = dict(self.rank(vector, model=model)) if vector is not None else {}
        tier = {"phrase": 0, "words": 1, "meaning": 2}
        out = []
        for r in self.rows():
            text = (r.get("dataset") or "") + " " + (r.get("abstract") or "")
            if q_low and q_low in text.lower():
                why = "phrase"
            elif pats and all(pat.search(text) for pat in pats):
                why = "words"
            else:
                why = "meaning"
            score = scores.get(r["identifier"])
            if score is None and (why == "meaning" or by_meaning):
                continue
            out.append(dict(r, why=why, score=score))
        if by_meaning:
            out.sort(key=lambda r: -r["score"])
        else:
            out.sort(key=lambda r: (tier[r["why"]], -(r["score"] if r["score"] is not None else -2.0)))
        return out[:limit] if limit else out

    # --- live reads -----------------------------------------------------

    def record_key(self, identifier: str) -> str:
        return identifier + "/" + keys.record_filename(identifier.rsplit("/", 1)[1])

    def record_text(self, identifier: str) -> Optional[str]:
        try:
            obj = self._client.get_object(Bucket=self._bucket, Key=self.record_key(identifier))
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code in ("NoSuchKey", "404", "NotFound"):
                return None
            raise
        return obj["Body"].read().decode("utf-8")

    def record(self, identifier: str) -> Optional[Dict]:
        text = self.record_text(identifier)
        if text is None:
            return None
        try:
            return record.parse_record(text)
        except record.RecordParseError:
            return None

    @staticmethod
    def member_key(identifier: str, path: str) -> str:
        return identifier + "/" + path
