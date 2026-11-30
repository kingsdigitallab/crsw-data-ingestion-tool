# CRSW Deposit Tool — revision spec (r14): a deposit never changes a description

Status: **proposal, not agreed.** Built on 30 November 2026. It
supersedes r5 Q4 where that says what a merge takes from the new
deposit, r11 §"kept unless supplied", and the 1 October 2026 note
`docs/web-deposit/existing-datasets.md` where that says a re-deposit
inherits the record's values as defaults. Nothing here changes the
record schema, the key layout, the object labels, the routes or the
members-first-record-last rule.

## 1. Why

A deposit to a dataset that already exists is merged into it. Until now
the merge took the description from the new deposit. Through the web
form that changed descriptions by accident:

- A blank licence box is sent as the default for the sensitivity. Adding
  one file to a green dataset recorded as non-commercial rewrote its
  licence as CC-BY-4.0.
- Abstract, subjects, domain, creator, source and steward were replaced
  by whatever the form held. "Use its details" filled them from the
  record only if pressed.

The command-line tool already copied licence, creator and source from
the stored record, with the reason "a metadata edit is a deliberate act,
not a toll on every deposit". That rule was in one caller only.

## 2. The rule

**A deposit to a dataset that exists adds files. It never changes the
dataset's description.**

When a deposit is merged into an existing record:

| Part of the record | What happens |
|---|---|
| abstract, subject, domain, steward, license, creator, source_type, source_detail | the stored value stands |
| provider, spatial, spatial_note, notes, language, ethics_ref | the stored value stands |
| a field the stored record does not have | stays empty; a deposit does not fill it |
| vocabulary_version, category_history | the stored ones; they belong to the stored subjects |
| version | the stored one, unless the deposit's is higher |
| files | added and updated, never removed (r5, unchanged) |
| coverage dates | may widen, never narrow (r5, unchanged) |
| depositors | the depositor is appended (r5, unchanged) |
| derived_from, provenance activities | r8 §3, unchanged: they describe how the new files were made |
| dataset_uuid, created | kept (r5, unchanged) |

A dataset's first deposit is described by that deposit, as before. The
default licence applies only then.

The rule is one function, `deposit_logic.stored_description`, applied
inside `deposit_logic.assemble_record` whenever it is given an existing
record. The fields are named once, in `deposit_logic.DESCRIPTION_FIELDS`.
The promoter and the command-line tool both write a merged record
through `assemble_record`, so both follow it with no code of their own,
and it holds whatever a form sent and whether or not the web service
could see the destination.

## 3. How a description is changed

By KDL, with a change file: `python -m promoter recategorise --changes
FILE` (r9, r11). Old value, new value and reason go into the record's
`category_history` and the audit trail. Researchers ask their strand
leader or KDL.

## 4. What each route does

- **Promoter.** No change to its code. A staged record still carries
  what the form sent; the merge does not use it.
- **Web form.** Unchanged in this revision. Showing the stored
  description read-only is form work that follows separately.
- **Command-line tool.** Its questions are unchanged (decision of 30
  November 2026: the command line is the backup route). On an existing
  dataset it still offers subjects and "Update the abstract?", and what
  is typed there is not used. It says so before asking: "Its description
  stays as it is; only version and coverage can change."
- **`crsw_web.bulk`.** A prepared record staged over an existing dataset
  adds files only. A changed description for a `centre` dataset goes
  through a change file, as the readable (CD)ISaW abstracts did.

## 5. Known edge: stored subjects that are out of date

If the vocabulary has changed and a stored record still carries a
retired or renamed term, a deposit to that dataset no longer brings
fresh subjects with it. The merged record fails validation and the
deposit stays in staging (`promotion_failed`, "assembled record
invalid"). The promoter's replay of vocabulary changes, at the end of
every run, brings the stored record up to date, and the next run
promotes the deposit. The command-line tool refuses the same deposit
with the unknown-subject message until the replay has run.

## 6. Not in this revision

Decided on 26 November 2026 and deferred until after code review:
enforcing the rules for raw and final data, releases with generated
names, "Edit details" for depositors, the promoter skipping identical
files, and a check that bucket versioning is on. Until then bucket
versioning is the only protection for a replaced raw or final file, and
nothing should be set to expire earlier copies.

## 7. Checking for earlier damage

```
python -m promoter audit --since 2026-10-01 --action record_written
```

Lines with `merged_with_existing: true` are the deposits that were
merged under the old rule. Compare each dataset's licence and abstract
with what was intended.
