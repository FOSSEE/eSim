"""Conservative, filesystem-only SPICE include inventory.

This is not a SPICE interpreter. Conditional includes are listed as a union.
Unsupported syntax, missing sections or files, and cycles raise an error.
"""

import hashlib
from pathlib import Path
import re


def sha256(path):
    """Return the SHA-256 of a file."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def logical_lines(text):
    """Yield numbered SPICE lines with continuations joined."""
    current = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('*'):
            continue
        if line.startswith('+'):
            if current is None:
                raise ValueError(f'Orphan continuation at {number}')
            current = (current[0], current[1] + ' ' + line[1:].strip())
        else:
            if current:
                yield current
            current = (number, line)
    if current:
        yield current


def tokens(line):
    """Split a SPICE line, keeping quoted paths and dropping comments."""
    # Preserve backslashes in Windows paths and comments inside quoted paths.
    pattern = r'"([^"\r\n]*)"|\x27([^\x27\r\n]*)\x27|([^\s;\$]+)|([;\$].*)'
    found = []
    for m in re.finditer(pattern, line):
        if m.group(4):
            break
        found.append(next(g for g in m.groups()[:3] if g is not None))
    return found


def active_lines(path, section):
    """Yield the lines that belong to one library section."""
    block = None
    found = 0
    for number, line in logical_lines(
        Path(path).read_text(encoding='utf-8-sig')
    ):
        t = tokens(line)
        if not t:
            continue
        op = t[0].lower()
        if op == '.lib' and len(t) == 2:
            if block is not None:
                raise ValueError(f'Nested library section: {path}:{number}')
            block = t[1].lower()
            if section is not None and block == section.lower():
                found += 1
            continue
        if op == '.endl':
            if block is None or (len(t) == 2 and t[1].lower() != block):
                raise ValueError(f'Unmatched .endl: {path}:{number}')
            block = None
            continue
        if (section is None and block is None) or (
            section is not None and block == section.lower()
        ):
            yield number, line, t
    if block is not None:
        raise ValueError(f'Unclosed .lib: {path}')
    if section is not None and found != 1:
        raise ValueError(
            f'Expected exactly one section {section} in {path}, found {found}'
        )


def dependency_closure(library, section='tt'):
    """List every file that a model library section includes."""
    files, edges, conditionals, scales = {}, [], [], []
    done, visiting = set(), set()

    def walk(path, selected):
        """Visit one file and everything that it includes."""
        path = Path(path).resolve(strict=True)
        key = (str(path), selected.lower() if selected else None)
        if key in visiting:
            raise ValueError(f'Include cycle at {key}')
        if key in done:
            return
        visiting.add(key)
        files[str(path)] = {
            'path': str(path),
            'sha256': sha256(path),
            'bytes': path.stat().st_size,
        }
        for number, line, t in active_lines(path, selected):
            op = t[0].lower()
            if op in ('.if', '.elseif', '.else', '.endif'):
                conditionals.append(
                    {'path': str(path), 'line': number, 'text': line}
                )
            if op in ('.option', '.options'):
                m = re.search(r'\bscale\s*=\s*([^\s]+)', line, re.I)
                if m:
                    scales.append({
                        'path': str(path),
                        'line': number,
                        'value': m.group(1),
                    })
            if op in ('.include', '.inc', '.lib'):
                expected = 3 if op == '.lib' else 2
                if len(t) != expected or any(c in t[1] for c in '{}$'):
                    raise ValueError(
                        f'Unsupported dependency: {path}:{number}: {line}'
                    )
                target = (path.parent / t[1]).resolve(strict=True)
                sub = t[2] if op == '.lib' else None
                edges.append({
                    'from': str(path),
                    'line': number,
                    'to': str(target),
                    'section': sub,
                })
                walk(target, sub)
        visiting.remove(key)
        done.add(key)

    walk(library, section)
    return {
        'root': str(Path(library).resolve()),
        'section': section,
        'method': (
            'Static selected-library include closure; conditional branches are'
            ' a conservative union'
        ),
        'files': sorted(files.values(), key=lambda x: x['path']),
        'edges': edges,
        'conditional_statements': conditionals,
        'scale_declarations': scales,
        'electrical_validation': False,
    }
