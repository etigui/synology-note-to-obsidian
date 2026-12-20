#!/usr/bin/env python3
"""Convert Synology Note Station NSX exports to Markdown. Requires markdownify."""
import argparse, json, re, shutil, zipfile, os
from pathlib import Path, PurePosixPath
from datetime import datetime, timezone
from collections import Counter
from bs4 import BeautifulSoup, NavigableString
from markdownify import MarkdownConverter


class SynologyMarkdownConverter(MarkdownConverter):
    """Preserve Note Station checkbox states as Obsidian task items."""

    def convert_input(self, el, text, *args, **kwargs):
        classes = el.get('class', [])
        if 'syno-notestation-editor-checkbox' not in classes:
            return text
        if 'syno-notestation-editor-checkbox-checked' in classes:
            return '- [x] '
        return '- [ ] '


def convert_content(content):
    soup = BeautifulSoup(content, 'html.parser')
    # Strip HTML formatting whitespace after checkboxes so that labels
    # (including text inside spans) remain on the same Markdown line.
    for checkbox in soup.select('input.syno-notestation-editor-checkbox'):
        sibling = checkbox.next_sibling
        if isinstance(sibling, NavigableString):
            stripped = str(sibling).lstrip()
            if stripped:
                sibling.replace_with(stripped)
            else:
                sibling.extract()
    return SynologyMarkdownConverter(heading_style='ATX', bullets='-').convert(str(soup)).strip()


# Sanitize filenames for cross-platform compatibility, including Windows.
def safe(value, fallback):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(value or '')).strip(' .')[:100]
    if re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', s): s = '_' + s
    return s or fallback


# Avoid overwriting existing files or folders by adding a numeric suffix.
def unique(path):
    p = path; n = 2
    while p.exists():
        p = path.with_name(f'{path.stem} ({n}){path.suffix}'); n += 1
    return p


# Normalize Unix timestamps (seconds or milliseconds) to ISO 8601 UTC.
def date(v):
    try:
        v = float(v)
        if abs(v) > 1e11: v /= 1000
        return datetime.fromtimestamp(v, timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError, OSError): return None


