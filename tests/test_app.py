import unittest
from chore_tracker.app import app, db, get_total_points

class BasicTests(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()

    def test_index_loads(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)

    def test_get_total_points(self):
        # Should return int
        pts = get_total_points()
        self.assertIsInstance(pts, int)
