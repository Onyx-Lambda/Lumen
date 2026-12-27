"""Pruebas de verificación incremental de carpetas y watched_folders."""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

_MISSING_DEP: str | None = None
try:
    import store as store_mod
    import workers as workers_mod
except ModuleNotFoundError as exc:
    if (exc.name or "").split(".")[0] not in ("pymupdf", "fitz", "PySide6"):
        raise
    store_mod = None  # type: ignore[assignment]
    workers_mod = None  # type: ignore[assignment]
    _MISSING_DEP = exc.name


@unittest.skipIf(_MISSING_DEP is not None, f"Dependencia opcional no disponible: {_MISSING_DEP}")
class TestFolderSync(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "data"
        self.data_dir.mkdir()
        self.lib_dir = self.tmp / "libros"
        self.lib_dir.mkdir()
        self._patch_data = mock.patch.object(store_mod, "DATA", self.data_dir)
        self._patch_data.start()

    def tearDown(self):
        self._patch_data.stop()
        self._tmp.cleanup()

    @staticmethod
    def _write_tex(path: Path, title: str, body: str = "Hola mundo") -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"\\title{{{title}}}\n\\author{{Ada}}\n\\begin{{document}}\n{body}\n\\end{{document}}\n",
            encoding="utf-8",
        )

    def test_incremental_scan_skips_unchanged_without_hash_or_open(self):
        f1 = self.lib_dir / "a.tex"
        self._write_tex(f1, "Libro A")

        res1 = workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])
        self.assertEqual(res1["added"], 1)
        self.assertEqual(res1["unchanged"], 0)
        self.assertEqual(res1["modified_paths"], [])

        s = store_mod.Store()
        try:
            self.assertEqual(s.watched_folders(), [str(self.lib_dir.resolve())])
            row = s.get(str(f1.resolve()))
            self.assertGreater(row["file_size"], 0)
            self.assertGreater(row["file_mtime"], 0)
        finally:
            s.db.close()

        with mock.patch.object(workers_mod, "compute_file_hash") as m_hash, \
             mock.patch.object(workers_mod, "_extract_doc_meta") as m_meta:
            res2 = workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])
        m_hash.assert_not_called()
        m_meta.assert_not_called()
        self.assertEqual(res2["added"], 0)
        self.assertEqual(res2["unchanged"], 1)
        self.assertEqual(res2["modified_paths"], [])

    def test_detects_new_subfolder_only(self):
        f1 = self.lib_dir / "a.tex"
        self._write_tex(f1, "Libro A")
        workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])

        f2 = self.lib_dir / "sub1" / "b.tex"
        f3 = self.lib_dir / "sub2" / "c.tex"
        self._write_tex(f2, "Libro B")
        self._write_tex(f3, "Libro C")

        res = workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])
        self.assertEqual(res["added"], 2)
        self.assertEqual(res["unchanged"], 1)

    def test_modified_file_keeps_old_stat_until_reindexed(self):
        f1 = self.lib_dir / "a.tex"
        self._write_tex(f1, "Libro A", "Texto original")
        workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])

        s = store_mod.Store()
        try:
            db_path = str(s.db_path)
            use_fts = s.fts
            old_hash = s.get(str(f1.resolve()))["content_hash"]
            old_size = s.get(str(f1.resolve()))["file_size"]
        finally:
            s.db.close()

        # Indexación inicial
        workers_mod.index_books_bg(db_path, use_fts, [str(f1.resolve())])

        # Modificar tamaño y mtime
        self._write_tex(f1, "Libro A", "Texto actualizado mucho más largo")
        st_new = f1.stat()
        os.utime(f1, (st_new.st_atime, st_new.st_mtime + 5.0))

        res = workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])
        self.assertEqual(res["added"], 0)
        self.assertEqual(res["modified_paths"], [str(f1.resolve())])

        # Sigue conservando el tamaño anterior hasta que index_books_bg termine
        s = store_mod.Store()
        try:
            self.assertEqual(s.get(str(f1.resolve()))["file_size"], old_size)
        finally:
            s.db.close()

        # Reindexar con rehash_paths actualiza hash + stat + indexed_at juntos
        workers_mod.index_books_bg(
            db_path, use_fts, res["modified_paths"],
            rehash_paths=set(res["modified_paths"]),
        )
        s = store_mod.Store()
        try:
            row = s.get(str(f1.resolve()))
            self.assertNotEqual(row["content_hash"], old_hash)
            self.assertEqual(row["file_size"], f1.stat().st_size)
            self.assertEqual(s.paths_needing_reindex(), [])
        finally:
            s.db.close()

    def test_missing_file_is_reported_without_deleting(self):
        f1 = self.lib_dir / "a.tex"
        self._write_tex(f1, "Libro A")
        workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])
        f1.unlink()

        res = workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])
        self.assertEqual(res["missing_paths"], [str(f1.resolve())])
        s = store_mod.Store()
        try:
            self.assertIsNotNone(s.get(str(f1.resolve())))
        finally:
            s.db.close()

    def test_legacy_row_backfills_stat_without_rehash(self):
        f1 = self.lib_dir / "legacy.tex"
        self._write_tex(f1, "Legacy")
        resolved = str(f1.resolve())

        s = store_mod.Store()
        try:
            s.upsert(resolved, "Legacy", "Ada", content_hash="abc123")
            s.db.execute("UPDATE books SET indexed_at=?, file_size=-1, file_mtime=0 WHERE path=?", (time.time() + 10, resolved))
            s.db.commit()
        finally:
            s.db.close()

        with mock.patch.object(workers_mod, "compute_file_hash") as m_hash:
            res = workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])
        m_hash.assert_not_called()
        self.assertEqual(res["unchanged"], 1)
        self.assertEqual(res["modified_paths"], [])

        s = store_mod.Store()
        try:
            self.assertEqual(s.get(resolved)["file_size"], f1.stat().st_size)
        finally:
            s.db.close()

    def test_unavailable_folder_does_not_report_false_missing(self):
        f1 = self.lib_dir / "a.tex"
        self._write_tex(f1, "Libro A")
        workers_mod.scan_and_add_paths_bg([str(self.lib_dir)])

        gone_dir = self.tmp / "desmontada"
        res = workers_mod.scan_and_add_paths_bg([str(gone_dir)], remember_folders=False)
        self.assertEqual(res["unavailable_folders"], [str(gone_dir)])
        self.assertEqual(res["missing_paths"], [])


if __name__ == "__main__":
    unittest.main()
