#!/usr/bin/env python3
"""PR-specific Engineering-as-Code impact analysis.

Compares Sphinx-Needs directives in the PR checkout against the PR base commit,
traverses reverse :links: dependencies, and writes an RST impact page with a
Graphviz diagram. No third-party Python dependencies are required.

Example:
  git fetch origin main
  python tools/pr_impact.py --base origin/main --docs docs --output docs/pr_impact.rst
"""

import argparse
from collections import deque
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

START = re.compile(r'^\s*\.\.\s+(req|spec|arch|test)::\s*(.*)$')
FIELD = re.compile(r'^\s+:([\w-]+):\s*(.*)$')


@dataclass
class Need:
    id: str
    kind: str
    title: str
    body: str
    links: tuple[str, ...]


def parse_rst(text: str) -> dict[str, Need]:
    """Extract known Sphinx-Needs blocks, retaining content for comparison."""
    lines = text.splitlines()
    found = {}
    i = 0
    while i < len(lines):
        match = START.match(lines[i])
        if not match:
            i += 1
            continue
        kind, title = match.groups()
        i += 1
        block = []
        while i < len(lines) and not START.match(lines[i]):
            # A non-indented RST heading starts the next section.
            if lines[i].strip() and not lines[i][0].isspace():
                break
            block.append(lines[i])
            i += 1
        fields = {}
        for line in block:
            field = FIELD.match(line)
            if field:
                fields[field.group(1)] = field.group(2).strip()
        need_id = fields.get('id')
        if not need_id:
            continue
        links = tuple(x.strip() for x in re.split(r'[,;]', fields.get('links', '')) if x.strip())
        normalized = '\n'.join(x.strip() for x in block).strip()
        if need_id in found:
            raise ValueError(f'Duplicate need ID: {need_id}')
        found[need_id] = Need(need_id, kind, title.strip(), normalized, links)
    return found


def git(*args: str) -> str:
    result = subprocess.run(['git', *args], check=True, capture_output=True, text=True)
    return result.stdout


def read_current(docs: Path, exclude: Path | None) -> dict[str, Need]:
    needs = {}
    for path in sorted(docs.rglob('*.rst')):
        if exclude and path.resolve() == exclude.resolve():
            continue
        for key, value in parse_rst(path.read_text(encoding='utf-8')).items():
            if key in needs:
                raise ValueError(f'Duplicate need ID across files: {key}')
            needs[key] = value
    return needs


def read_base(base: str, docs: Path) -> dict[str, Need]:
    # Use Git's tracked paths so this also works when files were added/deleted.
    prefix = docs.as_posix().rstrip('/') + '/'
    paths = git('ls-tree', '-r', '--name-only', base, '--', docs.as_posix()).splitlines()
    needs = {}
    for path in paths:
        if not path.startswith(prefix) or not path.endswith('.rst'):
            continue
        content = git('show', f'{base}:{path}')
        for key, value in parse_rst(content).items():
            if key in needs:
                raise ValueError(f'Duplicate base need ID: {key}')
            needs[key] = value
    return needs


def classify(base: dict[str, Need], head: dict[str, Need]):
    added = set(head) - set(base)
    deleted = set(base) - set(head)
    modified = {key for key in head.keys() & base.keys() if head[key] != base[key]}
    return added, modified, deleted


def impacts(head: dict[str, Need], changed: set[str]):
    reverse = {}
    for need in head.values():
        for target in need.links:
            reverse.setdefault(target, set()).add(need.id)
    depths = {key: 0 for key in changed}
    queue = deque(sorted(changed))
    while queue:
        current = queue.popleft()
        for dependent in sorted(reverse.get(current, ())):
            if dependent not in depths:
                depths[dependent] = depths[current] + 1
                queue.append(dependent)
    return depths


def dot_escape(text: str) -> str:
    return text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', ' ')


def make_dot(head: dict[str, Need], depths: dict[str, int], deleted: set[str]) -> str:
    lines = ['digraph Impact {', 'rankdir=LR;', 'graph [bgcolor="white", pad="0.3", nodesep="0.45", ranksep="0.7"];',
             'node [shape=box, style="rounded,filled", fontname="Arial", fontsize=11];',
             'edge [color="#64748b", arrowsize=0.7];']
    for key in sorted(depths):
        need = head.get(key)
        label = f'{key}\\n{dot_escape(need.title)}' if need else key
        depth = depths[key]
        fill = '#fecaca' if depth == 0 else '#fed7aa' if depth == 1 else '#fef3c7'
        lines.append(f'"{dot_escape(key)}" [label="{label}", fillcolor="{fill}", color="#475569"];')
    for key in sorted(deleted):
        lines.append(f'"{dot_escape(key)}" [label="{dot_escape(key)}\\nDeleted", fillcolor="#e5e7eb", style="rounded,dashed,filled"];')
    for need in head.values():
        if need.id not in depths:
            continue
        for target in need.links:
            if target in depths:
                lines.append(f'"{dot_escape(target)}" -> "{dot_escape(need.id)}";')
    lines.append('}')
    return '\n'.join(lines) + '\n'


def rst_page(added, modified, deleted, depths, dot_path: Path, output: Path):
    def section(label, values):
        return f'{label}: {", ".join(sorted(values)) if values else "None"}\n\n'
    direct = {k for k, d in depths.items() if d == 1}
    indirect = {k for k, d in depths.items() if d > 1}
    # image path relative to the generated RST document
    relative = dot_path.relative_to(output.parent).as_posix()
    return ('PR Change Impact Analysis\n=========================\n\n'
            'Generated by comparing engineering artifacts with the PR base. '
            'Highlighted dependencies are **potential impacts**, not confirmed defects.\n\n'
            + section('Added', added) + section('Modified', modified)
            + section('Deleted', deleted) + section('Directly impacted', direct)
            + section('Indirectly impacted', indirect)
            + 'Legend: red = changed, orange = direct impact, yellow = indirect impact.\n\n'
            + '.. graphviz:: ' + relative + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, help='Base Git commit/ref, e.g. origin/main')
    parser.add_argument('--docs', default='docs', type=Path)
    parser.add_argument('--output', default=Path('docs/pr_impact.rst'), type=Path)
    args = parser.parse_args()
    if args.docs.is_absolute() or args.output.is_absolute():
        parser.error('--docs and --output must be repository-relative paths')
    head = read_current(args.docs, args.output)
    base = read_base(args.base, args.docs)
    added, modified, deleted = classify(base, head)
    depths = impacts(head, added | modified)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    dot_path = args.output.with_suffix('.dot')
    dot_path.write_text(make_dot(head, depths, deleted), encoding='utf-8')
    args.output.write_text(rst_page(added, modified, deleted, depths, dot_path, args.output), encoding='utf-8')
    print(f'Changed: {len(added | modified | deleted)}; direct impacts: {sum(d == 1 for d in depths.values())}; indirect impacts: {sum(d > 1 for d in depths.values())}')
    print(f'Generated {args.output} and {dot_path}')


if __name__ == '__main__':
    main()

