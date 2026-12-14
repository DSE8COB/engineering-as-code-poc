#!/usr/bin/env python3
"""Generate a Sphinx RST PR impact report by comparing needs at a Git base revision.
Usage: python tools/pr_impact.py --base <sha> --docs docs --output docs/pr_impact.rst
"""
import argparse
import collections
import difflib
import re
import subprocess
from pathlib import Path

NEED = re.compile(r'^\.\.\s+(req|spec|arch|test|need)::\s*(.*)$')
FIELD = re.compile(r'^\s+:([\w-]+):\s*(.*?)\s*$')
ID = re.compile(r'^[A-Za-z][A-Za-z0-9_-]*$')

def git(*args):
    return subprocess.run(['git', *args], text=True, capture_output=True, check=True).stdout

def parse(text, path):
    items = {}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = NEED.match(line)
        if not m:
            continue
        j = i + 1
        fields = {}
        body = []
        while j < len(lines):
            s = lines[j]
            if s.strip() and not s.startswith((' ', '\t')):
                break
            fm = FIELD.match(s)
            if fm:
                fields[fm.group(1)] = fm.group(2)
            elif s.strip():
                body.append(s.strip())
            j += 1
        nid = fields.get('id', '')
        if not ID.fullmatch(nid):
            continue
        if nid in items:
            raise ValueError(f'Duplicate need ID {nid} in {path}')
        links = set(re.split(r'[\s,;]+', fields.get('links', '').strip())) - {''}
        items[nid] = dict(id=nid, type=m.group(1), title=m.group(2),
                          fields=fields, body='\n'.join(body), links=links, path=path)
    return items

def collect(root, base=None):
    result = {}
    if base:
        files = git('ls-tree', '-r', '--name-only', base, '--', root).splitlines()
        pairs = []
        for path in files:
            if path.endswith('.rst'):
                try:
                    pairs.append((path, git('show', f'{base}:{path}')))
                except subprocess.CalledProcessError:
                    continue
    else:
        pairs = [(str(p), p.read_text(encoding='utf-8')) for p in sorted(Path(root).rglob('*.rst'))]
    for path, text in pairs:
        for nid, need in parse(text, path).items():
            if nid in result:
                raise ValueError(f'Duplicate need ID {nid}: {result[nid]["path"]} and {path}')
            result[nid] = need
    return result

def snapshot(n):
    if n is None:
        return None
    return (n['type'], n['title'], n['fields'], n['body'])

def rst(s):
    return str(s).replace('\\', '\\\\').replace('`', '\\`').replace('*', '\\*').replace('|', '\\|')

