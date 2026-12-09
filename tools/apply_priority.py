# -*- coding: utf-8 -*-
"""让“日常用语”在同码竞争里排在前面。

背景：base/ext/8105 是白霜按真实语料算出来的词频（×20 对齐到百万级），
而梗词、热词、术语、人名、地名等词库是“按分类固定给一段高权重”。
分类权重不看真实频率，于是同码时经常把日常词挤到第 2 位以后
（打 `xpxp` 出「谢燮」、打 `icui` 出「超时」、打 `dsxi` 出「董袭」）。

规则（只降不升，幂等）：
  同一个编码里，只要 base 系词库有词、且它的权重 ≥ 该音节数 base 权重的 p90，
  那么其余词库在该编码下的词条，权重一律压到该日常词的 90% 以下。

两个例外：
  1. term_life（校园/职场/生活用语，本身就是日常词）不参与压制；
  2. 地名人名类词库（PROPER）里，白霜语料本身就给了 ≥ 5000 权重的词不压制——
     白霜的专名词频虽然偏低，但只要不是凑数值，就说明它认识这个词
     （「上海」41,220、「北京」455,780），压下去反而会把「上海」挤到「伤害」后面。

不参与压制：
  - base/ext/8105（基准词库）
  - term_life、others

用法：
  python tools/apply_priority.py            # 原地压低
  python tools/apply_priority.py --check    # 只检查，有违规返回 1（CI 用）
  python tools/apply_priority.py --dry-run  # 只报告会改多少条
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DICT_DIR = os.path.join(ROOT, "cn_dicts")
BASE_NAMES = {"8105", "base", "ext"}
NO_CAP = set()  # term_life 原先豁免；现在同码有常用 base 词时也要让位（常用词优先）
IGNORE = {"others"}
# 地名人名：白霜语料已给出 ≥ PROP_EXEMPT 权重的，尊重它自己的词频
PROPER = {
    "term_place_cn", "term_place_world", "term_place_wanxiang", "term_name_wanxiang",
    "cell_place", "cell_geo", "cell_history",
}
PROP_EXEMPT = 5000
QUANTILE = 0.90
CAP_RATIO = 0.90
# 同码里 base 词权重 ≥ 此值即视为“常用词”，分层词不得压过它
COMMON_MIN = 100000


def read_rows(path):
    rows, started, head_end = [], False, 0
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    for i, line in enumerate(lines):
        if not started:
            if line.strip() == "...":
                started = True
                head_end = i + 1
            continue
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 3:
            continue
        try:
            rows.append((parts[0], parts[1], int(parts[2])))
        except ValueError:
            pass
    return lines, head_end, rows


def load_base():
    base = []
    for name in BASE_NAMES:
        _, _, rows = read_rows(os.path.join(DICT_DIR, name + ".dict.yaml"))
        base += rows
    by_syll = {}
    for _, code, wt in base:
        by_syll.setdefault(len(code.split()), []).append(wt)
    p90 = {k: sorted(v)[min(len(v) - 1, int(len(v) * QUANTILE))] for k, v in by_syll.items()}
    best = {}
    for word, code, wt in base:
        cur = best.get(code)
        if cur is None or wt > cur[0]:
            best[code] = (wt, word)
    # 词 -> base 里给过的最大权重，用于专名豁免
    word_wt = {}
    for word, code, wt in base:
        if wt > word_wt.get(word, 0):
            word_wt[word] = wt
    return p90, best, word_wt


def cap_for(word, code, wt, p90, best, word_wt, name):
    """返回该词条应被压到的权重；不需要压就返回 None。"""
    b = best.get(code)
    if not b:
        return None
    bwt, bword = b
    # 常用词优先：同码有一个常用 base 词（权重 ≥ COMMON_MIN），分层词不得压过它。
    # 白霜专名豁免只用于“没有更常用的同码词”的情况，避免专名挤掉常用词。
    if bword != word and bwt >= COMMON_MIN and wt > bwt:
        return max(1, int(bwt * CAP_RATIO))
    if name in PROPER and word_wt.get(word, 0) >= PROP_EXEMPT:
        return None
    if bwt < p90.get(len(code.split()), 0):
        return None
    cap = max(1, int(bwt * CAP_RATIO))
    if wt <= cap:
        return None
    return cap


def process(check=False, dry=False):
    p90, best, word_wt = load_base()
    targets = []
    for fn in sorted(os.listdir(DICT_DIR)):
        if not fn.endswith(".dict.yaml"):
            continue
        name = fn[: -len(".dict.yaml")]
        if name in BASE_NAMES or name in NO_CAP or name in IGNORE:
            continue
        targets.append(fn)

    total_changed = 0
    per_file = {}
    for fn in targets:
        path = os.path.join(DICT_DIR, fn)
        lines, head_end, rows = read_rows(path)
        changed = 0
        new_lines = []
        idx = 0
        for i, line in enumerate(lines):
            if i < head_end or not line.strip() or line.startswith("#"):
                new_lines.append(line)
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3 or idx >= len(rows):
                new_lines.append(line)
                continue
            word, code, wt = rows[idx]
            idx += 1
            cap = cap_for(word, code, wt, p90, best, word_wt, fn[: -len(".dict.yaml")])
            if cap is None:
                new_lines.append(line)
                continue
            changed += 1
            new_lines.append("%s\t%s\t%d\n" % (word, code, cap))
        if changed:
            per_file[fn] = changed
            total_changed += changed
            if not check and not dry:
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.writelines(new_lines)
                os.replace(tmp, path)
    return total_changed, per_file


def run():
    """给 gen_meme / gen_terms / gen_hot 在结尾调用：重建完立刻压制，保证提交的词库是压过的。"""
    n, per_file = process()
    if n:
        print("日常词优先：同码压制 %d 条" % n)
    return n


def main():
    check = "--check" in sys.argv
    dry = "--dry-run" in sys.argv
    n, per_file = process(check=check, dry=dry)
    if check:
        if n:
            print("仍有 %d 条非日常词压过日常词，请运行 python tools/apply_priority.py" % n)
            for k, v in sorted(per_file.items(), key=lambda kv: -kv[1])[:12]:
                print("  %-32s %5d" % (k, v))
            return 1
        print("priority 检查通过：没有非日常词压过日常词")
        return 0
    if dry:
        print("将调整 %d 条：" % n)
        for k, v in sorted(per_file.items(), key=lambda kv: -kv[1]):
            print("  %-32s %5d" % (k, v))
        return 0
    print("已调整 %d 条：" % n)
    for k, v in sorted(per_file.items(), key=lambda kv: -kv[1]):
        print("  %-32s %5d" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