def is_trashed(note, discovered=False):
    """Use the Note Station recycle flag; IDs are not reliable deletion markers."""
    value = note.get('recycle')
    if isinstance(value, str):
        value = value.strip().lower()
        if value in ('true', '1'):
            return True, 'recycle'
        if value in ('false', '0'):
            return False, 'recycle'
    elif isinstance(value, (bool, int)) and value in (0, 1):
        return bool(value), 'recycle'
    # An unlisted note with a numeric prefix may be a deleted note.
    # Only use this fallback when no explicit recycle state is available.
    if discovered:
        return True, 'unlisted_numeric_note'
    # Keep manifest notes in their original notebooks if the state is unknown.
    return False, 'unknown_recycle_state'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', type=Path); ap.add_argument('-o','--output', type=Path, default=Path('obsidian-export'))
    a = ap.parse_args(); out = a.output.resolve()
    if out.exists(): ap.error('Output must not already exist (prevents overwrites).')
    # Read either an extracted export directory or an NSX ZIP archive.
    archive = None
    if a.source.is_dir():
        root = a.source.resolve(); configs = list(root.rglob('config.json'))
        if len(configs) != 1: ap.error('Expected exactly one config.json')
        base = configs[0].parent
        names = {p.relative_to(base).as_posix():p for p in base.rglob('*') if p.is_file()}
        def read(n): return names[n].read_bytes()
    else:
        archive = zipfile.ZipFile(a.source)
        configs = [n for n in archive.namelist() if PurePosixPath(n).name == 'config.json']
        if len(configs) != 1: ap.error('Expected exactly one config.json')
        prefix = configs[0][:-len('config.json')]
        names = {n[len(prefix):]:n for n in archive.namelist() if n.startswith(prefix) and not n.endswith('/')}
        def read(n): return archive.read(names[n])
    # Resolve identifiers to JSON files, with or without a .json extension.
    def locate(ident):
        for n in (ident, ident+'.json'):
            if n in names: return n
        hits = [n for n in names if PurePosixPath(n).name in (ident, ident+'.json')]
        if len(hits) != 1: raise ValueError(f'Missing or ambiguous file: {ident}')
        return hits[0]
    def load(ident): return json.loads(read(locate(ident)).decode('utf-8-sig'))
    # The manifest lists notebook and note identifiers.
    config = json.loads(read('config.json').decode('utf-8-sig'))
    out.mkdir(parents=True); (out/'Synology').mkdir(); raw = out/'_recovery'; raw.mkdir()
    trash_root = out/'Synology'/'_Trash'
    trash_root.mkdir()  # Reserve this name so notebooks cannot use it.
    report = {'expected_notes':len(config['note']), 'expected_notebooks':len(config['notebook']), 'notes':[], 'notebook_errors':[], 'extra_files':[]}
    used = {'config.json'}; folders = {}; stacks = {}
    # Rebuild notebook folders and group them into stacks when present.
    for ident in config['notebook']:
        try:
            b = load(ident); used.add(locate(ident)); parent = out/'Synology'
            stack = b.get('stack')
            if stack:
                if stack not in stacks:
                    stacks[stack] = unique(out/'Synology'/safe(stack,'Stack')); stacks[stack].mkdir(parents=True)
                parent = stacks[stack]
            p = unique(parent/safe(b.get('title'),'default')); p.mkdir(parents=True); folders[ident] = p
        except Exception as e: report['notebook_errors'].append({'id':ident,'error':str(e)})
    # Some deleted notes have a numeric prefix and may be absent from the manifest.
    # Never classify notebooks by their filenames; exclude all manifest notebook files.
    listed_files = set(used)
    for ident in list(config['note']) + list(config['notebook']):
        try: listed_files.add(locate(ident))
        except ValueError: pass
    note_sources = [(ident, None) for ident in config['note']]
    for name in names:
        if name in listed_files:
            continue
        basename = PurePosixPath(name).name
        if not re.match(r'^\d+_', basename) or PurePosixPath(basename).suffix not in ('', '.json'):
            continue
        try:
            candidate = json.loads(read(name).decode('utf-8-sig'))
        except (ValueError, UnicodeError, OSError):
            continue
        # Only recover actual note objects, not attachments or notebook metadata.
        if isinstance(candidate, dict) and {'title', 'content', 'parent_id', 'ctime', 'mtime'}.issubset(candidate):
            ident = basename[:-5] if basename.endswith('.json') else basename
            note_sources.append((ident, name))
    report['discovered_unlisted_notes'] = len(note_sources) - len(config['note'])
    report['discovered_deleted_notes'] = 0
    # Convert each note independently so one failure does not stop the migration.
    for ident, source in note_sources:
        discovered = source is not None
        item = {'id':ident}; report['notes'].append(item)
        try:
            source = source if source is not None else locate(ident)
            note_bytes = read(source)
            n = json.loads(note_bytes.decode('utf-8-sig')); used.add(source); title = n.get('title') or 'Untitled'
            # The recycle flag takes precedence over note identifier prefixes.
            trashed, reason = is_trashed(n, discovered)
            item.update(trash=trashed, trash_reason=reason, discovered_unlisted=discovered)
            if discovered and trashed: report['discovered_deleted_notes'] += 1
            # Keep original JSON for lossless recovery, including attachment metadata.
            original = unique(raw/'notes'/ (safe(ident,'note')+'.json')); original.parent.mkdir(exist_ok=True); original.write_bytes(note_bytes)
            # Encrypted notes cannot be converted without decryption.
            if n.get('encrypt'):
                item.update(status='encrypted',raw=str(original.relative_to(out))); continue
            # Route orphaned and recycled notes to dedicated folders.
            folder = folders.get(n.get('parent_id'),out/'Synology'/'_Unfiled')
            if trashed: folder = trash_root/folder.relative_to(out/'Synology')
            folder.mkdir(parents=True,exist_ok=True)
            # Use the original note title as the Markdown filename.
            p = unique(folder/(safe(title,'Untitled')+'.md'))
            content = n.get('content','')
            if not isinstance(content,str): raise ValueError('Unexpected content type')
            # Convert HTML to Markdown, preserving Note Station task states.
            body = convert_content(content)
            created = date(n.get('ctime'))
            modified = date(n.get('mtime'))
            # Keep only creation and modification dates in YAML front matter.
            properties = []
            if created: properties.append('created: ' + created)
            if modified: properties.append('modified: ' + modified)
            prefix = '---\n' + '\n'.join(properties) + '\n---\n\n' if properties else ''
            p.write_text(prefix + body + '\n', encoding='utf-8')
            # Preserve the original modification time on the generated file.
            if modified:
                t = datetime.fromisoformat(modified).timestamp(); os.utime(p,(t,t))
            item.update(status='converted',path=str(p.relative_to(out)),trash=trashed,attachment_review=bool(n.get('attachment') or re.search(r'<img\b',content,re.I)),unknown_notebook=n.get('parent_id') not in folders)
        except Exception as e: item.update(status='error',error=str(e))
    # Preserve all other archive files, without guessing attachment mappings.
    for name in names:
        if name in used: continue
        parts = PurePosixPath(name).parts
        if not parts or any(x in ('..','/') for x in parts): continue
        try:
            p = unique(raw/'extra'/Path(*[safe(x,'file') for x in parts])); p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(read(name)); report['extra_files'].append({'source':name,'path':str(p.relative_to(out))})
        except Exception as e: report['extra_files'].append({'source':name,'error':str(e)})
    # Retain the manifest and notebook metadata for manual recovery.
    (raw/'config.json').write_bytes(read('config.json'))
    for ident in folders:
        p = unique(raw/'notebooks'/(safe(ident,'notebook')+'.json')); p.parent.mkdir(exist_ok=True); p.write_bytes(read(locate(ident)))
    # Write a machine-readable conversion report and return a failure code on errors.
    report['summary'] = dict(Counter(n['status'] for n in report['notes']))
    (out/'conversion-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if archive: archive.close()
    print(json.dumps(report['summary'])); print('Report:',out/'conversion-report.json')
    return int(bool(report['summary'].get('error') or report['notebook_errors']))

if __name__ == '__main__': raise SystemExit(main())
