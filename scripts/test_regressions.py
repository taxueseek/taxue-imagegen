#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_regressions.py — 回归测试入口（断言本体按被测域拆在 scripts/tests/）。

2026-09-18：单文件长到 1,304 行后按域拆成五个模块（preflight / fill_meta /
postcheck / dewm / 文档门禁）。拆分是纯搬运：断言逐字未改，只把 main() 的
手工调用清单改成「各域模块声明 TESTS，这里按序聚合」。

拆分时顺手修了两件事：
  1. test_preflight_quote_declaration（坑 5）此前定义了但 main() 漏接线，
     是一个**从未跑过**的回归测试——现已入列；
  2. 新增 test_skill_verify_consistency（父 SKILL.md §5 ↔ verify 子技能
     判定口径的一致性，见 tests/test_docs_gates.py 的 docstring）。

用法（契约不变，run_tests.sh 第 [4/8] 步与 CI 只认退出码）：
  python3 scripts/test_regressions.py      # 退出码 0=全过，1=有失败
  bash scripts/run_tests.sh                # 集成进总套件
"""
import _log
import os
import sys
import traceback

# 测试跑出来的调用不算「使用数据」。run_tests.sh 也设了同一个变量，这里再设一次是
# 为了「直接 python3 scripts/test_regressions.py」这条路径——本模块会 subprocess 起
# 几十个被测脚本，不掐掉就会往 usage.jsonl 里灌几十条噪声（子进程继承本进程环境）。
os.environ.setdefault("TAXUE_LOG", "0")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tests"))

import _harness  # noqa: E402
import test_compose_poster  # noqa: E402
import test_dewm  # noqa: E402
import test_docs_gates  # noqa: E402
import test_fill_meta  # noqa: E402
import test_imprint_fill  # noqa: E402
import test_postcheck  # noqa: E402
import test_preflight  # noqa: E402
import test_swap_text  # noqa: E402

# 运行顺序 = 被测链路：出稿 → 验收 → 去水印(含平台署名) → 后期排版/换文案 → 文档门禁
MODULES = (test_preflight, test_fill_meta, test_postcheck, test_dewm,
           test_imprint_fill, test_swap_text, test_compose_poster, test_docs_gates)


def main():
    # 没有 argparse 的入口脚本必须**自己认掉 -h/--help**：否则它被默默忽略并直接干活。
    # 本文件被忽略时 `--help` 会跑完整套回归（几百条断言）——问「怎么用」把活干了。
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__.strip())
        return 0
    print("== taxue-imagegen regression tests ==")
    for mod in MODULES:
        for fn in mod.TESTS:
            print(f"\n[{fn.__name__}]")
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                # 2026-09-18：只打 repr(e) 会让「归因到哪个函数」失真——异常可能来自
                # 被测函数之外的调用链（如 _harness），此时必须看堆栈才能定位。
                traceback.print_exc()
                _harness.check(f"{fn.__name__} 执行异常", False, repr(e))

    failed = [r for r in _harness._results if not r[0]]
    print(f"\n== summary: {len(_harness._results) - len(failed)}/{len(_harness._results)} passed ==")
    for _, label, why in failed:
        print(f"  FAIL {label}  <- {why}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_log.run("test_regressions", main))
