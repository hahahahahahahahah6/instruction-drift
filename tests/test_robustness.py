from pathlib import Path
import tempfile
import unittest

from instruction_drift.audit import audit
from instruction_drift.extract import extract, path_token


class RobustnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, content=''):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def claims(self, text):
        return [item.claim for item in extract(text)]

    def test_suffixes(self):
        self.assertEqual(self.claims('docs/exists.md#top docs/guide.md?x=1 `python3 scripts/run.py:10:5`'),
                         ['docs/exists.md', 'docs/guide.md', 'scripts/run.py'])
        self.assertEqual(path_token('scripts/run.py:10'), 'scripts/run.py')

    def test_extensions_and_special_files(self):
        for ext in 'tsx jsx mjs cjs mts cts cpp cc cxx hpp h cs java rb php swift kt kts scala sql html css scss vue svelte mdx markdown cfg ini MD'.split():
            with self.subTest(ext=ext):
                self.assertEqual(path_token('lib/util.' + ext), 'lib/util.' + ext)
        for name in ('config/Dockerfile', './Makefile', 'tools/.gitignore', './GNUmakefile', './.dockerignore', './LICENSE'):
            self.assertEqual(path_token(name), name)

    def test_windows_paths_and_urls(self):
        self.assertEqual(self.claims(r'src\windows.py'), ['src/windows.py'])
        self.assertEqual(self.claims('https://example.com/src/x.py'), [])
        self.assertEqual(self.claims('do not use @scope/pkg'), ['@scope/pkg'])

    def test_spaces_in_backticks(self):
        self.assertEqual(self.claims('Read `docs/my file.md`'), ['docs/my file.md'])
        self.assertEqual(self.claims('Run `python3 scripts/run.py`'), ['scripts/run.py'])
        self.assertEqual(self.claims('Run `echo docs/a.md && cat docs/b.md`'), ['docs/a.md', 'docs/b.md'])

    def test_prohibitions(self):
        for prefix in ('never import', "don't use", 'don’t use', 'must not import', 'avoid', 'avoid using', 'avoid importing', 'do not import'):
            with self.subTest(prefix=prefix):
                self.assertEqual(self.claims(prefix + ' @scope/pkg/sub.'), ['@scope/pkg/sub'])
        self.assertEqual(self.claims('do not use pkg/sub.'), ['pkg/sub'])

    def test_import_boundaries_and_sources(self):
        self.write('src/a.py', 'import requests.sessions\n')
        for ext in ('tsx', 'jsx', 'mjs', 'cjs', 'mts', 'cts'):
            self.write('src/a.' + ext, "import('lodash/debounce'); export {x} from '@scope/pkg/sub';")
        self.write('AGENTS.md', 'avoid requests\navoid lodash\navoid @scope/pkg\navoid req\n')
        self.assertEqual([f['claim'] for f in audit(self.root)['findings']], ['requests', 'lodash', '@scope/pkg'])

    def test_make_targets_and_options(self):
        self.write('Makefile', '\ufeffbuild test: deps\n.PHONY: phantom\nVAR := value\n')
        self.write('sub/GNUmakefile', 'build test: deps\n')
        self.write('AGENTS.md', '`make build test missing && make ignored`\n'
                   '`make DEBUG=1 build`\n`make -C sub build missing`\n'
                   '`make -f other -j 4 --directory sub test`\n'
                   '`make --directory=sub test`\n`make phantom VAR`')
        self.assertEqual([f['claim'] for f in audit(self.root)['findings']],
                         ['make missing', 'make -C sub missing', 'make phantom', 'make VAR'])

    def test_makefile_names_and_missing(self):
        for name in ('GNUmakefile', 'makefile', 'Makefile'):
            with self.subTest(name=name):
                self.write('sub/' + name, 'build:\n')
                self.write('AGENTS.md', '`make -C sub build` `make -C absent missing`')
                self.assertEqual(audit(self.root)['findings'], [])
                (self.root / 'sub' / name).unlink()

    def test_files_dedup_bom_and_containment(self):
        inside = self.write('AGENTS.md', '\ufeffsrc/missing.py')
        report = audit(self.root, files=['AGENTS.md', 'AGENTS.md'])
        self.assertEqual(report['files_read'], ['AGENTS.md'])
        self.assertEqual(report['findings'][0]['claim'], 'src/missing.py')
        self.assertEqual(audit(self.root, files=[str(inside)])['files_read'], ['AGENTS.md'])
        for outside in ('../outside.md', str(self.root.parent / 'outside.md')):
            report = audit(self.root, files=[outside])
            self.assertEqual(report['parse_error_count'], 1)
            self.assertEqual(report['files_read'], [])
            self.assertNotIn(str(self.root.parent), str(report['parse_errors']))
