"""Verify application startup does not require document inference packages."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


class StartupTests(unittest.TestCase):
    def test_startup_defers_document_splitter_and_embedding_imports(self):
        result = subprocess.run(
            [sys.executable, "-c", "import app.main, json, sys; print(json.dumps({name: name in sys.modules for name in ('langchain_text_splitters', 'sentence_transformers')}))"],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
            timeout=30, check=True,
        )
        loaded = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(loaded, {'langchain_text_splitters': False, 'sentence_transformers': False})
