# -*- coding: utf-8 -*-
import importlib.util
import os
import tempfile
import unittest

MODULE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tools", "audit_dict_quality.py")
spec = importlib.util.spec_from_file_location("audit_dict_quality", MODULE_PATH)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class AuditDictQualityTests(unittest.TestCase):
    def test_hot_state_matches_dictionary_and_blacklist(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "state.tsv")
            dictionary = os.path.join(tmp, "hot.dict.yaml")
            blacklist = os.path.join(tmp, "blacklist.txt")
            with open(state, "w", encoding="utf-8") as f:
                f.write("甲乙\tjia yi\t2026-01-01\t2026-01-01\t0\tpeople,gov\n")
                f.write("丙丁\tbing ding\t2026-01-01\t2026-01-01\t0\txinhua,gov\n")
            with open(dictionary, "w", encoding="utf-8") as f:
                f.write("---\nname: hot\ncolumns:\n - text\n - code\n - weight\n...\n")
                f.write("甲乙\tjia yi\t7500000\n")
            with open(blacklist, "w", encoding="utf-8") as f:
                f.write("# test\n丙丁\n")
            errors, state_count, dict_count = audit.audit_hot(state, dictionary, blacklist)
            self.assertEqual(errors, [])
            self.assertEqual(state_count, 2)
            self.assertEqual(dict_count, 1)

    def test_hot_code_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "state.tsv")
            dictionary = os.path.join(tmp, "hot.dict.yaml")
            blacklist = os.path.join(tmp, "blacklist.txt")
            with open(state, "w", encoding="utf-8") as f:
                f.write("甲乙\tjia yi\t2026-01-01\t2026-01-01\t0\tpeople,gov\n")
            with open(dictionary, "w", encoding="utf-8") as f:
                f.write("---\n...\n甲乙\tjia wu\t7500000\n")
            with open(blacklist, "w", encoding="utf-8") as f:
                f.write("")
            errors, _, _ = audit.audit_hot(state, dictionary, blacklist)
            self.assertTrue(any("编码与状态不符" in error for error in errors))

    def test_entity_audit_reports_without_mutating_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "entities.dict.yaml")
            report = os.path.join(tmp, "review.tsv")
            original = "---\nname: entities\n...\n你们县\tni men xian\t100\n"
            with open(source, "w", encoding="utf-8") as f:
                f.write(original)
            errors, review_count = audit.audit_entities((source,), report)
            with open(source, encoding="utf-8") as f:
                self.assertEqual(f.read(), original)
            with open(report, encoding="utf-8") as f:
                report_text = f.read()
            self.assertEqual(errors, [])
            self.assertEqual(review_count, 1)
            self.assertIn("你们县", report_text)


    def test_denylist_regression_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "entities.dict.yaml")
            denylist = os.path.join(tmp, "denylist.tsv")
            with open(source, "w", encoding="utf-8") as f:
                f.write("---\nname: entities\n...\n林县的\tlin xian de\t100\n")
            with open(denylist, "w", encoding="utf-8") as f:
                f.write("# test\n# 文件\t词条\t原因\n")
                f.write("entities.dict.yaml\t林县的\t以「的」结尾\n")
            errors, banned = audit.audit_denylist((source,), denylist)
            self.assertEqual(banned, 1)
            self.assertEqual(len(errors), 1)
            self.assertIn("已清理片段重新出现", errors[0])

    def test_denylist_absent_is_not_error(self):
        errors, banned = audit.audit_denylist((), os.path.join("no_such_dir", "denylist.tsv"))
        self.assertEqual(errors, [])
        self.assertEqual(banned, 0)


if __name__ == "__main__":
    unittest.main()
