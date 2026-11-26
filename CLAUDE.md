# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

One repository, two deposit routes into CRSW's shared object storage (Ceph, S3-compatible, hosted by KCL eResearch), sharing one conventions package:

- `crsw_deposit/` — the conventions: key construction, dataset record, manifest, object labels, vocabulary (`vocab.py` fetch chain, `authority.py` the term authority file's rules, `vocab_cli.py` the `crsw-vocab` command), noise rules. **Stdlib-only, Python 3.8+.** Both routes import it; nothing convention-shaped may live anywhere else.
- `deposit.py` + `transfer.py` — the command-line tool (rclone-based). Built and working. Researchers run it from a checkout with no install.
- `crsw_web/` — the browser-based deposit service (FastAPI, boto3, Python 3.12) for researchers who cannot use the KCL VPN. Proof of concept in progress; see `docs/web-deposit/plan.md` for phases and checkpoints.
- `crsw_web/` read role (off unless `CRSW_READ_S3_*` are set): `catalogue.py` reads the promoter's index through `s3.ReadOnly` (get/head/list only, never widen it), `access.py` is the one amber rule, routes `/datasets` (projects first: `catalogue.group_projects` folds the rows in order of first appearance, `page_of` pages them, `page`/`per` ∈ 10/25/50 with `per` remembered in the `crsw_per` cookie; `/datasets.json` is unpaged because the form's pickers need every row), `/datasets.json`, `/datasets/{identifier}`, `/datasets/{identifier}/record`. Filters `subject` and `place` expand their hierarchies at query time (`authority.expand_subject`, `places.expand_place`), never at index time. Filter `filetype` is an extension matched against the index's `extensions` column (`promoter/index.py`; hidden while an older index has none). On the find page a dataset name held at several states is shown once (`catalogue.fold_datasets`; display only, each state is still its own record). The download route sends a file for display only with `inline=1` and an extension in `app.INLINE_TYPES` (the dataset page's "View": the images of `INLINE_IMAGE_TYPES` in place, a PDF in a new tab; never SVG); everything else stays an attachment. `/preview/{identifier}/files/{member}` shows the top of a text file or a `.csv`/`.tsv` (`crsw_web/preview.py`: which extensions, `PREVIEW_BYTES` = the first 64 KB and no more, 200 lines or 50 rows) as escaped HTML after the download's own checks (`entry_or_refuse`); `static/dataset.js` fetches it with `fragment=1` when "View" is opened and the link works without script. Nothing from a file is ever served as HTML of its own. The upload handlers never touch the read client.
- LLM platform (off unless `*_LLM_BASE_URL` and `*_LLM_API_KEY` are set): `crsw_web/llm.py` is the only HTTP client to it (embed, rerank, explain, OCR; `PlatformError` on any failure, callers degrade; the question-to-filter step on the find page was retired 22 Oct 2026, `docs/ask-and-search-handoff.md`, so the chat model is asked on the web only on a "Why this?" click). `promoter/embed.py` writes `index/embeddings.parquet` (half precision, cut to `PROMOTER_LLM_EMBED_DIMS`); `Catalogue.rank_datasets` reads it for the `/search` page, "Search by meaning or content", which ranks dataset descriptions and passages as two groups with the same three tiers (words as typed, every stem, meaning), one embed call for both, the weak band per group; `/search` is on with the embed model (`Settings.search_enabled`), the passages group with `CRSW_PASSAGES` on top. **Every function has a switch** (blank model name = off) and **every sensitivity is opt-in** (`*_LLM_SENSITIVITIES`, green by default): keep both when adding anything that talks to the platform, and file contents go only through `promoter/passages.py` (§7), behind `PROMOTER_PASSAGES`, the sensitivity list, `PROMOTER_PASSAGES_EXCLUDE` and the caps; rows with `position == NO_TEXT` carry no vector and readers skip them; a PDF with no text layer has its first `PROMOTER_OCR_PAGES` pages read as images through the vision-capable chat alias only when `PROMOTER_LLM_OCR_MODEL` names one (no OCR engine on the VM). `crsw_web/passages.py` is the VM's DuckDB copy (`CRSW_PASSAGES`, `CRSW_PASSAGES_PATH` on the `passages` volume; no DuckDB extensions, deliberately) and `/search` shows a passage only if `access.may_download` would serve its file. Off is not a failure: no notice, no log noise.
- `promoter/` — moves checked deposits from `staging/` to their dataset prefix, and (`recategorise`) rewrites records in place when categories change. Runs on the internal VM only, with the real key, from the same image (`docker compose --profile internal run --rm promoter`, or `python -m promoter run` locally with `.env.promoter`). Never in the web container.

