#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compose_poster 域：阶段二确定性排版（100:22:12、hybrid 擦除底框、安全区探测、保护区守卫）。"""
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw

from _harness import HERE, check, load


def test_compose_poster_modes_and_guards():
    cp = load("compose_poster")
    cp_py = os.path.join(HERE, "compose_poster.py")

    with tempfile.TemporaryDirectory() as d:
        # 1. 构造含底部安全区与上方主体块的人造底图（400x600）
        canvas_p = os.path.join(d, "canvas.png")
        im = Image.new("RGB", (400, 600), (252, 252, 252))
        dr = ImageDraw.Draw(im)
        dr.rectangle([60, 150, 340, 470], fill=(25, 35, 50))
        im.save(canvas_p)

        arr = np.asarray(im).astype(np.float32)
        det_y = cp.detect_clean_bottom_y(arr)
        check("detect_clean_bottom_y 准确探测主体底缘",
              det_y is not None and 468 <= det_y <= 476, f"det_y={det_y}")

        # standard 模式：三行排版、绝不覆盖原图、比例近 100:22:12
        out_std = os.path.join(d, "std_out.png")
        r1 = subprocess.run(
            [sys.executable, cp_py, canvas_p, "--mode", "standard",
             "--title", "TRANSIT", "--cn", "所有人都在等同一班车",
             "--sub", "waiting for the same arrival", "--out", out_std, "--json"],
            capture_output=True, text=True,
        )
        check("standard 模式正常执行退出 0", r1.returncode == 0 and os.path.isfile(out_std),
              f"rc={r1.returncode} err={r1.stderr[:140]}")
        if r1.returncode == 0:
            import json
            meta = json.loads(r1.stdout)
            sizes = [ln["size"] for ln in meta["lines"]]
            check("standard 三行字号严格递减且主/中比例贴近 100:22",
                  len(sizes) == 3 and sizes[0] > sizes[1] > sizes[2]
                  and 0.18 <= sizes[1] / sizes[0] <= 0.26,
                  f"sizes={sizes}")
            check("standard 自动避开主体区域（band_y0 > 470）",
                  meta["band_y0"] > 470, f"band_y0={meta['band_y0']}")

        # 2. hybrid + --erase-bottom：构造底带带横框线的图，验证整条框线被彻底擦除且 22:12 排版
        cn_p = os.path.join(d, "cn_box.png")
        cim = Image.new("RGB", (400, 600), (244, 241, 234))
        cdr = ImageDraw.Draw(cim)
        cdr.rectangle([120, 180, 280, 440], fill=(20, 20, 20))
        cdr.line([(20, 505), (380, 505)], fill=(15, 15, 15), width=3)  # 待擦旧框线
        cim.save(cn_p)

        out_hyb = os.path.join(d, "hyb_out.png")
        r2 = subprocess.run(
            [sys.executable, cp_py, cn_p, "--mode", "hybrid", "--font-style", "serif",
             "--erase-bottom", "--band-y0", "500", "--cn", "燈下獨坐", "--sub", "靜夜",
             "--out", out_hyb, "--json"],
            capture_output=True, text=True,
        )
        check("hybrid + --erase-bottom 执行成功", r2.returncode == 0 and os.path.isfile(out_hyb),
              f"rc={r2.returncode} err={r2.stderr[:140]}")
        if os.path.isfile(out_hyb):
            after = np.asarray(Image.open(out_hyb).convert("RGB"))
            # 原横线两端（左 x=25..60）不应残留深色像素
            left_seam = after[504:508, 25:60].mean()
            check("erase-bottom 彻底清除 y>=band_y0 的旧框线", left_seam > 220,
                  f"left_seam_mean={left_seam:.1f}")

        # 3. --protect 越界拒写（退出码 1 且不生成文件）
        out_blk = os.path.join(d, "blocked.png")
        r3 = subprocess.run(
            [sys.executable, cp_py, canvas_p, "--mode", "standard",
             "--title", "TRANSIT", "--cn", "测试", "--sub", "test",
             "--protect", "0,450,400,600", "--out", out_blk],
            capture_output=True, text=True,
        )
        check("--protect 越界拒写返回码 1 且不落地文件",
              r3.returncode == 1 and not os.path.exists(out_blk),
              f"rc={r3.returncode} exists={os.path.exists(out_blk)}")


TESTS = [test_compose_poster_modes_and_guards]
