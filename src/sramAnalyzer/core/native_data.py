"""Strict, bounded reader for one real ASCII ngspice raw plot."""

from dataclasses import dataclass
import math
from pathlib import Path


class DataError(ValueError):
    """The simulator data cannot be used."""


class IncompleteData(DataError):
    """The simulator wrote fewer records than the sweep requires."""


@dataclass
class RawPlot:
    """Header, vector names, units and rows of one ngspice plot."""

    headers: dict
    names: list
    units: list
    rows: list

    def column(self, name):
        """Return the values of one vector."""
        name = name.lower()
        aliases = [name]
        if name.startswith('i(') and name.endswith(')'):
            aliases.append(name[2:-1] + '#branch')
        indices = [self.names.index(a) for a in aliases if a in self.names]
        if len(indices) != 1:
            raise DataError('Missing or ambiguous vector: ' + name)
        return [row[indices[0]] for row in self.rows]


def parse_ascii(text, max_points=200000, max_variables=64):
    """Return the plot in a string of ASCII raw data."""
    return _parse_lines(iter(text.splitlines()), max_points, max_variables)


def _parse_lines(lines, max_points, max_variables):
    headers = {}
    for line in lines:
        if line.strip().lower() == 'variables:':
            break
        if not line.strip():
            continue
        if ':' not in line:
            raise DataError('Malformed raw header')
        key, value = line.split(':', 1)
        key = key.strip().lower()
        if key in headers:
            raise DataError('Duplicate header: ' + key)
        headers[key] = value.strip()
    else:
        raise IncompleteData('Missing Variables section')
    try:
        nv, np = int(headers['no. variables']), int(headers['no. points'])
        if not (1 <= nv <= max_variables and 1 <= np <= max_points):
            raise DataError('Raw size outside bounded contract')
        if headers.get('flags', '').lower().split() != ['real']:
            raise DataError(
                'Only real, normal-order ASCII plots are supported'
            )
        if not headers.get('plotname') or not headers.get('title'):
            raise DataError('Missing plot identity')
        names, units = [], []
        for expected in range(nv):
            fields = next(lines).split()
            if len(fields) != 3 or int(fields[0]) != expected:
                raise DataError('Invalid variable table')
            names.append(fields[1].lower())
            units.append(fields[2].lower())
        if len(set(names)) != len(names):
            raise DataError('Duplicate vector names')
        if next(lines).strip().lower() != 'values:':
            raise DataError(
                'Missing ASCII Values section (binary unsupported)'
            )
        rows = []
        for expected in range(np):
            # ngspice may write a blank line BETWEEN complete records.
            # Blank/missing values INSIDE a record still fail below.
            line = next(lines)
            while not line.strip():
                line = next(lines)
            fields = line.split()
            if len(fields) != 2 or int(fields[0]) != expected:
                raise DataError('Missing, duplicate or reordered point index')
            row = [float(fields[1])]
            for _ in range(nv - 1):
                fields = next(lines).split()
                if len(fields) != 1:
                    raise DataError('Truncated or malformed point')
                row.append(float(fields[0]))
            if not all(math.isfinite(v) for v in row):
                raise DataError('Nonfinite native value')
            rows.append(row)
        if any(line.strip() for line in lines):
            raise DataError('Trailing data or multiple plots are not accepted')
    except StopIteration as exc:
        raise IncompleteData(
            'Native plot ended before all records were read'
        ) from exc
    except (KeyError, ValueError) as exc:
        if isinstance(exc, DataError):
            raise
        raise DataError('Incomplete or nonnumeric raw data') from exc
    return RawPlot(headers, names, units, rows)


def read_ascii(
    path, *, max_points=200000, max_variables=64, max_bytes=128 * 1024 * 1024
):
    """Return the plot in an ASCII raw file."""
    path = Path(path)
    if path.stat().st_size > max_bytes:
        raise DataError('Raw exceeds bounded stage byte limit')
    try:
        with path.open(encoding='utf-8-sig') as lines:
            return _parse_lines(iter(lines), max_points, max_variables)
    except UnicodeError as exc:
        raise DataError('Raw is not ASCII-compatible text') from exc