Specs: `docs/specs/DEPOSIT_TOOL_SPEC.md` is the original brief; `_R2`…`_R13` each **supersede it where they speak** (r8 provenance, r9 categories after deposit, r13 file types not taken; still marked "proposal" pending agreement). The vocabulary itself lives in the public repo `kingsdigitallab/crsw-vocabulary`; `docs/vocabulary-repo/` is the starter kit that seeded it. `docs/web-deposit/` holds the web service plan, proposal and Phase 0 orientation note. Read the relevant ones before changing behaviour.

## Commands

```
python -m unittest                      # all tests, stdlib only, from repo root
python -m unittest tests.test_keys      # one module
python -m unittest tests.test_keys.TestBuildKey.test_happy_path
python -m pytest                        # same tests plus web tests; needs pip install -e ".[dev]"
pip install -e ".[web,dev]"             # service + test deps into a venv (never required for the CLI)
python deposit.py FILE_OR_FOLDER [...] --strand rs2 --project csac --dataset x --state 2_final --sensitivity green --domain quant --dry-run
python deposit.py FILE [...] --provenance prov.json   # r8: activities and derived_from from a file; skips the origin questions
docker compose -f deploy/compose.yaml up --build   # web service + nginx sidecar, reads .env
python -m promoter run --dry-run                   # check staged deposits; drop --dry-run to promote
python -m crsw_web.bulk --record dataset.x.json --root DIR [--user K] [--copy-from PREFIX] [--dry-run]   # r12: stage a prepared dataset (record + files) as a complete deposit; the only way into `centre`
python -m promoter recategorise --dry-run [--changes FILE] [--dataset ID]   # r9: bring records up to the vocabulary; r11: a change's `set` writes descriptive fields in place
python -m promoter audit [--since DATE] [--dataset ID] [--user K] [--action A] [--json]   # the trail, read back from the bucket
python -m promoter datasets [--strand rsN] [--json]                          # every record in place
python -m promoter remove --dataset ID [--confirm ID] [--reason TEXT]        # r10: the plan, or with --confirm every version under the prefix gone and the derived layers rebuilt; --staging DEPOSIT_ID for an abandoned deposit, or (r12) a finished one the checks refuse for its own content (`remove.CONTENT_REFUSALS`; never for authorisation, caps or the vocabulary fetched)
pandoc docs/how-to-deposit.md -o docs/how-to-deposit.docx --reference-doc docs/style/kdl-reference.docx   # rebuild the researcher guide's Word copy after editing the Markdown
python -m promoter index [--embed]                                           # rebuild index/datasets.{jsonl,parquet} (+ embeddings.parquet via the LLM platform); run/recategorise do it after a change
python -m promoter passages [--dataset ID | --strand rsN]                    # passages of text-bearing files under index/passages/ (PROMOTER_PASSAGES=1); run does it for what it promoted
python -m crsw_deposit.vocab_cli --file vocab.json validate|tree|add|rename|merge|split|retire|move|describe   # crsw-vocab; describe = scope note or other spellings, no change entry
```

`--dry-run` with full flags is the support reproduction path and the CLI parity check; keep it working and keep its output stable.

## Hard constraints

