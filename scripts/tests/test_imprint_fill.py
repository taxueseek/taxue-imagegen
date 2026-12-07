#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""imprint_fill 域：平台署名确定性填充路径的守卫（2026-11-04 实测修复）。

四个核心回归，都是真踩过的坑：
  · 贴画面边界不许羽化 —— 四边羽化会在最底几行把署名漏回来（实测 259 个亮像素）
  · 逐图取纸白 —— 同批图亮度差 9 级时，合并中位会把整块背景误判成亮字
  · ROI 含画面内容必须回退模型路径，绝不整块抹平
  · 默认输出不覆盖原图、--dry-run 不写文件、--help 能打印、--zoom 出目检裁片

测试全部用合成小图，不依赖会话里的 Hy4 成品，换机 / CI 都能跑。
"""
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

from _harness import HERE, check, load

SCRIPT = os.path.join(HERE, "dewm_imprint.py")
W, H = 320, 180


def _env():
    return {**os.environ, "TAXUE_LOG": "0"}


def _synthetic(path, bg=(240, 240, 238), with_content=False):
    """浅纸底 + 右下角贴到最底边的亮白署名块；可选在 ROI 内压一块墨黑笔画。"""
    rng = np.random.default_rng(7)
    a = np.empty((H, W, 3), np.float32)
    a[:] = np.asarray(bg, np.float32)
    a += rng.normal(0, 0.8, (H, W, 1)).astype(np.float32)   # 轻微纸纹
    x0, y0 = int(W * 0.82), int(H * 0.85)
    x1, y1 = W, H
    white = np.asarray(bg, np.float32) + 16
    # 两段署名都远离 ROI 的「内部羽化边」(上/左 12px)，其中一段贴到画面最底行
    a[y0 + 19:y1, x0 + 20:x0 + 50] = white
    a[y0 + 14:y0 + 17, x0 + 20:x0 + 45] = white
    if with_content:
        a[y0 + 5:y0 + 25, x0 + 5:x0 + 30] = (20, 20, 22)
    Image.fromarray(np.clip(a, 0, 255).round().astype(np.uint8)).save(path)
    return (x0, y0, x1, y1)


def _roi_arr(path, roi):
    x0, y0, x1, y1 = roi
    return np.asarray(Image.open(path).convert("RGB")).astype(np.float32)[y0:y1, x0:x1]


def _run(argv):
    return subprocess.run([sys.executable, SCRIPT, *argv],
                          capture_output=True, text=True, timeout=180, env=_env())


def test_fill_edge_weight():
    """贴画面边界的方向不羽化，内部边照常渐变。"""
    di = load("dewm_imprint")
    roi = (int(W * 0.82), int(H * 0.85), W, H)
    m = di.fill_edge_weight(H, W, roi, 12)
    hh, ww = roi[3] - roi[1], roi[2] - roi[0]
    yy, xx = np.mgrid[0:hh, 0:ww]
    old = np.clip(np.minimum.reduce(
        [yy, hh - 1 - yy, xx, ww - 1 - xx]).astype(np.float32) / 12, 0, 1)
    # 贴边方向不参与羽化；但上/左这两条「内部边」仍要羽化，否则接缝可见。
    # 所以判「贴底行的右段 / 贴右列的下段」，而不是整行整列。
    check("贴右边界那一列除上羽化带外恒为 1",
          float(m[12:, -1].min()) == 1.0, f"min={m[12:, -1].min()}")
    check("贴底边界那一行除左羽化带外恒为 1",
          float(m[-1, 12:].min()) == 1.0, f"min={m[-1, 12:].min()}")
    check("四边羽化的旧做法在贴底行确实把权重压到 0（复现缺陷）",
          float(old[-1, 12:].max()) < 1.0, f"old_max={old[-1, 12:].max()}")
    check("内部左上角仍从 0 起渐变（羽化没被整体关掉）",
          float(m[0, 0, 0]) == 0.0 and float(m[12, 12, 0]) == 1.0,
          f"m[0,0]={m[0,0,0]} m[12,12]={m[12,12,0]}")


def test_bottom_edge_watermark_is_fully_removed():
    """核心回归：四边羽化会漏回署名，贴边不羽化后亮像素必须归零。"""
    di = load("dewm_imprint")
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.png")
        roi = _synthetic(p)
        x0, y0, x1, y1 = roi
        hh, ww = y1 - y0, x1 - x0
        a = np.asarray(Image.open(p).convert("RGB")).astype(np.float32)
        region = a[y0:y1, x0:x1]
        bg = np.median(region.reshape(-1, 3), axis=0)
        patch = a[y0 - 16 - hh:y0 - 16, x0:x1].copy()

        yy, xx = np.mgrid[0:hh, 0:ww]
        edge_old = np.minimum.reduce([yy, hh - 1 - yy, xx, ww - 1 - xx]).astype(np.float32)
        m_old = np.clip(edge_old / 12, 0, 1)[..., None]
        out_old = patch * m_old + region * (1 - m_old)

        out_new, st = di.patch_fill(a.astype(np.uint8), roi, bg, 12, 16)
        check("判据前提：原图 ROI 里确实有亮白署名", di.bright_pixels(region, bg) > 100,
              f"bright={di.bright_pixels(region, bg)}")
        check("四边羽化在贴底署名上确实留残影（复现缺陷）",
              di.bright_pixels(out_old, bg) > 0,
              f"old_bright={di.bright_pixels(out_old, bg)}")
        check("贴边不羽化后亮像素归零", st["bright_after"] == 0,
              f"after={st['bright_after']}")
        check("patch_fill 返回 uint8 且尺寸不变",
              out_new.dtype == np.uint8 and out_new.shape == a.shape,
              f"dtype={out_new.dtype} shape={out_new.shape}")
        check("改动只落在 ROI 内（ROI 外逐位不变）",
              bool(np.array_equal(out_new[:y0], a.astype(np.uint8)[:y0])) and
              bool(np.array_equal(out_new[:, :x0], a.astype(np.uint8)[:, :x0])))


def test_per_image_paper_white():
    """同批图纸白差 9 级：合并取中位会把亮图整块背景误判成亮字。"""
    di = load("dewm_imprint")
    with tempfile.TemporaryDirectory() as d:
        # 真实事故是 3 张里 2 暗 1 亮：合并中位落在暗图，亮图整块背景被判成亮字。
        # 1 暗 1 亮的中位会卡在两族之间，复现不出来。
        p1 = os.path.join(d, "dark1.png")
        p2 = os.path.join(d, "bright.png")
        p3 = os.path.join(d, "dark2.png")
        roi1 = _synthetic(p1, bg=(233, 231, 228))
        roi2 = _synthetic(p2, bg=(242, 242, 239))
        roi3 = _synthetic(p3, bg=(233, 231, 228))
        s1, s2, s3 = (_roi_arr(p, r) for p, r in ((p1, roi1), (p2, roi2), (p3, roi3)))
        area = s2.shape[0] * s2.shape[1]
        merged = np.median(np.concatenate(
            [s.reshape(-1, 3) for s in (s1, s3, s2)]), axis=0)
        own2 = np.median(s2.reshape(-1, 3), axis=0)
        check("合并纸白会把较亮那张的整块背景误判成亮字（复现缺陷）",
              di.bright_pixels(s2, merged) > area * 0.5,
              f"merged_bright={di.bright_pixels(s2, merged)} area={area}")
        check("逐图取纸白后残留指示回到署名本身量级",
              di.bright_pixels(s2, own2) < area * 0.3,
              f"own_bright={di.bright_pixels(s2, own2)}")

        out = os.path.join(d, "out")
        r = _run([p1, p2, p3, "--out", out])
        nums = re.findall(r"\[fill\].*?亮像素\s+(\d+)\s+->\s+(\d+)", r.stdout)
        check("CLI 三张图都走填充路径", len(nums) == 3,
              f"rc={r.returncode} out={r.stdout[-200:]}")
        if len(nums) == 3:
            check("较亮那张的 bright_before 不是整块背景量级",
                  int(nums[1][0]) < area * 0.5,
                  f"bright_before={nums[1][0]} area={area}")
            check("三张去后亮像素都 <= 2（背景噪声）",
                  all(int(b) <= 2 for _, b in nums), f"nums={nums}")


def test_plain_bg_and_content_fallback():
    """ROI 有墨黑笔画时 auto 必须回退模型路径，且仍要产出文件。"""
    di = load("dewm_imprint")
    with tempfile.TemporaryDirectory() as d:
        clean = os.path.join(d, "clean.png")
        dirty = os.path.join(d, "dirty.png")
        roi_c = _synthetic(clean, with_content=False)
        roi_d = _synthetic(dirty, with_content=True)
        bg = np.median(_roi_arr(clean, roi_c).reshape(-1, 3), axis=0)
        check("纯留白 ROI 判为可整块填充", di.is_plain_bg(_roi_arr(clean, roi_c), bg))
        check("含墨黑笔画的 ROI 判为不可整块填充",
              not di.is_plain_bg(_roi_arr(dirty, roi_d), bg))

        out = os.path.join(d, "out")
        r = _run([dirty, "--out", out])
        produced = os.path.isdir(out) and os.listdir(out)
        check("auto 在含内容 ROI 上打印回退说明", "mode=model" in r.stdout,
              f"rc={r.returncode} out={r.stdout[-200:]}")
        check("回退后仍产出文件（不能靠不干活蒙混）", bool(produced))
        if produced:
            x0, y0, x1, y1 = roi_d
            before = _roi_arr(dirty, roi_d)
            after = _roi_arr(os.path.join(out, os.path.basename(dirty)), roi_d)
            dark_before = int((before.mean(2) < 100).sum())
            dark_after = int((after.mean(2) < 100).sum())
            check("ROI 内墨黑笔画没有被整块抹平",
                  dark_after > dark_before * 0.5,
                  f"dark {dark_before} -> {dark_after}")


def test_cli_contract():
    """--help / --dry-run / --mode model / --zoom / 不覆盖原图。"""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.png")
        _synthetic(p)
        before = open(p, "rb").read()

        r = _run(["--help"])
        check("--help 能打印且列出 --mode 与 --zoom",
              r.returncode == 0 and "--mode" in r.stdout and "--zoom" in r.stdout,
              f"rc={r.returncode} out={r.stdout[-160:]}")

        dry = os.path.join(d, "dry")
        r = _run([p, "--out", dry, "--dry-run"])
        check("--dry-run 不写出任何文件",
              r.returncode == 0 and not (os.path.isdir(dry) and os.listdir(dry)),
              f"rc={r.returncode}")

        # 裁片跟着 safe_target 与成品同目录；用独立 out 目录便于精确断言位置
        zout = os.path.join(d, "out")
        r = _run([p, "--out", zout, "--zoom"])
        zoom = os.path.join(zout, "_imprint_zoom.png")
        check("默认 auto 走填充路径且亮像素归零",
              r.returncode == 0 and "[fill]" in r.stdout and "-> 0" in r.stdout,
              f"rc={r.returncode} out={r.stdout[-200:]}")
        check("--zoom 产出目检裁片", os.path.isfile(zoom))
        if os.path.isfile(zoom):
            im = Image.open(zoom)
            roi = (int(W * 0.82), int(H * 0.85), W, H)
            expect = ((roi[2] - roi[0]) * 4, (roi[3] - roi[1]) * 8 + 8)
            check("目检裁片尺寸为 4 倍上下拼接", im.size == expect,
                  f"size={im.size} expect={expect}")

        # 覆盖守卫：--out 就是源目录时，safe_target 会重定向，原图必须逐字节不变
        _run([p, "--out", d])
        check("--out 传源目录时原图字节未变（覆盖守卫）",
              open(p, "rb").read() == before)

        model_out = os.path.join(d, "model")
        r = _run([p, "--out", model_out, "--mode", "model"])
        check("--mode model 强制旧路径（不打 [fill]）",
              r.returncode == 0 and "[fill]" not in r.stdout,
              f"rc={r.returncode} out={r.stdout[-160:]}")


TESTS = [test_fill_edge_weight, test_bottom_edge_watermark_is_fully_removed,
         test_per_image_paper_white, test_plain_bg_and_content_fallback,
         test_cli_contract]
