from __future__ import annotations

import json
import unittest

from desktop_learning_navigation import bounded_resume_feedback, resume_action_text


class DesktopLearningResumeUiTests(unittest.TestCase):
    def test_resume_opened_reports_saved_position(self) -> None:
        result = {
            "opened": True,
            "resume": {
                "state": "resume",
                "progressSeconds": 72.4,
                "item": {"title": "第二课", "mediaId": "c" * 32},
            },
        }
        self.assertEqual(resume_action_text(result), "已请求打开课程播放器（从 72 秒位置，待手动播放）：第二课")

    def test_start_opened_reports_course_start(self) -> None:
        result = {
            "opened": True,
            "resume": {
                "state": "start",
                "progressSeconds": 0,
                "item": {"title": "第一课", "mediaId": "c" * 32},
            },
        }
        self.assertEqual(resume_action_text(result), "已请求打开课程播放器（从 0 秒位置，待手动播放）：第一课")

    def test_completed_and_empty_are_explicit(self) -> None:
        self.assertEqual(
            resume_action_text({"opened": False, "resume": {"state": "completed", "item": None}}),
            "课程已完成",
        )
        self.assertEqual(
            resume_action_text({"opened": False, "resume": {"state": "empty", "item": None}}),
            "没有可播放的本地课时",
        )

    def test_failed_launch_is_explicit(self) -> None:
        result = {
            "opened": False,
            "resume": {
                "state": "resume",
                "progressSeconds": 12,
                "item": {"title": "第三课", "mediaId": "c" * 32},
            },
        }
        self.assertEqual(resume_action_text(result), "未能打开课程播放器")

    def test_complete_receipt_preserves_canonical_300_character_title_tail(self) -> None:
        marker="END-R126-300"
        title="课"*(300-len(marker))+marker
        message=resume_action_text({"opened":True,"resume":{"state":"resume","progressSeconds":2.25,
                                  "item":{"title":title}}})
        self.assertTrue(message.endswith(title))
        self.assertTrue(message.endswith(marker))

    def test_bounded_feedback_preserves_short_text(self) -> None:
        message = "未能打开课程播放器"
        self.assertEqual(bounded_resume_feedback(message,40,len),(message,False))

    def test_long_feedback_keeps_honest_two_line_disclosure(self) -> None:
        message = "已请求打开课程播放器（从 2 秒位置，待手动播放）：" + "课时标题"*40
        shown, truncated = bounded_resume_feedback(message,40,len)
        self.assertTrue(truncated)
        self.assertTrue(shown.startswith("已请求打开课程播放器"))
        self.assertTrue(shown.endswith("… 查看完整反馈"))
        self.assertLessEqual(len(shown.splitlines()),2)
        self.assertTrue(all(len(line)<=40 for line in shown.splitlines()))
        self.assertNotEqual(shown,message)

    def test_status_never_surfaces_filesystem_paths(self) -> None:
        result = {
            "opened": True,
            "resume": {
                "state": "resume",
                "progressSeconds": 10,
                "localPath": "C:/Users/private/lesson.mp4",
                "filePath": "/home/private/lesson.mp4",
                "item": {
                    "title": "安全课时",
                    "mediaId": "c" * 32,
                    "localPath": "C:/secret",
                    "filePath": "/secret",
                },
            },
        }
        rendered = resume_action_text(result)
        serialized = json.dumps(rendered, ensure_ascii=False)
        self.assertNotIn("C:/Users", serialized)
        self.assertNotIn("/home/private", serialized)
        self.assertNotIn("/secret", serialized)
        self.assertEqual(rendered, "已请求打开课程播放器（从 10 秒位置，待手动播放）：安全课时")


if __name__ == "__main__":
    unittest.main()