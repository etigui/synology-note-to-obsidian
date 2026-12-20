#!/usr/bin/env python3
"""Convert Synology Note Station NSX exports to Markdown. Requires markdownify."""
import argparse, json, re, shutil, zipfile, os
from pathlib import Path, PurePosixPath
from datetime import datetime, timezone
from collections import Counter
from markdownify import markdownify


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
    # The manifest lists all notebook and note identifiers.
    config = json.loads(read('config.json').decode('utf-8-sig'))
    out.mkdir(parents=True); (out/'Synology').mkdir(); raw = out/'_recovery'; raw.mkdir()
    report = {'expected_notes':len(config['note']), 'expected_notebooks':len(config['notebook']), 'notes':[], 'notebook_errors':[], 'extra_files':[]}
    used = {'config.json'}; folders = {}; stacks = {}
    # Rebuild notebook folders and group them into stacks when present.
    for i, ident in enumerate(config['notebook'],1):
        try:
            b = load(ident); used.add(locate(ident)); parent = out/'Synology'
            stack = b.get('stack')
            if stack:
                if stack not in stacks:
                    stacks[stack] = unique(out/'Synology'/safe(stack,'Stack')); stacks[stack].mkdir(parents=True)
                parent = stacks[stack]
            p = unique(parent/safe(b.get('title'),f'Notebook {i:02}')); p.mkdir(parents=True); folders[ident] = p
        except Exception as e: report['notebook_errors'].append({'id':ident,'error':str(e)})
    # Convert each note independently so one failure does not stop the migration.
    for ident in config['note']:
        item = {'id':ident}; report['notes'].append(item)
        try:
            n = load(ident); used.add(locate(ident)); title = n.get('title') or 'Untitled'
            # Keep original JSON for lossless recovery, including attachment metadata.
            original = unique(raw/'notes'/ (safe(ident,'note')+'.json')); original.parent.mkdir(exist_ok=True); original.write_bytes(read(locate(ident)))
            # Encrypted notes cannot be converted without decryption.
            if n.get('encrypt'):
                item.update(status='encrypted',raw=str(original.relative_to(out))); continue
            # Route orphaned and recycled notes to dedicated folders.
            folder = folders.get(n.get('parent_id'),out/'Synology'/'_Unfiled')
            if n.get('recycle'): folder = out/'Synology'/'_Trash'/folder.relative_to(out/'Synology')
            folder.mkdir(parents=True,exist_ok=True)
            # Use the original note title as the Markdown filename.
            p = unique(folder/(safe(title,'Untitled')+'.md'))
            content = n.get('content','')
            if not isinstance(content,str): raise ValueError('Unexpected content type')
            # Convert HTML content to Markdown with ATX headings and dash bullets.
            body = markdownify(content,heading_style='ATX', bullets='-').strip()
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
            item.update(status='converted',path=str(p.relative_to(out)),trash=bool(n.get('recycle')),attachment_review=bool(n.get('attachment') or re.search(r'<img\b',content,re.I)),unknown_notebook=n.get('parent_id') not in folders)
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
