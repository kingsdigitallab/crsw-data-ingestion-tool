---
title: "Depositing and finding data: a one-page guide"
subtitle: "CRSW shared data store"
date: "September 2026"
---

## What this is

A web page where you put a dataset into the Centre's shared store and describe it once, and where you can find and download what colleagues have put there. There is nothing to install and you do not need the KCL VPN. Sign in with your usual KCL account at the address your data steward gave you.

## Before you start, have ready

- Which research strand (RS1 to RS4) and which project the dataset belongs to.
- A short name for the dataset, in lowercase with hyphens, such as `csac-clean-2025`.
- Whether the data may be shared openly (green) or is for the Centre only (amber). Material that identifies people (red) never goes here; talk to your steward about the secure environment instead.
- The years the data covers, one or two subjects from the list, and a paragraph of about fifty words saying what the data is and how it was collected.
- The files, or the folder that holds them. Filenames are kept exactly as they are.
- Data, documents and analysis code (`.py`, `.R`, `.do`, notebooks and the like) are welcome. Programs, installers, system scripts (`.bat`, `.sh`, `.ps1`), shortcuts and Office files with macros (`.docm`, `.xlsm`) are not accepted (a program or shell script is recognised even under another name): the form marks them **not accepted** and deposits the rest. Save a macro file as `.docx` or `.xlsx` first. Zip files and other archives are accepted, but nobody checks what is inside them, so make sure they hold no programs.

## Depositing, step by step

1. Sign in and fill in section 1, **Describe the dataset**. Each box has a note under it saying what goes there. Under Subjects, **what this covers** beneath a term opens its definition, so you can check a term before ticking it. If the data comes from an outside provider (ACLED, the Traffik Analysis Hub and so on), type its name under **Provider** and pick it; it appears as a tag, and the licence, and for data as received the creator, are filled from the provider's entry, which you can edit. If the provider is not listed, name it in **Provider not listed?** and it is kept in the notes until a steward adds it to the list. Under **Spatial coverage**, below the years, type a country or region and pick it from the list; it appears as a tag you can remove with its ×. A region stands for every country inside it, so choose the broadest that fits. The slip on the right shows where the files will land as you type. When you choose the strand, a line says how many projects and datasets it already holds; click in **Project** or **Dataset** to pick one from the list, or type a new name. A note under the dataset name then tells you what will happen. If the dataset already exists, your files will be added to it and **its description stays as it is**: the form shows the stored description greyed out. You can still raise the version, widen the coverage dates, and say under **Derivation** how the new files were made (tick **Add my files to this dataset** to go on). If a stored subject or domain is no longer on the list, that one box is left open for you to choose the nearest; the stored description still stands. To have a description changed, ask your strand leader or KDL. If one of your files has the same name as a stored one, the note says so before you upload: the new file replaces the stored copy if its contents differ, and for raw (`0_raw`) and released (`2_final`) data it warns you, because those files are not meant to be replaced; a new file name or a new dataset name is usually the better choice. If the name is new, the note says the dataset will be created, with a warning if it is close to an existing name.
2. If the dataset was made from other data, open **Derivation** and say so: use **Find a dataset in the store** to pick something already deposited, or type a web address. If a script or notebook produced it, name it there too. Otherwise skip this.
3. In section 2, **Choose the files**, pick files or a whole folder. Hidden system files are set aside for you.
4. In section 3, press **Deposit files**. Each file uploads in turn, then the description is saved. When the page says **Deposited**, you are done. The **View the deposit summary** link there shows the deposit id; keep it in case you need help.

**Example.** A researcher in RS2 has a cleaned extract of the CSAC database that anyone may use. They choose strand `rs2`, sensitivity green, project `csac`, dataset `csac-clean-2025`, state `2_final` ("released, citable"), years 1989 to 2025, subject "armed conflict", and write a paragraph on what the extract holds. Under Derivation they pick the original CSAC dataset from the store. They add `csac-clean-2025.csv` and a `readme.txt`, press Deposit files, and see Deposited a minute later.

## What happens next

