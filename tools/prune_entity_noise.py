# -*- coding: utf-8 -*-
"""按复核结论清理实体词库中「不可能是实体名」的片段。

只处理规则本身可证伪的情况，不做语义猜测：

地名库（term_place_wanxiang）：
  1. 动作/介词前缀短语：到/去/来/在/往 + 地名，删。
     这类词是「到枣庄」「去湘乡」这样的句子片段，地名本体另有条目。
  2. 疑问/指示填充：「很多县」「你们县」「每个社区」这类，
     含 很多/几个/其他/每个/某些/你们/我们/他们/咱们/两个/三个 等，删。
  3. 以「的」结尾的短语片段，删。

人名库（term_name_wanxiang）：
  1. 以语气助词「吗吧呢啊呀哦嘛」结尾的片段，人名不会这么收尾，删。

不删除真实地名/人名，例如 桃园区、大园区、来喜、井上圆了、耶律颇的。

用法：
  python tools/prune_entity_noise.py --dry-run   # 只报告命中
  python tools/prune_entity_noise.py             # 原地删除并输出统计
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PLACE = os.path.join(ROOT, "cn_dicts", "term_place_wanxiang.dict.yaml")
NAME = os.path.join(ROOT, "cn_dicts", "term_name_wanxiang.dict.yaml")
DENYLIST = os.path.join(ROOT, "data", "entity_denylist.tsv")

ACTION_PREFIX = ("到", "去", "来", "在", "往")
# 以动作字开头但本身是真实地名的，明确保留。
PREFIX_KEEP = ("来宾", "来安", "来广营", "来华", "在妙")
PLACE_FILLERS = (
    "很多", "几个", "其他", "每个", "某些", "你们", "我们", "他们", "咱们",
    "两个", "三个", "四个", "五个", "各区", "各大",
)
NAME_TAIL_PARTICLES = ("吗", "吧", "呢", "啊", "呀", "哦", "嘛")
# 逐条确认过、无法用规则表达的错误词条（重跑不会自动产生）。
JUNK_EXPLICIT = {"韩国国", "该县县", "不是正庄"}
ROW_RE = re.compile(r"^([^\t]+)\t")
CJK_RE = re.compile(r"^[\u3400-\u9fff]+$")


def read_lines(path):
    with open(path, encoding="utf-8") as f:
        return f.readlines()


def data_start(path, lines):
    for i, line in enumerate(lines):
        if line.strip() == "...":
            return i + 1
    raise SystemExit("%s 缺少 ..." % path)


def place_reason(word, wordset):
    if word in JUNK_EXPLICIT:
        return "逐条确认的错误词条"
    if word.startswith(PREFIX_KEEP):
        return None
    if len(word) >= 3 and word[0] in ACTION_PREFIX and CJK_RE.match(word):
        # 只有「去掉首字后仍是本词库里的地名」才算句子片段，例如 到枣庄→枣庄。
        if word[1:] in wordset:
            return "动作/介词短语片段"
        return None
    if word.endswith("的"):
        return "以「的」结尾的短语片段"
    for filler in PLACE_FILLERS:
        if filler in word:
            return "疑问/指示填充片段"
    return None


def name_reason(word, wordset):
    if word in JUNK_EXPLICIT:
        return "逐条确认的错误词条"
    if word.endswith(NAME_TAIL_PARTICLES):
        return "以语气助词结尾的片段"
    return None


def prune(path, judge):
    lines = read_lines(path)
    start = data_start(path, lines)
    wordset = set()
    for line in lines[start:]:
        m = ROW_RE.match(line)
        if m:
            wordset.add(m.group(1).strip())
    kept = lines[:start]
    removed = []
    for line in lines[start:]:
        if not line.strip() or line.startswith("#"):
            kept.append(line)
            continue
        m = ROW_RE.match(line)
        if not m:
            kept.append(line)
            continue
        word = m.group(1).strip()
        reason = judge(word, wordset)
        if reason is None:
            kept.append(line)
        else:
            removed.append((os.path.basename(path), word, reason))
    return kept, removed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    total = []
    for path, judge in ((PLACE, place_reason), (NAME, name_reason)):
        kept, removed = prune(path, judge)
        total.extend(removed)
        print("%-44s 命中 %5d 条" % (os.path.relpath(path, ROOT), len(removed)))
        for row in removed[:10]:
            print("    %s  (%s)" % (row[1], row[2]))
        if not args.dry_run and removed:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.writelines(kept)
            os.replace(tmp, path)

    print("合计 %d 条" % len(total))
    if args.dry_run:
        return 0

    rows, seen = [], set()
    if os.path.exists(DENYLIST):
        with open(DENYLIST, encoding="utf-8") as f:
            for line in f:
                if not line.strip() or line.startswith("#"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 3 and parts[1] not in seen:
                    seen.add(parts[1])
                    rows.append(tuple(parts))
    added = 0
    for row in total:
        if row[1] not in seen:
            seen.add(row[1])
            rows.append(row)
            added += 1

    with open(DENYLIST, "w", encoding="utf-8", newline="\n") as f:
        f.write("# 历次按复核规则删除的实体条目，用于回溯；勿当黑名单复用。\n")
        f.write("# 文件\t词条\t原因\n")
        for row in rows:
            f.write("\t".join(row) + "\n")
    print("记录：%s（本次新增 %d 条，累计 %d 条）"
          % (os.path.relpath(DENYLIST, ROOT), added, len(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
