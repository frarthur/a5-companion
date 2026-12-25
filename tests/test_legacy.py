import json
import plistlib
import unittest
from pathlib import Path

from a5companion import legacy_hacktivation as lh


class LegacyPayloadTests(unittest.TestCase):
    def test_templates_include_ios_935_builds(self):
        templates = json.loads(lh.resource_data("templates.json"))
        self.assertIn("13G36", templates)
        self.assertIn("13G37", templates)

    def test_build_template_sets_should_hactivate(self):
        data = lh.build_template("13G36")
        self.assertIsNotNone(data)
        plist = plistlib.loads(data)
        self.assertTrue(plist["CacheExtra"]["a6vjPkzcRjrsXmniFsm0dg"])

    def test_sql_payload_builds_sqlite(self):
        sql = lh.resource_data("payload.sql")
        db = lh.build_db_from_sql(sql, "/source/a", "/dest/b")
        self.assertTrue(db.startswith(b"SQLite format 3"))

    def test_supported_versions(self):
        svc = lh.ItunesstoredHacktivation(log=lambda _: None)
        self.assertTrue(svc.supports((9, 3, 5)))
        self.assertTrue(svc.supports((9, 3, 6)))
        self.assertFalse(svc.supports((10, 3, 5)))
        self.assertFalse(svc.supports((6, 1, 3)))


if __name__ == "__main__":
    unittest.main()
