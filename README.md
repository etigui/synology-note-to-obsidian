# Synology Note Station to Obsidian

A Python script (`nsx_converter.py`) that converts Synology Note Station `.nsx` exports into Markdown files ready to import into Obsidian, preserving notebook structure, note timestamps, checkbox states and embedded images. No running Synology NAS is required.

## Requirements

- Python 3.8 or later
- `markdownify` and `beautifulsoup4`
- A Note Station export (`.nsx`), or its extracted directory. Individual encrypted notes cannot be converted.

```bash
python -m venv .venv
source .venv/bin/activate
pip install markdownify beautifulsoup4
```

## Usage

```bash
python nsx_converter.py notes.nsx
python nsx_converter.py notes.nsx --output obsidian-export
```

An extracted export directory is also supported:

```bash
python nsx_converter.py ./extracted-notes -o obsidian-export
```

The output directory must not already exist, to prevent accidental overwrites.

## How it works

The script reads `config.json` to identify notes and notebooks and converts the HTML content of each unencrypted note to Markdown. It uses each note's `parent_id` to restore its original notebook.

| Note Station | Obsidian export |
| --- | --- |
| Stack | Parent folder |
| Notebook title | Folder name |
| Unnamed notebook | `default/` |
| Note title | Markdown filename (`Title.md`) |
| HTML content | Markdown content |
| Unchecked checkbox | `- [ ] Task` |
| Checked checkbox | `- [x] Task` |
| Embedded image | Markdown image linked to the notebook's `_Attachments/` folder |
| Creation date | YAML `created` property |
| Modification date | YAML `modified` property and file modification time |
| Deleted note | `_Trash/` with its original folder structure |
| Note with no recognized notebook | `_Unfiled/` |

Invalid filename characters are replaced with underscores. Duplicate filenames and notebook names receive a numeric suffix, such as `Title (2).md` or `default (2)/`. Notes without a title become `Untitled`.

The original title is represented by the filename rather than a redundant YAML property. Dates are stored in UTC and are not automatically updated by Obsidian.

### Checkboxes

Note Station's HTML checkboxes are converted into native Markdown task lists, preserving their checked or unchecked state and associated text.

```markdown
- [ ] Pending task
- [x] Completed task
```

Tasks can then be checked and unchecked directly in Obsidian.

### Embedded images

The converter matches the image's HTML `ref` attribute to the note's attachment metadata, then looks for the source file using its MD5 identifier (for example, `file_<md5>`) or attachment filename.

When available, the MD5 checksum is verified before the image is copied. Its extension is restored from the image format or the original filename. The copy is stored in the note's own notebook under `_Attachments/`, using a content-based name. This folder is created only when an image is successfully recovered. Repeated references within a notebook reuse a single file; the same image in different notebooks is copied separately so each notebook remains self-contained.

The original HTML placeholder is replaced in place with a standard Markdown image link, relative to the note's folder:

```markdown
![](_Attachments/file_37b9574a5f2f6a9ccb129b14001e5f63.jpg)
```

Images are displayed directly in Obsidian. Notes inside stacks, `default/`, `_Unfiled/` and `_Trash/` follow the same rule: their images live in an `_Attachments/` folder alongside the Markdown files. Copy the entire `Synology/` folder when importing, including each notebook's attachments.

Missing, ambiguous, unreferenced or unsupported attachments are reported in the note's `attachments` list and flagged for review using `attachment_review`. The original attachment files are also retained in `_recovery/extra/`.

### Deleted notes

The script uses the Note Station `recycle` property to determine whether a note has been deleted. Notes marked as recycled are converted into `Synology/_Trash/`, retaining their original notebook and stack structure when available.

Identifiers starting with `1030_` are not necessarily deleted notes and can also identify notebooks. A numeric prefix alone is therefore not used to classify notes listed in `config.json`.

The converter also looks for unlisted, numerically prefixed files with note metadata. A valid `recycle` flag takes precedence; if the flag is missing or unrecognized, these recovered notes are placed in `_Trash/`. Listed notes with an unknown recycle state remain in their original notebook (or `_Unfiled/` when the notebook cannot be resolved).

The conversion report includes `trash`, `trash_reason` and `discovered_unlisted` to help review these decisions.

## Output structure

```text
obsidian-export/
├── Synology/
│   ├── Notebook A/
│   │   ├── My note.md
│   │   └── _Attachments/
│   │       └── file_<md5>.jpg
│   ├── Stack A/
│   │   └── Notebook B/
│   │       ├── Another note.md
│   │       └── _Attachments/
│   │           └── file_<md5>.jpg
│   ├── default/
│   │   ├── Note in an unnamed notebook.md
│   │   └── _Attachments/
│   │       └── file_<md5>.jpg
│   ├── _Unfiled/
│   │   └── Note without a recognized notebook.md
│   └── _Trash/
│       └── Notebook A/
│           ├── Deleted note.md
│           └── _Attachments/
│               └── file_<md5>.jpg
├── _recovery/
└── conversion-report.json
```

## Import into Obsidian

1. Run the converter and review `conversion-report.json` for errors, encrypted notes, recovered or deleted notes, and attachments requiring review.
2. To import into an existing vault, copy the generated `Synology/` folder into the root of that vault using your file manager. You may rename this folder before copying it.
3. To create a separate vault, copy `Synology/` to the desired location, optionally rename it, and open that folder as a vault in Obsidian. On Android, use the vault manager to open the folder as a vault.
4. Obsidian automatically recognizes the Markdown files. No importer plugin is required. A new vault does not need a pre-existing `.obsidian/` directory; preserve that directory when importing into an existing vault.
5. Check several notes, dates, folders, links, checkboxes and the contents of `_Trash/` before deleting any original data.

Keep `_recovery/` and `conversion-report.json` outside the vault unless you specifically want them there.

## Limitations and recovery

- Encrypted notes are skipped and reported; the script does not decrypt them.
- Original note JSON, notebook metadata, the manifest and other archive files are retained in `_recovery/` where readable.
- Referenced image attachments are embedded when their source can be resolved and verified. Other attachment types, unresolved images, internal links and complex HTML formatting may require manual correction. Image rotation and dimensions are not explicitly preserved.
- Tags and other metadata are not converted to Obsidian properties.
- Discovery of notes missing from the manifest is heuristic; review `trash_reason` in the conversion report, particularly when the `recycle` flag is unavailable.
- Generated Markdown and recovery files are not encrypted. Store them securely.
- Keep the original NSX archive until the migration has been verified.
