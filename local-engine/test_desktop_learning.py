from __future__ import annotations

import copy
import unittest

from desktop_learning import (
    build_course_tree_rows,
    managed_download_finished,
    managed_download_status_text,
)


class DesktopLearningModelTests(unittest.TestCase):
    def test_course_tree_groups_and_orders_sections_and_lectures(self) -> None:
        rows = build_course_tree_rows(
            [
                {"id": "section-b", "title": "第二章", "position": 2},
                {"id": "section-a", "title": "第一章", "position": 1},
            ],
            [
                {"id": "lecture-b2", "sectionId": "section-b", "title": "2.2", "providerPosition": 2},
                {"id": "lecture-a1", "sectionId": "section-a", "title": "1.1", "providerPosition": 1},
                {"id": "lecture-b1", "sectionId": "section-b", "title": "2.1", "providerPosition": 1},
            ],
        )
        self.assertEqual(
            [row["title"] for row in rows],
            ["第一章", "1.1", "第二章", "2.1", "2.2"],
        )
        self.assertEqual(rows[1]["parent"], rows[0]["key"])
        self.assertEqual(rows[3]["parent"], rows[2]["key"])

    def test_unstructured_and_unknown_section_items_remain_visible(self) -> None:
        rows = build_course_tree_rows(
            [],
            [
                {"id": "manual", "title": "手动媒体", "progressSeconds": 3},
                {"id": "orphan", "sectionId": "missing", "title": "孤立课时"},
            ],
        )
        self.assertEqual(rows[0]["title"], "未分组课时")
        self.assertEqual({row.get("itemId") for row in rows[1:]}, {"manual", "orphan"})
        self.assertTrue(all(row["parent"] == rows[0]["key"] for row in rows[1:]))

    def test_complete_authority_orders_all_groups_and_retains_api_section_ties(self) -> None:
        # The API resolves section position ties by ID, not display title;
        # desktop must not perform a second alphabetical section ordering.
        sections = [
            {"id": "a", "title": "Zulu", "position": 1},
            {"id": "b", "title": "Alpha", "position": 1},
        ]
        items = [
            {"id": "U2", "title": "U2", "providerPosition": 0, "courseItemIndex": 6},
            {"id": "B2", "title": "B2", "sectionId": "b", "providerPosition": 0, "courseItemIndex": 4},
            {"id": "A2", "title": "A2", "sectionId": "a", "providerPosition": 0, "courseItemIndex": 2},
            {"id": "B1", "title": "B1", "sectionId": "b", "providerPosition": 9, "courseItemIndex": 3},
            {"id": "A1", "title": "A1", "sectionId": "a", "providerPosition": 9, "courseItemIndex": 1},
            {"id": "U1", "title": "U1", "sectionId": "unknown", "providerPosition": 9, "courseItemIndex": 5},
        ]
        frozen_sections, frozen_items = copy.deepcopy((sections, items))
        rows = build_course_tree_rows(sections, items)
        self.assertEqual([r["title"] for r in rows], ["Zulu", "A1", "A2", "Alpha", "B1", "B2", "未分组课时", "U1", "U2"])
        self.assertEqual([r["parent"] for r in rows if r["kind"] == "item"],
                         ["section:a", "section:a", "section:b", "section:b", "section:unsectioned", "section:unsectioned"])
        self.assertEqual((sections, items), (frozen_sections, frozen_items))

    def test_invalid_or_incomplete_authority_keeps_existing_legacy_order(self) -> None:
        sections = [{"id": "a", "title": "Zulu", "position": 1}, {"id": "b", "title": "Alpha", "position": 1}]
        item_template = [
            {"id": "A1", "title": "A1", "sectionId": "a", "providerPosition": 9},
            {"id": "A2", "title": "A2", "sectionId": "a", "providerPosition": 0},
            {"id": "B1", "title": "B1", "sectionId": "b", "providerPosition": 9},
            {"id": "B2", "title": "B2", "sectionId": "b", "providerPosition": 0},
        ]
        missing = object()
        cases = {
            "all absent": [missing] * 4,
            "mixed absent": [1, missing, 3, 4],
            "duplicate": [1, 2, 2, 4],
            "zero": [1, 0, 3, 4],
            "negative": [1, -2, 3, 4],
            "fraction": [1, 2.5, 3, 4],
            "numeric string": [1, "2", 3, 4],
            "bool": [True, 2, 3, 4],
            "null": [1, None, 3, 4],
            "unsafe": [1, 2**53, 3, 4],
            "invalid type": [1, [], 3, 4],
        }
        for label, ordinals in cases.items():
            with self.subTest(label=label):
                items = [dict(item) for item in item_template]
                for item, ordinal in zip(items, ordinals):
                    if ordinal is not missing:
                        item["courseItemIndex"] = ordinal
                original = copy.deepcopy(items)
                rows = build_course_tree_rows(sections, items)
                # Legacy title tie and provider position behavior must not
                # change for mixed or malformed payloads, even if some
                # individual ordinals appear usable.
                self.assertEqual([r["title"] for r in rows], ["Alpha", "B2", "B1", "Zulu", "A2", "A1"])
                self.assertEqual(items, original)

    def test_status_text_uses_only_public_state_fields(self) -> None:
        payload = {
            "job": {
                "state": "running",
                "progress": 42.4,
                "detail": "/private/path/lesson.mp4",
                "trackingId": "secret-tracking",
            },
            "session": {"syncState": "pending", "trackingId": "secret-session"},
        }
        rendered = managed_download_status_text(payload)
        self.assertEqual(rendered, "正在下载 · 42% · 等待课程同步")
        self.assertNotIn("private", rendered)
        self.assertNotIn("tracking", rendered)

    def test_completed_download_waits_for_course_sync_terminal_state(self) -> None:
        self.assertFalse(
            managed_download_finished(
                {"job": {"state": "completed"}, "session": {"syncState": "pending"}}
            )
        )
        self.assertTrue(
            managed_download_finished(
                {"job": {"state": "completed"}, "session": {"syncState": "synced"}}
            )
        )
        self.assertTrue(
            managed_download_finished(
                {"job": {"state": "failed"}, "session": {"syncState": "pending"}}
            )
        )


if __name__ == "__main__":
    unittest.main()
