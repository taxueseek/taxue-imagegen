#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""swap_text 域：后期换文案的守卫，以及 2026-11-04 实测踩到的四个缺陷。

测试刻意不依赖会话里的 Hy4 成品图：全部用合成图，换机 / CI 都能跑。
需要中文字体的断言在找不到字体时显式标注「未校验」，不假装通过。
"""
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from _harness import HERE, check, load

SCRIPT = os.path.join(HERE, "swap_text.py")


def _latin_font_path():
    """找一份一定存在的拉丁字体路径（PIL 自带的 DejaVuSans 通常可直接按名解析）。"""
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if os.path.isfile(p):
            return p
    try:
        return getattr(ImageFont.truetype("DejaVuSans.ttf", 20), "path", None)
    except OSError:
        return None


def _synthetic(path, with_text=True):
    """浅底 + 左侧纯黑主体块 + 右上朱红色块 + 右侧一行旧字。"""
    a = np.full((400, 800, 3), 240, dtype=np.uint8)
    a[40:60, 200:230] = (245, 71, 59)
    im = Image.fromarray(a)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 100, 300, 300], fill=(0, 0, 0))
    if with_text:
        ft = ImageFont.truetype(_latin_font_path(), 28)
        d.text((420, 180), "OLD SUBTITLE", font=ft, fill=(0, 0, 0))
    im.save(path)
    return path


def _cli(*args, cwd=None):
    env = dict(os.environ, TAXUE_LOG="0")
    return subprocess.run([sys.executable, SCRIPT] + list(args),
                          capture_output=True, text=True, env=env, cwd=cwd)


# ── 纯函数：不依赖中文字体 ──────────────────────────────────────────────

def test_swap_text_helpers():
    st = load("swap_text")

    check("parse_box 接受合法 bbox", st.parse_box("1,2,30,40") == (1, 2, 30, 40))
    try:
        st.parse_box("30,2,1,40")
        ok = False
    except ValueError:
        ok = True
    check("parse_box 拒绝反向 bbox", ok)

    # 坑①：强调必须按完整词，不能按「末三字」把「生产力」劈开
    idx = st.accent_indices("为真实生产力而生", "生产力")
    check("完整词强调命中 生产力 整段", idx == {3, 4, 5}, f"实际 {sorted(idx)}")
    check("完整词强调不劈词（末三字是 力而生，不是 生产力）",
          st.accent_indices("为真实生产力而生", "生产力") != {5, 6, 7})
    check("词不存在时不高亮任何字", st.accent_indices("为真实生产力而生", "不存在") == set())

    # 坑②：纯留白区不该被擦除动刀
    with tempfile.TemporaryDirectory() as td:
        p = _synthetic(os.path.join(td, "a.png"), with_text=True)
        arr = np.asarray(Image.open(p).convert("RGB")).astype(np.float32)
        check("has_text 认出有旧字的区域", st.has_text(arr, (410, 170, 660, 220)))
        check("has_text 认出纯留白（跳过擦除）",
              not st.has_text(arr, (410, 300, 660, 350)))

    # 颜色同源：合成图里墨色是纯黑、朱红是 (245,71,59)
    arr = np.full((100, 100, 3), 240, dtype=np.uint8)
    arr[10:20, 10:20] = (0, 0, 0)
    arr[30:40, 30:40] = (245, 71, 59)
    ink, accent = st.sample_colors(arr.astype(np.float32))
    check("墨色从底图采样（不硬编码）", max(ink) <= 20, f"ink={ink}")
    check("强调色从底图采样（不取过纯红点）",
          200 <= accent[0] <= 255 and 40 <= accent[1] <= 120,
          f"accent={accent}")

    check("intrudes 判定相交", st.intrudes((90, 10, 120, 20), (0, 0, 100, 100)))
    check("intrudes 判定不相交", not st.intrudes((101, 10, 120, 20), (0, 0, 100, 100)))
    check("intrudes 对空改动不误报", not st.intrudes(None, (0, 0, 100, 100)))


def test_swap_text_fit_font():
    """坑③ auto-fit 不越界；坑④ 竖排不受水平宽度影响。"""
    st = load("swap_text")
    fp = _latin_font_path()
    if not fp:
        check("fit_font（本机无可用字体，未校验）", True, "")
        return

    long_text = "A LONGER SUBTITLE"
    ft, tracking, size = st.fit_font(long_text, fp, (400, 100, 700, 180), "h", None)
    tw = sum(ft.getlength(c) for c in long_text) + tracking * (len(long_text) - 1)
    check("长文案 auto-fit 后不溢出 bbox 宽", tw <= 300 * 0.95, f"tw={tw:.0f}")
    check("长文案 auto-fit 字号确实被压小", size < int(80 * 0.72), f"size={size}")

    # 窄而高的 box：竖排应能用到接近 box 的高度，而不是被水平宽度压到 12px
    ftv, _, sizev = st.fit_font("ABCD", fp, (400, 50, 500, 350), "v", None)
    check("竖排 fit 不被水平宽度误缩", sizev >= 50, f"size_v={sizev}")
    check("竖排 fit 返回可用字体", ftv.size == sizev)


def test_swap_text_cli_guards():
    """CLI 契约：--help / --check / --protect 拒写码 / 默认不覆盖原图 / --json。"""
    r = _cli("--help")
    check("swap_text --help 可打印", r.returncode == 0 and "--box" in r.stdout,
          f"rc={r.returncode}")

    fp = _latin_font_path()
    if not fp:
        check("swap_text CLI（本机无可用字体，未校验）", True, "")
        return

    with tempfile.TemporaryDirectory() as td:
        src = _synthetic(os.path.join(td, "a.png"))
        before = open(src, "rb").read()

        r = _cli(src, "--text", "NEW TITLE", "--box", "410,170,660,220",
                 "--font", fp, "--check")
        check("--check 干跑成功", r.returncode == 0, f"rc={r.returncode} {r.stderr[:100]}")
        check("--check 不写文件", open(src, "rb").read() == before)
        check("--check 报告含保护区/改动量",
              "改动" in r.stdout and "bbox=" in r.stdout)

        r = _cli(src, "--text", "NEW TITLE", "--box", "200,170,660,220",
                 "--font", fp, "--protect", "0,0,300,400", "--check")
        check("--protect 越界拒写并返回码 1", r.returncode == 1,
              f"rc={r.returncode} {r.stderr[:100]}")
        check("拒写时不产生输出文件", len(os.listdir(td)) == 1,
              f"目录多了 {os.listdir(td)}")

        r = _cli(src, "--text", "NEW TITLE", "--box", "410,170,660,220",
                 "--font", fp, "--json")
        check("默认写出成功", r.returncode == 0, f"rc={r.returncode} {r.stderr[:100]}")
        check("原图未被覆盖", open(src, "rb").read() == before)
        clean = os.path.join(td, "_clean", "a.png")
        check("默认输出落 _clean/", os.path.isfile(clean))

        # --json 的 stdout 只有一行 JSON（提醒行在写出后另打，需取首行解析）
        line = next((l for l in r.stdout.splitlines() if l.strip().startswith("{")), None)
        check("--json 输出可解析且带 diff", line is not None and
              "diff" in json.loads(line), f"stdout={r.stdout[:120]}")


def test_swap_text_erase_removes_old_text():
    """replace 模式确实擦掉旧字；纯留白图则跳过擦除（改动量小一个量级）。"""
    st = load("swap_text")
    fp = _latin_font_path()
    if not fp:
        check("erase（本机无可用字体，未校验）", True, "")
        return

    with tempfile.TemporaryDirectory() as td:
        src = _synthetic(os.path.join(td, "a.png"), with_text=True)
        box = (410, 170, 660, 220)
        arr0 = np.asarray(Image.open(src).convert("RGB")).astype(np.float32)

        class Args:  # 最小参数对象，直接走 build() 不绕 CLI
            box, roi, mode, feather = "410,170,660,220", None, "replace", 6
            text, accent_word, font, weight, size = None, None, fp, "Regular", None
            layout, align, ink, accent = "h", "center", None, None

        out, meta = st.build(src, Args())
        arr1 = np.asarray(out).astype(np.float32)
        sub0, sub1 = arr0[170:220, 410:660], arr1[170:220, 410:660]
        dark0 = int((sub0.mean(2) < 150).sum())
        dark1 = int((sub1.mean(2) < 150).sum())
        check("replace 擦掉旧字（暗像素显著减少）", dark1 < dark0 * 0.1,
              f"dark {dark0} → {dark1}")
        check("erase_box 被记录", meta["erase_box"] is not None)

        blank = _synthetic(os.path.join(td, "b.png"), with_text=False)
        out2, meta2 = st.build(blank, Args())
        check("纯留白图跳过擦除", meta2["erase_box"] is None)
        check("跳过擦除后改动量远小于整块擦除",
              meta2["diff"]["pct"] < 0.1, f"pct={meta2['diff']['pct']}")


TESTS = (test_swap_text_helpers, test_swap_text_fit_font,
         test_swap_text_cli_guards, test_swap_text_erase_removes_old_text)
