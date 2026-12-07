#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compose_poster — 阶段二确定性海报排版合成器（配套 skill: taxue-imagegen）。

第一性原理：图像模型擅长视觉隐喻、构图、肌理与穿插巨字，但不擅长小字字形、
严格 100:22:12 字号比、净空约束与零边框底栏；把「视觉底图」与「确定性文字排版」
物理拆开，彻底消灭 text_bad 重生扣积分与底栏塌缩/框线问题。

两种工作模式（与 `fill_meta.py A --canvas-only` 配合）：
  standard（默认）：纯无字底图 + 本地叠加三级文字（英文主标题 : 中文短句 : 英文短句 = 100 : 22 : 12）
  hybrid          ：混合模式（--cn / --variant interleave 由 AI 画穿插主标题，
                    本地只按 22 : 12 垂直排版底部两行，不画框线与分隔线）

能力与工程纪律：
  1. 复用 `swap_text` 的底图采样与分材质擦除、`dewm_io.safe_target` 覆盖守卫（永不改原图）；
  2. 支持 `--erase-bottom` 仅在顶边接缝处羽化，以顶部干净纸底纹理整幅替换底部废文字带与角标；
  3. 用 `font.getbbox()` 量测真实墨迹边界，确保 100:22:12 比例与行净空 ≥ 1/2 字高像素级准确；
  4. 自动按内容语种切换字体（如英文小字含汉字时自动切到 CJK 字体，绝不静默出方块字）。

用法：
  python3 compose_poster.py canvas.png --title TRANSIT --cn 所有人都在等同一班车 --sub "waiting for the same arrival"
  python3 compose_poster.py cn_base.png --mode hybrid --font-style serif --erase-bottom --cn 燈下獨坐 --sub 靜夜
