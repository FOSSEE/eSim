"""Publish an export only after copying and verifying its successful cases."""

import json
from pathlib import Path
import shutil
from uuid import uuid4
from . import electrical
from .grid_summary import summarize
from .replay import replay


def export_run(source, parent):
    """Copy a run to a new folder and return that folder."""
    source, parent = Path(source).resolve(), Path(parent).resolve()
    if parent.is_relative_to(source):
        raise ValueError('Select a folder outside the source run.')
    staging = parent / ('.sram-partial-' + uuid4().hex[:12])
    try:
        shutil.copytree(source, staging)
        grid = staging / 'grid.json'
        if grid.is_file():
            rows = json.loads(grid.read_text())
            summary = summarize(staging, rows)
            (staging / 'grid_summary.json').write_text(
                json.dumps(summary, indent=2)
            )
            cases = [
                staging / row['case']
                for row in rows
                if row['execution'] == 'succeeded'
            ]
        else:
            state = json.loads((staging / 'status.json').read_text())
            cases = [staging] if state['execution'] == 'succeeded' else []
        for case in cases:
            replay(case)
            electrical.save(case)
        destination = parent / source.name
        while True:
            if destination.exists():
                destination = parent / (source.name + '_' + uuid4().hex[:12])
            try:
                staging.rename(destination)
                return destination
            except FileExistsError:
                destination = parent / (source.name + '_' + uuid4().hex[:12])
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError(
            'Export incomplete. Retry is safe. Partial files are at'
            f' {staging}. {exc}'
        ) from exc
