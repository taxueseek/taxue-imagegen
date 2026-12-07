#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""swap_text — 在本技能出的成品图上「换文案」：擦旧字 + 本地字体重排，不重生、不花积分。

【补的是哪个缺口】
SKILL.md #3 步 4 写着「精确文字两轮仍错 → 后期排版补字」，此前 `scripts/` 里
没有任何脚本实现它，这条兜底指令一直是悬空的。而精确字形（尤其中文 / 数字 /
字序）交给图像模型本来就不可靠：笔画错乱、字序颠倒、伪字。本脚本把它落成
确定性工具——**不重出图**，所以已验收的主体一笔不动，也不再扣积分。

【五条硬纪律】
1. **永不覆盖原图**：输出路径一律过 `dewm_io.safe_target`，默认落 `_clean/`。
2. **不引入第四种颜色**：墨色与强调色都从底图采样，不硬编码色值。
3. **只在给定 bbox 内动笔**：`--protect` 可声明主体保护区，改动与之相交即拒写。
4. **强调按完整词匹配**：`--accent-word 生产力` 只给完整词上色，绝不把词从
   中间劈成「生产」+「力」（2026-11-04 实测踩过）。
5. **不猜字体路径**：按候选表逐台探测，找不到就报错说人话，不静默退化成方块字。

【两种模式】
  replace(默认) 先用「分材质填充」擦掉 bbox 内旧字（坑 35 的手法），再写新文案；
  add           只叠加，适用于本来就是纯留白的区域。

【典型用法】
  # 先看计划，不写文件
  python3 scripts/swap_text.py a.png --text "为真实生产力而生" \\
      --box 1120,405,1490,505 --accent-word 生产力 --protect 0,0,1100,864 --check
  # 确认后写出（默认 _clean/a.png），随后照常跑 postcheck.py 复检
  python3 scripts/swap_text.py a.png --text "..." --box 1120,405,1490,505 --out b.png