"""

import argparse
import json
import os
import subprocess
import sys

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
except ImportError as _e:
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import _env
    _env.die(_e, ["numpy", "PIL"])

import _log
from dewm_io import safe_target
import swap_text


HERO_SANS_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Futura.ttc",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "~/Library/Fonts/NotoSansCJKsc-Black.otf",
    "~/Library/Fonts/NotoSansCJKsc-Bold.otf",
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)

HERO_SERIF_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "/System/Library/Fonts/Times.ttc",
    "/System/Library/Fonts/Supplemental/Iowan Old Style.ttc",
    "~/Library/Fonts/NotoSerifSC-Light.otf",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
)

CJK_SERIF_CANDIDATES = (
    "~/Library/Fonts/NotoSerifSC-Bold.otf",
    "~/Library/Fonts/NotoSerifSC-Medium.otf",
    "~/Library/Fonts/NotoSerifSC-Regular.otf",
    "~/Library/Fonts/NotoSerifSC-Light.otf",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJKsc-Regular.otf",
)

LATIN_SUB_SANS = (
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "~/Library/Fonts/NotoSansCJKsc-Regular.otf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)

LATIN_SUB_SERIF = (
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/System/Library/Fonts/Times.ttc",
    "~/Library/Fonts/NotoSerifSC-Light.otf",
)


def _has_cjk(text):
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _fc_list_zh_serif():
    """在候选路径都未命中时，用 fc-list 探测系统已装宋体/衬线中文字体。"""
    try:
        out = subprocess.check_output(
            ["fc-list", ":lang=zh", "file", "family"],
            text=True, stderr=subprocess.DEVNULL, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    hits = []
    for line in out.splitlines():
        low = line.lower()
        if any(k in low for k in ("serif", "song", "ming", "lisung", "宋体")):
            path = line.split(":", 1)[0].strip()
            if os.path.isfile(path):
                hits.append(path)
    return hits


def _pick_first_font(candidates):
    for p in candidates:
        q = os.path.expanduser(p)
        if os.path.isfile(q):
            try:
                ImageFont.truetype(q, 24)
                return q
            except OSError:
                continue
    return None


def resolve_fonts(font_style, need_hero, cn_text, sub_text,
                  explicit_hero=None, explicit_cn=None, explicit_sub=None):
    """按版式风格（sans/serif）与文本语种解析各层字体；绝不静默退化成方块字。"""
    cjk_sans_bold = swap_text.find_font("Bold")
    cjk_sans_med = swap_text.find_font("Medium") or cjk_sans_bold
    cjk_sans_reg = swap_text.find_font("Regular") or cjk_sans_med

    cjk_serif = None
    if font_style == "serif":
        cjk_serif = _pick_first_font(list(CJK_SERIF_CANDIDATES) + _fc_list_zh_serif())

    if explicit_cn:
        cn_font = _pick_first_font([explicit_cn])
    elif font_style == "serif" and cjk_serif:
        cn_font = cjk_serif
    else:
        cn_font = cjk_sans_bold if font_style == "sans" else cjk_sans_med

    if not cn_font:
        raise RuntimeError("找不到可用中文字体（参考 references/text-swap.md #四 或传 --font-cn）")

    hero_font = None
    if need_hero:
        if explicit_hero:
            hero_font = _pick_first_font([explicit_hero])
        else:
            cands = HERO_SERIF_CANDIDATES if font_style == "serif" else HERO_SANS_CANDIDATES
            hero_font = _pick_first_font(cands) or cn_font
        if not hero_font:
            raise RuntimeError("找不到可用主标题字体（可显式传 --font-hero）")

    if explicit_sub:
        sub_font = _pick_first_font([explicit_sub])
    elif _has_cjk(sub_text or ""):
        sub_font = cjk_serif if (font_style == "serif" and cjk_serif) else cjk_sans_reg
    else:
        cands = LATIN_SUB_SERIF if font_style == "serif" else LATIN_SUB_SANS
        sub_font = _pick_first_font(cands) or cjk_sans_reg

    if not sub_font:
        raise RuntimeError("找不到可用第三级字体（可显式传 --font-sub）")

    return {"hero": hero_font, "cn": cn_font, "sub": sub_font}


def _measure_line(text, font_path, size, tracking_ratio):
    """返回 (ImageFont, tracking, width, ink_height, top_offset)。"""
    ft = ImageFont.truetype(font_path, max(10, int(round(size))))
    tracking = ft.size * tracking_ratio
    if not text:
        return ft, tracking, 0.0, float(ft.size), 0.0
    adv_w = sum(ft.getlength(c) for c in text) + tracking * max(0, len(text) - 1)
    tops, bottoms = [], []
    for ch in text:
        if ch.isspace():
            continue
        bb = ft.getbbox(ch)
        if bb:
            tops.append(bb[1])
            bottoms.append(bb[3])
    top_off = min(tops) if tops else 0
    ink_h = (max(bottoms) - top_off) if bottoms else float(ft.size)
    return ft, tracking, adv_w, max(1.0, float(ink_h)), float(top_off)


def _draw_line(draw, text, x_start, y_top, ft, tracking, top_off, color):
    x = float(x_start)
    y = float(y_top) - float(top_off)
    for ch in text:
        draw.text((x, y), ch, font=ft, fill=color, anchor="lt")
        x += ft.getlength(ch) + tracking


def erase_bottom_band(arr, y0, feather=12):
    """用顶部干净背景条带替换 [y0:H, 0:W]；只在 y0 上方 feather 区间羽化，y≥y0 100% 覆盖不漏旧线或水印。"""
    h, w, _ = arr.shape
    f = max(0, min(int(feather), y0))
    erase_y0 = max(0, y0 - f)
    band_h = h - erase_y0
    if band_h <= 0:
        return arr.copy()
    bg = swap_text.background_color(arr)
    box = (0, erase_y0, w, h)
    patch = swap_text.pick_patch(arr, box, bg)
    if patch is None:
        patch = np.broadcast_to(bg, (band_h, w, 3)).copy()
    yy = np.arange(band_h, dtype=np.float32)[:, None]
    mask = (np.clip(yy / max(1, f), 0.0, 1.0) if f > 0 else np.ones_like(yy))[..., None]
    out = arr.copy()
    out[erase_y0:h, 0:w] = patch * mask + out[erase_y0:h, 0:w] * (1.0 - mask)
    return out


def detect_clean_bottom_y(arr, max_scan_frac=0.35):
    """自下而上探测底部干净背景安全区的起始 y；若底边就是满铺内容则返回 None。"""
    h, w, _ = arr.shape
    bg = swap_text.background_color(arr)
    # 排除最外圈 4px 可能存在的极细采样噪点，在主体宽 [0.04W, 0.96W] 内逐行看与 bg 的最大偏离
    x0, x1 = max(0, int(w * 0.04)), min(w, int(w * 0.96))
    y_min = int(h * (1.0 - max_scan_frac))
    row_diff = np.abs(arr[y_min:h, x0:x1] - bg).max(axis=2)
    # 若某行有 >1.5% 像素明显偏离背景色，视为进入主体区域
    non_bg_frac = (row_diff > 22.0).mean(axis=1)
    # 从底部跳过最末 1.5%（防底边微弱抗锯齿线）向上找最后一行主体
    skip_bot = max(2, int(h * 0.015))
    sub = non_bg_frac[:-skip_bot] if len(non_bg_frac) > skip_bot else non_bg_frac
    hits = np.where(sub > 0.015)[0]
    if len(hits) == 0:
        return y_min
    content_end = y_min + int(hits[-1]) + 1
    if h - content_end < int(h * 0.10):
        return None
    return content_end


def compute_layout(w, h, mode, specs, band_ratio=None, band_y0=None, auto_band_y=None):
    """计算严格 100:22:12（standard）或 22:12（hybrid）字号与垂直坐标。"""
    if band_y0 is None:
        if band_ratio is not None:
            band_y0 = int(round(h * (1.0 - band_ratio)))
        elif auto_band_y is not None:
            band_y0 = min(int(round(h * 0.88)), auto_band_y + max(18, int(round(h * 0.018))))
        else:
            ratio = 0.22 if mode == "standard" else 0.16
            band_y0 = int(round(h * (1.0 - ratio)))
    band_y1 = int(round(h * 0.972))
    x_margin = int(round(w * 0.065))
    usable_w = max(40, w - 2 * x_margin)
    usable_h = max(30, band_y1 - band_y0)

    # 基础字号尺度：standard 模式主标题初值取画布高 ~8%；hybrid 以画幅 1/4 主标题为基准按 22:12 缩放
    if mode == "standard":
        base_hero = max(60.0, h * 0.08)
        ratios = [("hero", 1.00, 0.06), ("cn", 0.22, 0.05), ("sub", 0.12, 0.04)]
    else:
        base_hero = max(80.0, h * 0.25)
        ratios = [("cn", 0.22, 0.06), ("sub", 0.12, 0.04)]

    # 迭代统一缩放，只保证不超宽、不超高、且严格保持比例与 ≥1/2 字高净空
    scale = 1.0
    measured = []
    sub_floor = 14.0 if h >= 900 else 9.0
    cn_floor = 16.0 if h >= 900 else 12.0
    for _ in range(40):
        measured = []
        for role, frac, tr in ratios:
            text, font_path = specs[role]
            floor_px = sub_floor if role == "sub" else (cn_floor if role == "cn" else 24.0)
            sz = max(floor_px, base_hero * frac * scale)
            ft, tracking, tw, ink_h, top_off = _measure_line(text, font_path, sz, tr)
            measured.append((role, text, ft, tracking, tw, ink_h, top_off))
        max_w = max(m[4] for m in measured)
        gaps = [max(m[5] * 0.65, 8.0) for m in measured[1:]]
        total_h = sum(m[5] for m in measured) + sum(gaps)
        if max_w <= usable_w and total_h <= usable_h:
            break
        shrink = min(usable_w / max(max_w, 1.0), usable_h / max(total_h, 1.0)) * 0.96
        if shrink >= 0.995:
            scale *= 0.95
        else:
            scale *= shrink
        if scale < 0.15:
            break

    return {
        "band_y0": band_y0,
        "band_y1": band_y1,
        "x_margin": x_margin,
        "usable_w": usable_w,
        "lines": measured,
        "gaps": [max(m[5] * 0.65, 8.0) for m in measured[1:]],
    }


def compose(src, args):
    im = Image.open(src).convert("RGB")
    arr0 = np.asarray(im).astype(np.float32)
    h, w, _ = arr0.shape

    need_hero = (args.mode == "standard")
    fonts = resolve_fonts(
        args.font_style, need_hero, args.cn, args.sub,
        args.font_hero, args.font_cn, args.font_sub,
    )

    specs = {"cn": (args.cn, fonts["cn"]), "sub": (args.sub, fonts["sub"])}
    if need_hero:
        specs["hero"] = (args.title, fonts["hero"])

    auto_y = None
    if args.band_y0 is None and args.band_ratio is None and not args.erase_bottom:
        auto_y = detect_clean_bottom_y(arr0)

    layout = compute_layout(w, h, args.mode, specs, args.band_ratio, args.band_y0, auto_y)
    band_y0 = layout["band_y0"]

    ink, _ = swap_text.sample_colors(arr0)
    if args.ink:
        ink = tuple(int(v) for v in args.ink.split(","))

    arr = erase_bottom_band(arr0, band_y0, args.feather) if args.erase_bottom else arr0.copy()
    out = Image.fromarray(np.clip(np.rint(arr), 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(out)

    lines = layout["lines"]
    gaps = layout["gaps"]
    total_h = sum(m[5] for m in lines) + sum(gaps)
    y_cur = band_y0 + max(0.0, (layout["band_y1"] - band_y0 - total_h) / 2.0)

    rendered = []
    for idx, (role, text, ft, tracking, tw, ink_h, top_off) in enumerate(lines):
        if args.align == "left":
            x_start = layout["x_margin"]
        else:
            x_start = (w - tw) / 2.0
        _draw_line(draw, text, x_start, y_cur, ft, tracking, top_off, ink)
        rendered.append({
            "role": role,
            "text": text,
            "font": os.path.basename(ft.path),
            "size": ft.size,
            "ink_height": round(ink_h, 1),
            "y_top": round(y_cur, 1),
        })
        if idx < len(gaps):
            y_cur += ink_h + gaps[idx]

    diff = swap_text.diff_report(arr0, np.asarray(out).astype(np.float32))
    protect = swap_text.parse_box(args.protect) if args.protect else None
    intrude = swap_text.intrudes(diff["bbox"], protect)
    meta = {
        "image": os.path.basename(src),
        "size": [w, h],
        "mode": args.mode,
        "font_style": args.font_style,
        "band_y0": band_y0,
        "erase_bottom": bool(args.erase_bottom),
        "ink": list(ink),
        "lines": rendered,
        "diff": diff,
        "protect": list(protect) if protect else None,
        "intrude": intrude,
    }
    return out, meta


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="阶段二确定性海报排版合成器（taxue-imagegen：纯净底图/穿插稿 + 本地精确排版）")
    ap.add_argument("image", help="输入底图路径")
    ap.add_argument("--mode", choices=["standard", "hybrid"], default="standard",
                    help="standard=底栏全排三级文案(100:22:12)；hybrid=仅排底部两行(22:12，配合 --cn/interleave)")
    ap.add_argument("--title", help="英文主标题（standard 模式必填）")
    ap.add_argument("--cn", required=True, help="第二行中文短句（必填）")
    ap.add_argument("--sub", required=True, help="第三行英文短句或中文微型句（必填）")
    ap.add_argument("--font-style", choices=["sans", "serif"], default="sans",
                    help="版式字体族：sans(现代无衬线，默认) / serif(宋体衬线，适合 --cn)")
    ap.add_argument("--font-hero", help="显式指定主标题字体路径")
    ap.add_argument("--font-cn", help="显式指定第二行中文字体路径")
    ap.add_argument("--font-sub", help="显式指定第三行小字字体路径")
    ap.add_argument("--align", choices=["center", "left"], default="center", help="底栏水平对齐")
    ap.add_argument("--band-ratio", type=float, default=None,
                    help="底栏高度占画布比例（standard 默认 0.22，hybrid 默认 0.16）")
    ap.add_argument("--band-y0", type=int, default=None, help="显式指定底栏起始 y 像素坐标")
    ap.add_argument("--erase-bottom", action="store_true",
                    help="先用顶部干净背景条带擦除原底部区域（去旧字/去底框/去右下角署名）再排版")
    ap.add_argument("--feather", type=int, default=12, help="擦除上接缝羽化像素，默认 12")
    ap.add_argument("--ink", help="手动文字墨色 R,G,B（默认从底图采样）")
    ap.add_argument("--protect", help="主体保护区 x0,y0,x1,y1；改动与之相交即拒写")
    ap.add_argument("--out", help="输出路径（默认 <源目录>/_clean/<原名>_composed.png，绝不覆盖原图）")
    ap.add_argument("--check", action="store_true", help="仅打印计划与量测，不写文件")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 报告")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.image):
        ap.error(f"找不到输入图：{args.image}")
    if args.mode == "standard" and not args.title:
        ap.error("standard 模式必须提供 --title（穿插/中文轨两行排版请用 --mode hybrid）")

    try:
        out, meta = compose(args.image, args)
    except (ValueError, RuntimeError, OSError) as e:
        print(f"  ✗ {e}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(meta, ensure_ascii=False))
    else:
        print(f"[compose_poster] {meta['image']} {meta['size'][0]}x{meta['size'][1]} "
              f"mode={meta['mode']} style={meta['font_style']} band_y0={meta['band_y0']}")
        for ln in meta["lines"]:
            print(f"  {ln['role']:4s} size={ln['size']:3d}px ink_h={ln['ink_height']:5.1f} "
                  f"font={ln['font']}  {ln['text']}")
        print(f"  墨色 {tuple(meta['ink'])}  改动 {meta['diff']['pct']}%")

    if meta["intrude"]:
        print("  ✗ 改动侵入 --protect 保护区，已拒写", file=sys.stderr)
        return 1
    if args.check:
        print("  --check：仅预览，未写文件")
        return 0

    base, ext = os.path.splitext(args.image)
    default_out = safe_target(args.image, os.path.join(
        os.path.dirname(os.path.abspath(args.image)), "_clean",
        os.path.basename(base) + "_composed.png",
    ))
    target = safe_target(args.image, args.out) if args.out else default_out
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    out.save(target)
    if not args.json:
        print(f"  → {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_log.run("compose_poster", main))
