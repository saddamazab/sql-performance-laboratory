import json
import sqlite3
import unittest

from lab import BASE, DETAIL, INDEX, NARROW, SEEK, experiment, payload, seed


class GridTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_payload_and_covering_index(self):
        result = experiment(self.db, rows=2000, width=512, size=25, repeats=2)
        wide, thin, indexed, after = result["readings"]
        self.assertTrue(result["identical"])
        self.assertGreater(wide["json_bytes"], 10 * thin["json_bytes"])
        self.assertEqual(indexed["json_bytes"], after["json_bytes"])
        self.assertIn("COVERING INDEX ix_grid", " ".join(indexed["plan"]))

    def test_cross_tenant_detail_is_empty(self):
        seed(self.db, 50, 10)
        self.assertIsNone(self.db.execute(DETAIL, {"tenant": 2, "id": 3}).fetchone())
        body, = self.db.execute(DETAIL, {"tenant": 1, "id": 3}).fetchone()
        self.assertEqual(json.loads(body)["reference"], "Q00000003")

    def test_seek_walk_has_no_gaps_even_when_a_page_splits_ties(self):
        seed(self.db, 211, 20)
        self.db.execute(INDEX)
        params = dict(tenant=1, status="issued", size=3, skip=0)
        full = self.db.execute(NARROW, {**params, "size": 500}).fetchall()
        current = self.db.execute(NARROW, params).fetchall()
        all_rows = list(current)
        for _ in range(100):
            current = self.db.execute(SEEK, {**params, "stamp": current[-1][1],
                                            "last": current[-1][0]}).fetchall()
            if not current:
                break
            all_rows.extend(current)
        self.assertEqual(full, all_rows)

    def test_newest_insert_moves_offset_but_does_not_repeat_seek_boundary(self):
        seed(self.db, 100, 8)
        args = dict(tenant=1, status="issued", size=5, skip=0)
        page = self.db.execute(NARROW, args).fetchall()
        self.db.execute("INSERT INTO quotes VALUES (101,1,'issued',2000000000,1,'{}')")
        offset = self.db.execute(NARROW, {**args, "skip": 5}).fetchall()
        seek = self.db.execute(SEEK, {**args, "last": page[-1][0], "stamp": page[-1][1]}).fetchall()
        self.assertEqual(offset[0], page[-1])
        self.assertTrue(set(page).isdisjoint(seek))

    def test_empty_result_is_measurable(self):
        seed(self.db, 21, 16)
        result = self.db.execute("SELECT id" + BASE, dict(tenant=99, status="issued")).fetchall()
        self.assertEqual(payload(result), 2)

    def test_short_dataset_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "three full pages"):
            experiment(self.db, rows=60, size=20)


if __name__ == "__main__":
    unittest.main()
