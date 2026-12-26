"""Token geht nur an Moodle selbst: python -m unittest tests.test_token"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from moodle_tui.api import Moodle  # noqa: E402


class TokenTest(unittest.TestCase):
    def setUp(self):
        self.moodle = Moodle(token="GEHEIM")

    def test_moodle(self):
        url = self.moodle._authed("https://moodle.rwth-aachen.de/pluginfile.php/1/a.png")
        self.assertEqual(url, "https://moodle.rwth-aachen.de/webservice/pluginfile.php/1/a.png?token=GEHEIM")

    def test_fremd(self):
        for url in ("https://moodle.rwth-aachen.de.boese.tld/pluginfile.php/1/a.png",
                    "https://moodle.rwth-aachen.de@boese.tld/a.png",
                    "https://moodle.rwth-aachen.de:444/a.png",
                    "http://moodle.rwth-aachen.de/a.png",
                    "https://boese.tld/?u=https://moodle.rwth-aachen.de/"):
            self.assertEqual(self.moodle._authed(url), url)


if __name__ == "__main__":
    unittest.main()
