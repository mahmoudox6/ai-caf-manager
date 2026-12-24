import json
from pathlib import Path
import tempfile
import unittest

from computer_vision.zones import ZoneCounter, load_zones


class CameraZoneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config_path = Path(self.temp_dir.name) / "zones.json"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _write_config(self, zones: list[dict]) -> None:
        self.config_path.write_text(json.dumps({"zones": zones}), encoding="utf-8")

    def test_counts_unique_tracks_inside_each_polygon(self) -> None:
        self._write_config(
            [
                {
                    "id": "table-a",
                    "name": "Table A",
                    "polygon": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]],
                },
                {
                    "id": "table-b",
                    "name": "Table B",
                    "polygon": [[0.5, 0], [1, 0], [1, 1], [0.5, 1]],
                },
            ]
        )
        counter = ZoneCounter(load_zones(self.config_path))

        self.assertEqual(
            counter.count([(1, 0.25, 0.5), (1, 0.25, 0.5), (2, 0.75, 0.5)]),
            {"table-a": 1, "table-b": 1},
        )

    def test_rejects_out_of_frame_and_duplicate_zone_ids(self) -> None:
        polygon = [[0, 0], [1, 0], [1, 1], [0, 1]]
        self._write_config(
            [
                {"id": "table", "name": "Table", "polygon": polygon},
                {"id": "table", "name": "Duplicate", "polygon": polygon},
            ]
        )
        with self.assertRaisesRegex(ValueError, "Duplicate zone ID"):
            load_zones(self.config_path)

        self._write_config(
            [{"id": "table", "name": "Table", "polygon": [[0, 0], [2, 0], [0, 1]]}]
        )
        with self.assertRaisesRegex(ValueError, "normalized"):
            load_zones(self.config_path)


if __name__ == "__main__":
    unittest.main()
