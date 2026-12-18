import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from app.search.live import scan
from app.search.providers.base import SearchFilters

class LiveSearchTests(unittest.TestCase):
    def test_unindexed_and_scope(self):
        with TemporaryDirectory() as d:
            base = Path(d)
            a,b,c = [base / x for x in ('Documents','Downloads','Outside')]
            for p in (a,b,c):
                p.mkdir(); (p/'probe.txt').write_text('x')
            (a/'other.txt').write_text('x')
            def root(p):
                return SimpleNamespace(path=str(p),recursive=True,include_hidden=False,exclude_directories=None,exclude_extensions=None,include_extensions=None)
            def run(roots, filters=SearchFilters(), cap=1000):
                return scan([root(p) for p in roots],[a,b],'probe.txt',filters,20,cap,Event())
            hits, complete, warnings = run([a,b,c])
            self.assertEqual(len(hits),2)
            self.assertTrue(complete)
            self.assertEqual(len(run([a])[0]),1)
            self.assertFalse(run([a],SearchFilters(extensions=('.pdf',)))[0])
            self.assertFalse(run([a],SearchFilters(min_size_bytes=2))[0])
            self.assertFalse(run([a,b],cap=1)[1])
            try:
                (a/'link').symlink_to(c,target_is_directory=True)
            except OSError:
                return
            self.assertEqual(len(run([a])[0]),1)

    def test_busy_root_does_not_starve_documents(self):
        with TemporaryDirectory() as d:
            base = Path(d)
            a, b = base/'Downloads', base/'Documents'
            a.mkdir(); b.mkdir()
            for i in range(100):
                (a/f'noise{i}.txt').write_text('x')
            (b/'find.txt').write_text('x')
            def root(p):
                return SimpleNamespace(path=str(p), recursive=True, include_hidden=False, exclude_directories=None, exclude_extensions=None, include_extensions=None)
            hits, complete, warnings = scan([root(a),root(b)], [a,b], 'find.txt', SearchFilters(), 20, 10, Event())
            self.assertEqual([h.filename for h in hits], ['find.txt'])
            self.assertFalse(complete)

    def test_shallow_directory_before_deep_tree(self):
        with TemporaryDirectory() as d:
            base = Path(d)
            deep = base/'large'; deep.mkdir()
            for i in range(100):
                (deep/f'noise{i}.txt').write_text('x')
            (base/'find.txt').write_text('x')
            root = SimpleNamespace(path=str(base), recursive=True, include_hidden=False, exclude_directories=None, exclude_extensions=None, include_extensions=None)
            hits, complete, _ = scan([root], [base], 'find.txt', SearchFilters(), 20, 5, Event())
            self.assertEqual([h.filename for h in hits], ['find.txt'])
            self.assertFalse(complete)
