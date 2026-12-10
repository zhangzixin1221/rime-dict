# -*- coding: utf-8 -*-
"""Audit maintained dictionaries without rewriting or deleting source entries.

Checks generated hot-word consistency and reports suspicious entity dictionary
entries for human review. Scope is deliberately restricted to maintained
small dictionaries; upstream bulk dictionaries are not rewritten.
"""
import argparse
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HOT_STATE = os.path.join(ROOT, "data", "hot_state.tsv")
HOT_DICT = os.path.join(ROOT, "cn_dicts", "hot.dict.yaml")
BLACKLIST = os.path.join(ROOT, "data", "hot_blacklist.txt")
ENTITY_DICTS = (
    "cn_dicts/term_place_wanxiang.dict.yaml",
    "cn_dicts/term_name_wanxiang.dict.yaml",
)
ENTITY_REVIEW = os.path.join(ROOT, "data", "entity_review.tsv")
DENYLIST = os.path.join(ROOT, "data", "entity_denylist.tsv")

ROW_RE = re.compile(r"^([^\t]+)\t([^\t]+)\t(-?\d+)\s*$")
CJK_RE = re.compile(r"^[\u3400-\u9fff\u3400-\u4dbf\U00020000-\U0003134f]+$")


def data_rows(path):
    """Yield (line number, text, code, weight) from a Rime dictionary."""
    started = False
    with open(path, encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.rstrip("\r\n")
            if not started:
                if line.strip() == "...":
                    started = True
                continue
            if not line or line.startswith("#"):
                continue
            match = ROW_RE.match(line)
            if match:
                yield lineno, match.group(1).strip(), match.group(2).strip(), int(match.group(3))


def load_state(path):
    state = {}
    with open(path, encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.rstrip("\r\n")
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) != 6:
                raise ValueError(f"{path}:{lineno}: 状态列数应为 6，实际 {len(parts)}")
            word, code, first, last, best, source_csv = parts
            try:
                int(best)
            except ValueError as exc:
                raise ValueError(f"{path}:{lineno}: best 不是整数") from exc
            if word in state:
                raise ValueError(f"{path}:{lineno}: 状态词条重复 {word!r}")
            sources = {item for item in source_csv.split(",") if item}
            if not sources:
                raise ValueError(f"{path}:{lineno}: 缺少来源")
            state[word] = (code, sources)
    return state


def load_word_set(path):
    words = set()
    if not os.path.exists(path):
        return words
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if line and not line.startswith("#"):
                words.add(line.split("\t", 1)[0])
    return words


def audit_hot(state_path=HOT_STATE, dict_path=HOT_DICT, blacklist_path=BLACKLIST):
    """Validate state-to-generated-dictionary consistency, return errors."""
    errors = []
    state = load_state(state_path)
    blacklist = load_word_set(blacklist_path)
    generated = {}
    for lineno, word, code, weight in data_rows(dict_path):
        if word in generated:
            errors.append(f"{dict_path}:{lineno}: 热词重复 {word!r}")
        generated[word] = (code, weight, lineno)

    expected = set(state) - blacklist
    actual = set(generated)
    for word in sorted(expected - actual):
        errors.append(f"{dict_path}: 状态中存在但词典缺少 {word!r}")
    for word in sorted(actual - expected):
        errors.append(f"{dict_path}: 词典中存在但状态缺少/已拉黑 {word!r}")
    for word in sorted(expected & actual):
        expected_code, sources = state[word]
        code, _weight, lineno = generated[word]
        if code != expected_code:
            errors.append(
                f"{dict_path}:{lineno}: {word!r} 编码与状态不符: {code!r} != {expected_code!r}"
            )
        if not sources:
            errors.append(f"{dict_path}:{lineno}: {word!r} 状态缺来源")
    if not generated:
        errors.append(f"{dict_path}: 热词词典为空")
    return errors, len(state), len(generated)


def audit_entities(dict_paths=ENTITY_DICTS, review_path=ENTITY_REVIEW):
    """Check entity-table syntax/duplicate rows and emit a human-review report.

    The report flags only lexical patterns that often indicate phrase fragments
    or generic transit/administrative labels. It does not delete or reject rows.
    """
    errors = []
    review = set()
    seen_text = {}
    suspicious_suffix = ("的", "了", "吗", "吧", "呢", "吗")
    suspicious_prefix = ("到", "去", "来", "在", "很多", "你们", "我们", "他们")
    generic = ("火车站", "高铁站", "车站", "总站", "社区", "园区", "城市新区")

    for rel in dict_paths:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            errors.append(f"缺少实体词库 {rel}")
            continue
        for lineno, word, code, _weight in data_rows(path):
            if not CJK_RE.fullmatch(word):
                errors.append(f"{rel}:{lineno}: 实体词条含非汉字字符 {word!r}")
            if len(code.split()) != len(word):
                errors.append(f"{rel}:{lineno}: {word!r} 字数与拼音音节数不一致")
            if word in seen_text and seen_text[word][0] == rel:
                errors.append(f"{rel}:{lineno}: 同一词库内重复词条 {word!r}")
            else:
                seen_text.setdefault(word, (rel, lineno))

            reasons = []
            if word.startswith(suspicious_prefix):
                reasons.append("疑似句子/动作片段前缀")
            if word.endswith(suspicious_suffix):
                reasons.append("疑似句子片段后缀")
            if any(label in word for label in generic):
                reasons.append("通用站点/社区等标签，需确认是否有实体价值")
            if reasons:
                review.add((rel, lineno, word, "；".join(reasons)))

    os.makedirs(os.path.dirname(review_path), exist_ok=True)
    with open(review_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# 自动生成的实体词库人工复核清单；此文件不是黑名单，不会自动删除词条。\n")
        f.write("# 格式：文件\t行号\t词条\t复核原因\n")
        for row in sorted(review):
            f.write("\t".join(map(str, row)) + "\n")
    return errors, len(review)


def audit_denylist(dict_paths=ENTITY_DICTS, denylist=DENYLIST):
    """已清理的片段不得重新出现在实体词库，防止重新导入时回归。"""
    if not os.path.isfile(denylist):
        return [], 0
    banned = set()
    with open(denylist, encoding="utf-8") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 3:
                banned.add(parts[1])
    errors = []
    for rel in dict_paths:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            continue
        for lineno, word, _code, _weight in data_rows(path):
            if word in banned:
                errors.append(f"{rel}:{lineno}: 已清理片段重新出现 {word!r}")
    return errors, len(banned)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hot-only", action="store_true", help="只检查热词状态与生成词典一致性")
    ap.add_argument("--entities-only", action="store_true", help="只检查实体词库并生成复核报表")
    args = ap.parse_args()
    errors = []
    if not args.entities_only:
        hot_errors, state_count, dict_count = audit_hot()
        errors.extend(hot_errors)
        print(f"热词一致性：状态 {state_count} 条，词典 {dict_count} 条，错误 {len(hot_errors)} 个")
    if not args.hot_only:
        entity_errors, review_count = audit_entities()
        errors.extend(entity_errors)
        print(f"实体词库检查：错误 {len(entity_errors)} 个；人工复核候选 {review_count} 条")
        deny_errors, banned_count = audit_denylist()
        errors.extend(deny_errors)
        print(f"已清理片段回归检查：禁用 {banned_count} 条，重现 {len(deny_errors)} 个")
        print(f"复核报告：{os.path.relpath(ENTITY_REVIEW, ROOT)}")
    for error in errors[:100]:
        print("[ERR]", error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