- **`crsw_deposit/` is stdlib-only, Python 3.8 floor, PyInstaller-compatible.** No `dict | dict`, no runtime `list[str]`, no `str.removeprefix`, no dynamic imports. `vocab.json` and `places.json` are package data; `bundled_vocab_path()` and `places.bundled_places_path()` keep their `sys._MEIPASS` fallback.
- **`crsw_web/` and `promoter/` may use Python 3.12, FastAPI, boto3.** They run on a centrally managed VM. They must never re-implement anything in `crsw_deposit/`.
- **Cross-platform.** `pathlib` for local paths, but object keys always use `/`. Never let `os.sep` leak into a key or a manifest path.
- **No secrets in the repo.** CLI credentials live in rclone's config. Service credentials come from `.env` (gitignored) or a mounted file at run time; never in images, compose files or source. `scripts/check-no-secrets.sh` must pass.
- **Logs hold no personal data, and `/privacy` is the notice** (data-protection audit, 9 Nov 2026). The access line is nginx's `crsw` format only (no query string, no file name, no address or user agent; uvicorn runs `--no-access-log`; `tests/test_deploy_privacy.py` guards both). Anything that newly stores, logs or sends user-typed content or an identifier says so in its plan and changes `crsw_web/templates/privacy.html` and `docs/how-to-deposit.md` in the same commit.
- **Every convention has one implementation.** If the CLI and the service disagree about a key, label, record field or byte, the fix goes in `crsw_deposit/`, not in either caller.

## Storage conventions (deliberate decisions, do not "fix" them)

