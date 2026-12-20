# Synology Note Station to Obsidian

A Python script (`nsx_converter.py`) that converts Synology Note Station `.nsx` exports into Markdown files ready to import into Obsidian. No running Synology NAS is required.

## Requirements

- Python 3.8 or later
- `markdownify`
- An unencrypted Note Station export (`.nsx`), or its extracted directory

```bash
python -m venv .venv
source .venv/bin/activate
pip install markdownify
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

The script reads `config.json` to identify notes and notebooks, then converts the HTML content of each unencrypted note to Markdown.

| Note Station | Obsidian export |
| --- | --- |
| Stack | Parent folder |
| Notebook title | Folder name |
| Note title | Markdown filename (`Title.md`) |
| HTML content | Markdown content |
| Creation date | YAML `created` property |
| Modification date | YAML `modified` property and file modification time |

Invalid filename characters are replaced with underscores. Duplicate names receive a numeric suffix, such as `Title (2).md`. Missing note titles become `Untitled`; unnamed notebooks receive numbered names. Notes without a recognized notebook go into `_Unfiled`, and recycled notes go into `_Trash`.

The original title is represented by the filename rather than a redundant YAML property. Dates are stored in UTC and are not automatically updated by Obsidian.

## Output structure

```text
obsidian-export/
├── Synology/
│   ├── Notebook A/
│   │   └── My note.md
│   └── Stack A/
│       └── Notebook B/
│           └── Another note.md
├── _recovery/
└── conversion-report.json
```

## Import into Obsidian

1. Run the converter and review `conversion-report.json` for errors, encrypted notes and attachments requiring review.
2. To import into an existing Vault, copy the generated `Synology/` folder into the root of that Vault using your file manager. You may rename this folder before copying it.
3. To create a separate Vault, copy `Synology/` to the desired location, optionally rename it, and open that folder as a Vault in Obsidian. On Android, use the Vault manager to open the folder as a Vault.
4. Obsidian automatically recognizes the Markdown files. No importer plugin is required. A new Vault does not need a pre-existing `.obsidian/` directory; preserve that directory when importing into an existing Vault.
5. Check several notes, dates, folders and links before deleting any original data.

Keep `_recovery/` and `conversion-report.json` outside the Vault unless you specifically want them there.

## Limitations and recovery

- Encrypted notes are skipped and reported; the script does not decrypt them.
- Original note JSON, notebook metadata, the manifest and other archive files are retained in `_recovery/` where readable.
- Attachments are not automatically mapped to Markdown links. Images, internal links and complex HTML formatting may require manual correction.
- Tags and other metadata are not converted to Obsidian properties.
- Generated Markdown and recovery files are not encrypted. Store them securely.
- Keep the original NSX archive until the migration has been verified.
