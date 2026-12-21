import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from fastapi.testclient import TestClient
from aai.config import load_settings
from aai.app import Factory
from aai.web.server import create_app

class AppSmoke(unittest.TestCase):
    def test_fresh_app(self):
        with TemporaryDirectory() as t:
            f = Factory(load_settings(Path(t)))
            with TestClient(create_app(f, start_workers=False)) as c:
                health = c.get('/api/health')
                self.assertEqual(health.status_code, 200)
                from aai import __version__
                self.assertEqual(health.json()['version'], __version__)  # UI and API report the package version
                for url in ('/', '/static/llm.js', '/static/development_progress.js'):
                    self.assertEqual(c.get(url).status_code, 200)
            f.db.close()  # Windows cannot delete the temporary folder while the database file is open
if __name__ == '__main__':
    unittest.main(verbosity=2)