- Key layout `{strand}/{project}/{sensitivity}/{state}/{dataset}/{member}` (r6 §1). `member` may contain `/` (r7 §1). `keys.build_key` is the only place keys are built and validates every part.
- r12: strand `centre` is Centre-curated (first the (CD)ISaW corpus, `centre/cdisaw/...`). `keys.STRANDS` includes it so search, the promoter and the schema accept it; the form and the CLI offer `keys.DEPOSIT_STRANDS` (rs1–rs4) only, and it is written only through `crsw_web.bulk`. `access.may_download` lets a record's depositors download their own amber.
- The dataset record is `{prefix}/dataset.<dataset>.json`: description **and** `files` manifest in one document (r5 dropped per-file sidecars). Schema 0.7 in `dataset.schema.json` is the CI contract (0.5 and 0.6 are read and upgraded by `record.upgrade_record`, two steps in one call, never written); runtime validation is hand-rolled in `record.validate_record`. Dublin Core spellings: `subject`, `license`, `temporal: {start, end}`. r11: `domain` is a list, primary first (the primary sets the steward; the index's `domain` column stays the primary, `domains` the list); `provider` is a list of slugs from the vocabulary's `providers` block; `spatial` is a list of place codes (`m49:NNN`, `iso:XX`) from `places.json`, with `spatial_note` for what codes cannot say. Both lists are checked when in hand and warned about when not, so an old cache never blocks a deposit. A re-deposit keeps `provider`/`spatial`/`spatial_note`/`notes`/`language`/`ethics_ref` unless it supplies them (`deposit_logic.KEPT_UNLESS_SUPPLIED`).
- **Members first, record last** (r5 Q4). The record's presence marks a complete deposit. Deposits are additive: re-runs skip unchanged members (`record.unchanged_paths`), rewrite the record, never remove a manifest member.
- **Four object labels on every upload** (`x-amz-meta-` dataset-uuid / checksum-sha256 / sensitivity / depositor), including the record itself. Names come from `crsw_deposit.labels`; each transport adds the `x-amz-meta-` prefix its own way.
- **Record bytes are LF-only** so the record's checksum label is platform-independent (r7 §4). `deposit_logic.record_bytes` is the one serialiser.
- **Verification compares sizes, never SHA-256 against ETag** (multipart ETags are hash-of-hashes).
- `sensitivity=red` is refused outright (TRE, not shared storage). Unknown subject terms are refused. Filenames are preserved exactly; corrections are offered, never applied silently. `dataset.*.json` is reserved at every path segment.
- Abstract guidance is 50 words, warn-then-confirm, deliberately soft for the testing phase; the schema carries no length constraint.
- Domains come from the vocabulary; `keys.DOMAINS` is only a stale-cache fallback. Vocabulary chain: fetch → cache → bundled; a fetched file must pass `authority.validate_authority` before it is trusted. Places (`crsw_deposit/places.py`) use the same chain for `places.json`, generated in the vocabulary repo from the UNSD M49 CSV by `docs/vocabulary-repo/scripts/make_places.py` (never edited by hand); the CLI never loads it, the web service and promoter do.
- **The store changes only through the promoter** (r10): deposits arrive by `run`, categories change by `recategorise` (r9), datasets leave by `remove` (every object version under the prefix, members first and the record last, `dataset_removed` on the trail, index/embeddings/passages rebuilt; the plan unless `--confirm` repeats every identifier; no wildcards; `promoter/remove.py`). Nobody deletes under a strand prefix by hand. Categories: the vocabulary is a term authority file (every term ever approved, status, successors, optional `broader` parent, append-only `changes`); `authority.map_subjects` replays its changes over a subject list (rename/merge substitute, split gives every successor as `split_review`, retire drops). A record's history of such changes is its own `category_history`; there is no central register. Nothing in this repo writes to the vocabulary repo.
- OS noise (`.DS_Store`, `Thumbs.db`, `._*`, `.git/`, …) is excluded by default and always counted, never silently. `crsw_deposit.noise` holds the rules for both routes.
- r13: programs, installers, system scripts, shortcuts and macro-enabled Office files are refused, by name and by opening bytes (`crsw_deposit.filetypes`: `refused_name`, `refused_content`); analysis code (`.py`, `.R`, `.ipynb`, `.js` …) is allowed on purpose; archives are allowed, never opened, and flagged "contents not checked". The rule is called only where a file **enters** (`deposit.py` before preflight, the web PUT and `upload.stream_to_s3`'s `head_check`, `bulk.stage_dataset`, `promoter.checks` over the staged deposit's own members). **Never put it in `record.validate_record`, the schema or `keys.build_key`**: those run over records already in the store (merge, recategorise, replay), and a program from before the rule must not block them.
- New project or dataset creation triggers the restricted-access guard (r6 §8); "yes" aborts because the restriction must exist before the first deposit.

### CLI-specific

- `rclone copyto`, never `copy`; always `--ignore-times` (a skipped upload means stale labels). Confirmed against rclone v1.74.1.
- Remote/bucket: flag → `config.json` → default. `--remote`/`--bucket` that differ from saved values get one offer to persist (`deposit.offer_to_save_settings`), never under `--dry-run` or on a non-tty. `save_config` is the only writer.
- Preflight failures each need a specific, actionable message (spec §8): VPN-off names the KCL VPN, missing rclone gives the download URL. If the output mentions sockets, TLS or S3 error codes, it is not finished.
- All colour goes through `deposit.style()`; `NO_COLOR`/`FORCE_COLOR`/non-tty honoured.
- `deposit.py` is the only file allowed to talk to the user.

## Web deposit service: fixed decisions (do not relitigate)

- **Streaming only.** Browser → service → Ceph via S3 multipart upload. Never buffer to disk or fully into memory. No volumes or tmpfs. nginx sets `proxy_request_buffering off` and `client_max_body_size` to the agreed cap.
- **Staging-only key.** The service's Ceph credential writes only under `staging/`. It never gets a key that can touch the strand prefixes. (Local dev uses a personal key as a stand-in until eResearch provision one.)
- **Staging keys** are `staging/<user>/<deposit-id>/<final-prefix>/<member>`, so promotion is a prefix strip and the record is byte-identical before and after.
- **Separate promoter** inside the KCL network with the real key. Automated: every complete deposit whose checks all pass is promoted; anything amiss is reported and left in staging (decision of 18 Sept 2026, replacing the plan's "human approval by default"). `--dry-run` reviews without moving. Every action is a JSON line in the log, and each run's lines are also written as one object under `PROMOTER_AUDIT_PREFIX` (`audit/promoter/YYYY/MM/DD/<run-id>.jsonl`) before exit, the durable audit trail; `promoter audit` and `promoter datasets` read the bucket back. After promotion `run` also replays the vocabulary's own changes over records in place when the vocabulary fetched from its repository (never the cache or bundled copy) has moved since `index/vocabulary-applied.json` (version and change count; a record it refuses holds the marker back and every run retries); a change file stays a command a person runs. After a real run that changed a record it also rewrites the index under `PROMOTER_INDEX_PREFIX` (`index/datasets.jsonl` + `.parquet`, one row per record in place; `promoter/index.py`; `promoter index` rebuilds it), which the service's Find data page, the form's picker and cdisaw-parquet read. A deposit's `derived_from` references to other datasets get the parent's uuid and version filled in before promotion (`promoter/resolve.py`, r8 §4). Checks: record parses and validates, manifest matches objects (sizes), SHA-256 re-hashed, all four labels, size limits, member paths, depositor authorised for the strand (`PROMOTER_AUTHORISED`), destination record sane. Members first, record last, verify, then delete markers in staging (control object last).
- **Existing destination record: merge with a warning.** Same rules as a CLI re-deposit via `deposit_logic.assemble_record(meta, existing, …)`: keep `dataset_uuid` and `created`, union the manifest, append the depositor, widen coverage. Copied objects are re-labelled with the kept UUID. A destination record that cannot be parsed or whose identifier does not match its location blocks promotion.
- **Auth is a seam, and sign-in is not ours.** The KCL reverse proxy in front of the VM does KCL sign-in, allowed-groups, optional KCL-network restriction, WAF and TLS. `crsw_web.auth` is the only place identity is resolved: `placeholder` mode for local dev, `proxy` mode in production reads the user from the proxy's header (`CRSW_PROXY_USER_HEADER`, discovered on first deploy via the one-time `/auth/headers` diagnostic; `x-webauth-user` since October 2026, with `x-webauth-name` shown on pages only) and only trusts it from `CRSW_TRUSTED_PROXY_CIDRS` (nginx allow/deny plus an app-side peer check). Do not add OIDC to the app. The depositor field holds the KCL username so both routes agree.
- **Limits live in the app and nginx.** Per-user staging quota (`CRSW_USER_QUOTA_BYTES`, computed by listing `staging/<user>/`), open-deposit cap, member cap, body cap; nginx rate-limits create/finalise and caps concurrent uploads per source. Behind the proxy "source" is a load balancer, so the quota is the real per-user limit.
- **Ceph specifics everywhere.** Endpoint `rgw.ceph.er.kcl.ac.uk`, path-style addressing on every client.
- **Containerised from Phase 1.** One compose file: `deposit-web` + nginx sidecar, promoter added in Phase 4. Deploy from the image, not a checkout. Docker by default; Podman if eResearch prefer.
- **Config by environment.** Same image for KCL-only and pilot phases. See `.env.example`.
- **Local end-to-end first.** Phase 2 and 3 checkpoints run on the developer's laptop over the VPN against `crsw/staging/` (`staging/_test/` until 19 October 2026; both VMs and the promoter use `staging` since). VM deployment waits for OpenStack access.

### API shape (Phase 2)

1. `POST /deposits` — metadata in, validated with `crsw_deposit`, prefix built, deposit id returned.
2. `PUT /deposits/{id}/files/{member}` — **raw request body, not multipart form**. Streamed to staging with the four labels. Returns size and checksum as stored.
3. `POST /deposits/{id}/finalise` — writes the record last via `deposit_logic.assemble_record` and `record_bytes`.

### Phases and checkpoints

`docs/web-deposit/plan.md` defines Phases 0–6. **Stop at each checkpoint and wait for review.** Phase 0 is done (`docs/web-deposit/phase-0-orientation.md`). Where the plan's wording is stale against the tool (it predates r5: no `.meta.json` sidecar, no bare `raw/` prefixes, rclone not required), follow the tool and say so.

### Out of scope for the PoC

Presigned URLs, resumable uploads, catalogue integration, anything touching `interim/`, and data egress. (Existing-record defaults in the form were out of scope while the staging key was the only credential; since v0.10.0 the read role supplies them: `GET /deposits/lookup`, `deposit_logic.defaults_from_record`, and `confirm_existing` on create.)

### Deferred: data egress

The same VPN problem blocks Nottingham researchers from downloading. Not in the PoC, but keep `crsw_web.auth` and credential handling structured so a separate read-scoped key and a per-prefix authorisation check can be added without touching the upload handlers. Record in the Phase 6 decision record.