def render(before, after, base):
    changed = {nid for nid in before.keys() | after.keys() if snapshot(before.get(nid)) != snapshot(after.get(nid))}
    added = after.keys() - before.keys()
    deleted = before.keys() - after.keys()
    modified = changed - added - deleted
    # Treat links as graph edges in either direction; walk to identify indirect impact.
    graph = collections.defaultdict(set)
    for n in list(before.values()) + list(after.values()):
        for link in n['links']:
            graph[n['id']].add(link)
            graph[link].add(n['id'])
    distance = {nid: 0 for nid in changed}
    queue = collections.deque(sorted(changed))
    while queue:
        nid = queue.popleft()
        for neighbor in sorted(graph[nid]):
            if neighbor not in distance and (neighbor in before or neighbor in after):
                distance[neighbor] = distance[nid] + 1
                queue.append(neighbor)
    out = ['PR Impact Analysis', '==================', '',
           f'Compared with base revision ``{rst(base)}``.', '',
           f'**Added:** {len(added)} | **Modified:** {len(modified)} | **Deleted:** {len(deleted)} | '
           f'**Potentially impacted (unchanged):** {sum(n not in changed for n in distance)}', '',
           'What changed (before vs. after)', '--------------------------------', '']
    if not changed:
        out += ['No engineering need content changes detected.', '']
    for nid in sorted(changed):
        old, new = before.get(nid), after.get(nid)
        status = 'Added' if old is None else 'Deleted' if new is None else 'Modified'
        out += [f'{rst(nid)} ({status})', '~' * (len(nid) + len(status) + 3), '']
        if old and new:
            a = [f'Type: {old["type"]}', f'Title: {old["title"]}'] + [f'{k}: {v}' for k,v in sorted(old['fields'].items())] + ['Body:', old['body']]
            b = [f'Type: {new["type"]}', f'Title: {new["title"]}'] + [f'{k}: {v}' for k,v in sorted(new['fields'].items())] + ['Body:', new['body']]
            diff = list(difflib.unified_diff(a, b, fromfile='Before (base)', tofile='After (PR)', lineterm=''))
            out += ['.. code-block:: diff', ''] + ['   ' + line for line in diff] + ['']
        else:
            n = new or old
            out += [f'**{status} need:** {rst(n["title"])}', '', '::', '']
            out += ['   ' + line for line in (n['body'] or '(empty)').splitlines()] + ['']
    out += ['Potential impact through traceability', '-------------------------------------', '',
            'Relationships are traversed in both directions using ``:links:`` from both revisions. '
            'Linked artifacts are **candidates for review**, not confirmed defects.', '']
    indirect = sorted((n for n in distance if n not in changed), key=lambda n: (distance[n], n))
    if not indirect:
        out += ['No unchanged linked engineering artifacts identified.', '']
    else:
        out += ['.. list-table:: Potentially impacted artifacts', '   :header-rows: 1', '',
                '   * - ID', '     - Title', '     - Link distance', '     - State']
        for nid in indirect:
            n = after.get(nid) or before[nid]
            state = 'Present in PR' if nid in after else 'Only in base'
            out += [f'   * - ``{rst(nid)}``', f'     - {rst(n["title"])}',
                    f'     - {distance[nid]}', f'     - {state}']
        out += ['']
    out += ['Traceability connections', '------------------------', '',
            'The following links are relevant to changed artifacts and their impacted neighbors.', '',
            '.. code-block:: text', '']
    edges = set()
    for n in list(before.values()) + list(after.values()):
        for linked in n['links']:
            if n['id'] in distance and linked in distance:
                edges.add((n['id'], linked))
    out += ['   ' + a + ' -> ' + b for a,b in sorted(edges)] if edges else ['   No linked connections found.']
    out += ['', '']
    return '\n'.join(out)

def inject_homepage(path):
    """Add a visible PR browser link to the built Sphinx homepage, idempotently."""
    from html import escape

    page = Path(path)
    if not page.is_file():
        raise SystemExit(f"Built homepage not found: {page}")
    browser = page.parent / 'reviews' / 'index.html'
    if not browser.is_file():
        raise SystemExit(f"PR browser not found: {browser}")

    html = page.read_text(encoding='utf-8')
    marker = 'id="pr-impact-analysis"'
    if marker in html:
        print(f"PR navigation already exists in {page}")
        return

    section = (
        '<section id="pr-impact-analysis" class="section">\n'
        '<h2>Pull Request Impact Analysis</h2>\n'
        '<p>Explore changes between the main branch and pull requests, '
        'including before/after comparisons and impacted engineering artifacts.</p>\n'
        '<p><a class="reference internal" href="reviews/index.html">'
        'Browse PR Impact Analysis</a></p>\n'
        '</section>\n'
    )
    # Sphinx RTD theme uses role="main"; fall back to semantic main or body.
    for pattern in (r'(<div\b[^>]*\brole=["\']main["\'][^>]*>)',
                    r'(<main\b[^>]*>)', r'(<body\b[^>]*>)'):
        if re.search(pattern, html, flags=re.I):
            html = re.sub(pattern, lambda m: m.group(1) + '\n' + section,
                          html, count=1, flags=re.I)
            page.write_text(html, encoding='utf-8')
            print(f"Added dynamic PR navigation to {page}")
            return
    raise SystemExit(f"Cannot find HTML insertion point in {page}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', help='Git base revision for PR comparison')
    ap.add_argument('--inject-homepage', metavar='HTML_PATH',
                    help='Insert PR browser link into an already built index.html')
    ap.add_argument('--docs', default='docs')
    ap.add_argument('--output', default='docs/pr_impact.rst')
    args = ap.parse_args()
    if args.inject_homepage:
        inject_homepage(args.inject_homepage)
        return
    if not args.base:
        ap.error('--base is required unless --inject-homepage is used')
    before = collect(args.docs, args.base)
    after = collect(args.docs)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(before, after, args.base), encoding='utf-8')
    print(f'Generated {output} from {len(before)} base and {len(after)} PR needs')

if __name__ == '__main__':
    main()