依赖：pillow + numpy；路径守卫复用 `dewm_io`（技能全局依赖，见 requirements.txt）。
换机 / 换宿主时字体候选见 `references/text-swap.md` #三，别照抄别人的绝对路径（#7 硬规则 4）。
"""

import argparse
import json
import os
import sys

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
except ImportError as _e:          # 缺依赖时说人话，别甩 traceback（见 scripts/_env.py）
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import _env
    _env.die(_e, ["numpy", "PIL"])

import _log
from dewm_io import safe_target

INK_FALLBACK = (17, 19, 24)        # #111318，模板默认墨色
ACCENT_FALLBACK = (224, 68, 43)    # #E0442B，模板默认朱红

# 跨平台候选：先用户装的思源黑体（字重齐、与几何无衬线巨字同源），再退系统字体。
# 用 ~ 与系统目录，不写机器专属绝对路径（发布门禁第 [7/8] 步会扫）。
FONT_CANDIDATES = (
    "~/Library/Fonts/NotoSansCJKsc-{w}.otf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-{w}.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "C:/Windows/Fonts/msyh.ttc",
)


# ── 基础工具 ────────────────────────────────────────────────────────────

def parse_box(s):
    """'x0,y0,x1,y1' → 四元组；坐标不合法直接抛。"""
    parts = tuple(int(v.strip()) for v in s.split(","))
    if len(parts) != 4 or parts[2] <= parts[0] or parts[3] <= parts[1]:
        raise ValueError(f"bbox 格式应为 x0,y0,x1,y1 且 x1>x0 / y1>y0，收到 {s!r}")
    return parts


def background_color(arr):
    """四角小块取中位，避免把主体色当背景色。"""
    h, w, _ = arr.shape
    k = max(4, min(40, h // 10, w // 10))
    corners = np.concatenate([
        arr[:k, :k].reshape(-1, 3), arr[:k, -k:].reshape(-1, 3),
        arr[-k:, :k].reshape(-1, 3), arr[-k:, -k:].reshape(-1, 3),
    ])
    return np.median(corners, axis=0)


def sample_colors(arr):
    """从底图采样墨色与强调色 —— 新元素必须与画面同源，不能凭空多一种颜色。"""
    a = arr.astype(np.float32)
    lum, mx, mn = a.mean(2), a.max(2), a.min(2)
    sat = mx - mn
    dark = (lum < 60) & (sat < 40)
    ink = tuple(int(v) for v in np.median(a[dark], axis=0)) if dark.any() else INK_FALLBACK

    warm = (a[:, :, 0] > 140) & (sat > 60) & (a[:, :, 0] - a[:, :, 1] > 55)
    px = a[warm]
    if len(px):
        # 排除抗锯齿淡粉与极少数过纯的红点：取实心边缘的朱红中位（实测 245,71,59）。
        # 直接取饱和度最高分位会得到 (247,17,3) 正红，比原画面艳、会抢巨字标焦点。
        g = px[:, 1]
        core = px[(g >= 30) & (g <= 120)]
        accent = tuple(int(v) for v in np.median(core if len(core) else px, axis=0))
    else:
        accent = ACCENT_FALLBACK
    return ink, accent


def find_font(weight="Bold", explicit=None):
    """按候选表逐台探测；找不到返回 None，由调用方报错说人话。"""
    paths = [explicit] if explicit else [p.format(w=weight) for p in FONT_CANDIDATES]
    for p in paths:
        if not p:
            continue
        q = os.path.expanduser(p)
        if os.path.isfile(q):
            try:
                ImageFont.truetype(q, 24)
                return q
            except OSError:
                continue
    return None


def text_mask(sub):
    """文字像素判据：暗且低饱和（墨字）或高饱和暖色（彩色字 / 朱红强调）。"""
    lum, mx, mn = sub.mean(2), sub.max(2), sub.min(2)
    sat = mx - mn
    return ((lum < 150) & (sat < 55)) | \
           ((sub[:, :, 0] > 140) & (sat > 60) & (sub[:, :, 0] - sub[:, :, 1] > 55))


def has_text(arr, box, min_ratio=0.002):
    """区域内是否真有旧字。纯留白区不该被擦除动刀（最小改动原则）。

    2026-11-04 实测：给一张右侧全留白的成品图换文案，无条件整块擦除会改动
    2.378% 像素，而真正需要动的只有新文字那 0.45%。
    """
    x0, y0, x1, y1 = box
    sub = arr[y0:y1, x0:x1].astype(np.float32)
    return float(text_mask(sub).mean()) >= min_ratio


def detect_box(arr, roi, pad=8):
    """在 ROI 内找「文字像素」的包围盒。

    只作为省手工量测的辅助；弧线 / 点阵若也在 ROI 内会被算进来，所以 **ROI 必须
    给得比文字带略宽、且不含主体**，拿不准就显式 `--box`。
    """
    x0, y0, x1, y1 = roi
    sub = arr[y0:y1, x0:x1].astype(np.float32)
    m = text_mask(sub)
    ys, xs = np.where(m)
    if len(xs) == 0:
        return None
    return (max(x0, int(xs.min() + x0 - pad)), max(y0, int(ys.min() + y0 - pad)),
            min(x1, int(xs.max() + x0 + pad + 1)), min(y1, int(ys.max() + y0 + pad + 1)))


# ── 擦除：分材质填充（坑 35） ────────────────────────────────────────────

def pick_patch(arr, box, bg):
    """找与 bbox 同宽同高、且最像纯背景的条带当填充源。

    硬框 inpaint 会把纸纹 / 网点一起抹平（`rmwm_light` 覆盖率守卫就是拦这个），
    所以取画面自己的一小块背景平移过来，纹理连续、边界无色差。
    """
    x0, y0, x1, y1 = box
    h, w, _ = arr.shape
    H, W = y1 - y0, x1 - x0
    if H > h or W > w:
        return None
    best, best_score = None, float("inf")
    step = max(1, H // 4)
    for py in range(0, h - H + 1, step):
        if py < y1 and py + H > y0:      # 与文字带重叠，跳过
            continue
        cand = arr[py:py + H, x0:x1]
        score = float(cand.reshape(-1, 3).std(0).mean()) + \
                abs(float(cand.mean()) - float(bg.mean())) * 0.2
        if score < best_score:
            best, best_score = cand, score
    return best


def erase_region(arr, box, feather=10):
    """返回擦除后的 float32 数组；边缘羽化，避免矩形接缝。"""
    x0, y0, x1, y1 = box
    H, W = y1 - y0, x1 - x0
    bg = background_color(arr)
    patch = pick_patch(arr, box, bg)
    if patch is None:
        patch = np.broadcast_to(bg, (H, W, 3)).copy()
    yy, xx = np.mgrid[0:H, 0:W]
    edge = np.minimum.reduce([yy, H - 1 - yy, xx, W - 1 - xx]).astype(np.float32)
    m = np.clip(edge / max(1, feather), 0, 1)[..., None]
    out = arr.copy()
    out[y0:y1, x0:x1] = patch * m + out[y0:y1, x0:x1] * (1 - m)
    return out


# ── 排版 ────────────────────────────────────────────────────────────────

def fit_font(text, font_path, box, layout, size_hint, tracking_ratio=0.07):
    """auto-fit：长文案自动缩字号，保证不溢出 bbox、不压到主体（本次会话实测 defect）。

    横排按逐字 advance 求和（中英混排也准），竖排按字号 × 字数估高。
    """
    x0, y0, x1, y1 = box
    BW, BH = x1 - x0, y1 - y0
    n = max(1, len(text))
    if layout == "h":
        size = int(size_hint or BH * 0.72)
    else:
        size = int(size_hint or BH / n * 0.85)
    size = max(12, min(int(size), 400))
    for _ in range(60):
        ft = ImageFont.truetype(font_path, size)
        tracking = size * tracking_ratio
        if layout == "h":
            tw = sum(ft.getlength(c) for c in text) + tracking * (n - 1)
            th = size
        else:
            tw = size
            th = size * n + tracking * (n - 1)
        if tw <= BW * 0.94 and th <= BH * 0.94:
            return ft, tracking, size
        ratio = min(BW * 0.94 / tw, BH * 0.94 / th)
        new_size = max(12, int(size * ratio) - 1)
        if new_size == size:
            break
        size = new_size
    return ft, tracking, size


def accent_indices(text, word):
    """完整词匹配：只返回该词覆盖的整段索引；词不存在则不高亮任何字。"""
    if not word:
        return set()
    i = text.find(word)
    return set(range(i, i + len(word))) if i >= 0 else set()


def render_text(img, text, box, ft, tracking, ink, accent, acc_idx, layout, align):
    """逐字绘制以精确控制字距；anchor=lt 让中英混排共用同一基线。"""
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    BW, BH = x1 - x0, y1 - y0
    size = ft.size
    if layout == "h":
        total = sum(ft.getlength(c) for c in text) + tracking * (len(text) - 1)
        offset = {"left": 0, "center": (BW - total) / 2, "right": BW - total}[align]
        x = x0 + offset
        y = y0 + (BH - size) / 2 - size * 0.30     # Noto CJK 墨迹约从 y+0.3em 起
        for i, ch in enumerate(text):
            d.text((x, y), ch, font=ft,
                   fill=accent if i in acc_idx else ink, anchor="lt")
            x += ft.getlength(ch) + tracking
    else:
        step = size + tracking
        total = size * len(text) + tracking * (len(text) - 1)
        x = x0 + (BW - size) / 2
        y = y0 + max(0, (BH - total) / 2)
        for i, ch in enumerate(text):
            d.text((x, y), ch, font=ft,
                   fill=accent if i in acc_idx else ink, anchor="lt")
            y += step


# ── 报告 / 守卫 ─────────────────────────────────────────────────────────

def diff_report(before, after):
    d = np.abs(before.astype(np.int16) - after.astype(np.int16)).max(2)
    ys, xs = np.where(d > 0)
    if len(xs) == 0:
        return dict(changed=0, pct=0.0, bbox=None)
    return dict(changed=int((d > 0).sum()),
                pct=round(float((d > 0).mean() * 100), 3),
                bbox=(int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))


def intrudes(bbox, protect):
    if bbox is None or protect is None:
        return False
    ax0, ay0, ax1, ay1 = bbox
    bx0, by0, bx1, by1 = protect
    return not (ax1 <= bx0 or ax0 >= bx1 or ay1 <= by0 or ay0 >= by1)


def build(src, args):
    base = Image.open(src).convert("RGB")
    arr0 = np.asarray(base).astype(np.float32)
    h, w, _ = arr0.shape

    if args.box == "auto":
        if not args.roi:
            raise ValueError("--box auto 必须同时给 --roi X0,Y0,X1,Y1")
        roi = parse_box(args.roi)
        box = roi                          # 新文案在整块可用留白区里排版
        erase_box = detect_box(arr0, roi)  # 旧字只占其中一小块
    else:
        box = parse_box(args.box)
        erase_box = box
    x0, y0, x1, y1 = box
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        raise ValueError(f"bbox {box} 越出画面 {w}x{h}")
    if erase_box and (erase_box[0] < 0 or erase_box[1] < 0
                      or erase_box[2] > w or erase_box[3] > h):
        raise ValueError(f"擦除区 {erase_box} 越出画面 {w}x{h}")

    ink, accent = sample_colors(arr0)
    if args.ink:
        ink = tuple(int(v) for v in args.ink.split(","))
    if args.accent:
        accent = tuple(int(v) for v in args.accent.split(","))

    # 只有区域内真有旧字才擦；纯留白区直接叠加，不多动一笔
    do_erase = (args.mode == "replace" and erase_box is not None
                and has_text(arr0, erase_box))
    arr = erase_region(arr0, erase_box, args.feather) if do_erase else arr0.copy()
    out = Image.fromarray(arr.astype(np.uint8))
    meta = dict(image=os.path.basename(src), size=[w, h], box=list(box),
                erase_box=list(erase_box) if do_erase else None,
                mode=args.mode, ink=list(ink), accent=list(accent),
                font=None, font_size=None, tracking=None, layout=args.layout)

    if args.text:
        font_path = find_font(args.weight, args.font)
        if font_path is None:
            raise RuntimeError(
                "找不到可用的中文字体。装一份 Noto Sans CJK sc（或显式 --font "
                "/path/to/font.otf），候选表见 references/text-swap.md #三。"
                "没有字体就静默写方块字，比报错更坏。")
        ft, tracking, size = fit_font(args.text, font_path, box, args.layout, args.size)
        acc = accent_indices(args.text, args.accent_word)
        render_text(out, args.text, box, ft, tracking, ink, accent, acc,
                    args.layout, args.align)
        meta.update(font=os.path.basename(font_path), font_size=size,
                    tracking=round(tracking, 2), layout=args.layout,
                    accent_word=args.accent_word or None,
                    accent_chars=sorted(acc))

    meta["diff"] = diff_report(arr0, np.asarray(out).astype(np.float32))
    return out, meta


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="在本技能出的成品图上换文案（擦旧字 + 本地字体重排，不重生、不花积分）")
    ap.add_argument("image", help="本技能出的成品图")
    ap.add_argument("--text", help="新文案；不给则只擦除（用于删副标题）")
    ap.add_argument("--box", default="auto",
                    help="文字区域 x0,y0,x1,y1；或 auto（须配 --roi）")
    ap.add_argument("--roi", help="auto 探测的搜索范围 x0,y0,x1,y1")
    ap.add_argument("--mode", choices=["replace", "add"], default="replace",
                    help="replace=先擦后写（默认）；add=只叠加，适用于纯留白")
    ap.add_argument("--accent-word", help="完整词强调，如 生产力；按整词匹配，不劈词")
    ap.add_argument("--font", help="显式字体文件路径")
    ap.add_argument("--weight", default="Bold",
                    help="思源黑体字重（Regular/Medium/Bold/Black），默认 Bold")
    ap.add_argument("--size", type=int, help="字号；不给则按 bbox 自动适配")
    ap.add_argument("--layout", choices=["h", "v"], default="h", help="横排 / 竖排")
    ap.add_argument("--align", choices=["left", "center", "right"], default="center")
    ap.add_argument("--ink", help="手动墨色 R,G,B（默认从底图采样）")
    ap.add_argument("--accent", help="手动强调色 R,G,B（默认从底图采样）")
    ap.add_argument("--feather", type=int, default=10, help="擦除边缘羽化 px，默认 10")
    ap.add_argument("--protect", help="主体保护区 x0,y0,x1,y1；改动与之相交即拒写")
    ap.add_argument("--check", action="store_true", help="只打印计划与量测，不写文件")
    ap.add_argument("--out", help="输出路径；默认 <源目录>/_clean/<原名>，绝不覆盖原图")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 报告")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.image):
        ap.error(f"找不到输入图：{args.image}")
    protect = parse_box(args.protect) if args.protect else None

    try:
        out, meta = build(args.image, args)
    except (ValueError, RuntimeError, OSError) as e:
        print(f"  ✗ {e}", file=sys.stderr)
        return 2

    meta["protect"] = list(protect) if protect else None
    meta["intrude"] = intrudes(meta["diff"]["bbox"], protect)

    if args.json:
        print(json.dumps(meta, ensure_ascii=False))
    else:
        d = meta["diff"]
        print(f"[swap_text] {meta['image']} {meta['size'][0]}x{meta['size'][1]}"
              f"  box={tuple(meta['box'])} mode={meta['mode']}")
        print(f"  擦除区 {tuple(meta['erase_box']) if meta['erase_box'] else '无（纯留白，直接叠加）'}")
        if meta["font"]:
            print(f"  字体 {meta['font']} 字号 {meta['font_size']}"
                  f" 字距 {meta['tracking']} 版式 {meta['layout']}")
        print(f"  墨色 {tuple(meta['ink'])} 强调 {tuple(meta['accent'])}")
        print(f"  改动 {d['changed']} 像素 ({d['pct']}%) bbox={d['bbox']}")
        if protect:
            print(f"  保护区 {protect} → {'⚠️ 越界' if meta['intrude'] else '✅ 未越界'}")

    if meta["intrude"]:
        print("  ✗ 改动侵入 --protect 保护区，已拒写（换 --box 或缩小 --size）",
              file=sys.stderr)
        return 1
    if args.check:
        print("  --check：仅预览，未写文件")
        return 0

    target = safe_target(args.image, args.out)
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    out.save(target)
    print(f"  → {target}")
    print("  提醒：改完照常跑 postcheck.py 复检（#6 纪律）")
    return 0


if __name__ == "__main__":
    raise SystemExit(_log.run("swap_text", main))
