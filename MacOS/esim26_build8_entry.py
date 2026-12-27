"""Separate Finder entry; never imports application widgets before consent."""
import sys

if __name__ == '__main__':
    if sys.argv[1:] == ['--build8-worker']:
        from build8_release.worker import run
    elif not sys.argv[1:]:
        from build8_release.parent import run
    else:
        raise SystemExit('Unsupported development application arguments')
    raise SystemExit(run())