Your deposit lands in a holding area first. Within about five minutes an automatic check confirms every file arrived intact and moves the dataset into place, where it appears under **Find data**. To add or update files later, use the same form and choose the same dataset: the form says how many files the dataset holds and asks you to confirm. A file with the same name replaces the stored copy (the earlier copy is kept by the storage, so nothing is lost); every other file stays as it was. Nothing already deposited is ever removed. During the upload each file is marked **added**, **updated** or **unchanged**, and the Deposited message says how many were added, replaced or unchanged.

## Finding and downloading

Choose **Find data** in the top bar. Datasets are listed under their projects, newest first: click a project to see what is in it, with each dataset's state, files and size. A dataset held at more than one state, raw and interim for example, is listed once, with each state as its own link. Ten projects fit on a page; **Show 25** or **50** at the foot of the list changes that, and the page remembers your choice. Search by a word from the name or description, or filter by strand, subject, place, file type or whether the data is green or amber; the projects that match open by themselves. Where **Search by meaning or content** appears in the top bar, you can also search by what a dataset is about or what its documents say: type a phrase or a question in your own words and you get, first, the datasets whose descriptions come closest, then the passages from inside their documents that come closest, each with its dataset, its file and, for PDFs, its page. In each the sentence nearest to your question is marked and your own words are in bold, and "Why this?" asks for one sentence on the connection. Your words, the descriptions and those passages are read by KCL's own AI service. You only ever see passages from files you would be allowed to download, and a dataset whose description has not yet been read that way is still found on Find data by its words. Open a dataset to read its description, see what it was made from and what has been made from it, and download any file. Many files can be looked at before you download them: choose **View** beside the file. A picture (JPEG, PNG, GIF or WebP) opens on the page. A text file, and code or GeoJSON, shows its first lines; a table (`.csv` or `.tsv`) shows its first 50 rows. This is a look at the top of the file, not the whole of it, so download the file to work with it. A PDF opens in a new tab. Where a dataset holds map data (a shapefile, GeoPackage, GeoJSON, KML or GeoTIFF, for example), its page may also show an **Extent**: the latitudes and longitudes the files cover, worked out from the files themselves. Under **Where the files are** each of those files is listed with its own area, and **Show map** draws them as boxes on a map; click a box to see which file it is. A large download that is interrupted can be resumed. Archives are stored as they were deposited and are marked **contents not checked**; open them with the care you would give any file from a colleague. Amber data is listed for everyone; whether you can download it depends on the Centre's rule, and the page tells you who to ask.

## What is recorded about you

**Privacy**, at the top of every page, says the same as this section.

- **Signing in.** KCL sign-in tells the service your KCL username (your k-number) and your name. Your name is shown only to you and is never stored; your email address is not read.
- **Depositing.** Your k-number is recorded as the depositor on every dataset you deposit, in its record and on each of its files, and other signed-in members see it on Find data and on the dataset's page. It stays as long as the dataset is held. What you type into the form becomes part of the record, which members can read.
- **The trail.** The automatic check keeps a trail of each deposit, change and removal (who, which dataset, which files), kept for the life of the CRSW project and then reviewed by the Centre.
- **Searching.** Your words go to KCL's own AI service to rank the results; the service does not keep them.
- **Logs.** The service's logs record the time, the page asked for and whether it worked, never your search words, file names or network address, and they are overwritten as they fill. KCL's sign-in service keeps its own logs under KCL's policies.
- **Maps.** A dataset's map is drawn only when you choose **Show map**. Its background comes from OpenFreeMap, a map service outside KCL, which then receives your network address and the area you look at, as any website you visit does. It is not told who you are or which dataset you are looking at. If you do not press the button, nothing is sent.
- **Cookies.** One, which remembers how many projects to show on a page.
- **The command-line tool.** If you deposit with `deposit.py` instead, it keeps a log of your own deposits (`deposits.log`) on your own computer.

**Questions, corrections or removal.** Ask your strand leader, the lead of the research strand you work in (RS1 to RS4). They can tell you what the service holds about you and who can see it, have a dataset's description corrected, or have a dataset you deposited removed. They pass the request to the Centre, which makes the change through the automatic check, never by hand, so the trail records it too.

## If something goes wrong

The form points at the box that needs changing and says why. If a deposit has not appeared under Find data after ten minutes, contact your data steward and quote the deposit id from the deposit summary page.
