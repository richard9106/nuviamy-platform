"""Validate the source catalogs and their shipped binaries without runtime tooling."""
from pathlib import Path
import re

import polib


def main():
    root = Path(__file__).resolve().parents[1]
    for path in sorted((root / 'locale').glob('*/LC_MESSAGES/*.po')):
        catalog = polib.pofile(path)
        assert catalog and not catalog.fuzzy_entries(), path
        assert path.with_suffix('.mo').read_bytes() == catalog.to_binary(), path
        ids = [entry.msgid for entry in catalog if not entry.obsolete]
        assert len(ids) == len(set(ids)), path
        for entry in catalog:
            if entry.obsolete:
                continue
            assert entry.msgstr, (path, entry.msgid)
            # Named interpolation tokens must survive translation exactly.
            pattern = r'%\([^)]+\)[sdf]'
            assert sorted(re.findall(pattern, entry.msgid)) == sorted(re.findall(pattern, entry.msgstr)), (path, entry.msgid)
            markup = r'</?[A-Za-z][^>]*>'
            assert sorted(re.findall(markup, entry.msgid)) == sorted(re.findall(markup, entry.msgstr)), (path, entry.msgid, 'markup changed')
            if '$' in entry.msgid:
                assert '€' not in entry.msgstr, (path, entry.msgid, 'currency changed')
                assert re.findall(r'\d+', entry.msgid) == re.findall(r'\d+', entry.msgstr), (path, entry.msgid, 'price changed')
        print(f'{path.relative_to(root)}: {len(ids)} messages and compiled catalog verified')


if __name__ == '__main__':
    main()
