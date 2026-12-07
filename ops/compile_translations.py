"""Compile reviewed PO files for shipping; no network or production dependency."""
from pathlib import Path
import polib


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    for path in sorted((root / 'locale').glob('*/LC_MESSAGES/*.po')):
        catalog = polib.pofile(path)
        if catalog.fuzzy_entries() or catalog.untranslated_entries():
            raise SystemExit(f'Review incomplete translations before compiling {path}')
        catalog.save_as_mofile(path.with_suffix('.mo'))
        print(path.relative_to(root))
