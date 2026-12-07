#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平台署名水印去除（右下角「AI生成 / WORKBUDDY」式固定署名）。

适用边界的判据（2026-09-23 实测，9 张 1536x1024 横版）：
  · dewm 全族解的是「与图像同分布混合的半透明平铺水印」——靠 k̂ 与 R² 反解。
    平台署名是**生成后另贴的固定图案**（位置/形状/透明度恒定），k̂≈0 是必然，
    dewm_v10 会直接报「conf 低 / k̂≈0 → 这张图我解不了」；此时**不要** --no-guard 硬解。
  · rmwm_light 在纸纹底上掩膜退化为 100%（坑 35 同类）→ 会整块抹平，不可用。
  · 故另开本脚本。三条路按「同系列张数」自动选择：

  1) 跨图共识掩膜（N≥2）：署名在 N 张里位置形状一致、图像内容各异
     → 逐像素 min_i(gray_i - median_blur(gray_i)) 把署名从图形边缘里分离出来。
     单图阈值做不到这点：阈值必须放宽才盖得住笔画，于是误纳图形边缘，
     inpaint 后会把飘带/网点抹平一块（比水印本身更显眼）。
  2) αM 反解：I_out = I_bg·(1-αM) + 255·αM，A = median_i(α_i)，I_bg = (I_out-255A)/(1-A)
     保住笔画下的纸纹与网点，但密集笔画处 median 背景失准 → 留一层淡暗鬼影。
  3) 混合路由（默认）：逐图判断底层类型（中值背景已滤掉细笔画，剩余即底层）
     亮(lum>185)且低饱和(sat<45) → 纸底 → inpaint（最干净）
     底层亮度 < --dark（默认 110） → 深色场 → 也走 inpaint
        （实测教训：黑场若走反解，αM 被多数纸底图主导，署名会**整块残留**）
     其余（中间调彩色图形） → 反解（保纹理）

  注意判据不能用「跨图离散度 σ」：σ 大只说明 9 张内容不同，不代表某张此处是图形——
  民国那张署名正压在全纸底上，而它在 9 张间的 σ 同样很大。

  4) 确定性填充（2026-11-04 新增，**默认 auto 优先走这条**）：署名压在右下角
     **纯留白区**时，不必反解也不用 inpaint —— 用同 x 范围的上方纯背景条带
     整块覆盖 ROI，做亮度偏置 + 内部羽化即可。理由：inpaint / αM 反解在密集
     亮字处会留一层浅白鬼影，N=1 降级尤其明显；而纯背景区根本没有「笔画下的
     真实结构」需要保，整块平移是最干净的。
     ⚠️ **贴画面边界的方向不许羽化**：外面没有可混合的内容，四边羽化会让
        m→0，把带水印的原图漏回来。实测署名贴到 y=863 时，旧做法在最后 6 行
        残留 259 个亮像素，4x 放大清晰可见；贴边不羽化后归零。
     ⚠️ ROI 内含笔画 / 主体 / 彩色图形 → 自动回退上面的模型路径，绝不整块抹平。

  **两条判据边界（重要）**：`wm_auto` / `audit_wm` 的模板不含平台署名，对它
  **本来就是假阴性**（都报 CLEAN、结构损伤 0.00，但 4x 放大能看到鬼影）。
  所以本脚本的「亮像素归零」只是残留指示，**不能替代 4x 目检**；用 `--zoom`
  自动产出上下对比裁片。别拿那两个数字给平台署名背书。

用法：
  python3 dewm_imprint.py img/*.png --out _clean          # 同系列多张
  python3 dewm_imprint.py one.png --out _clean --zoom     # 单图 + 目检裁片（推荐）
  [--mode auto|fill|model] [--roi x0,y0,x1,y1] [--feather 12] [--gap 16]
  [--thresh 0.05] [--dark 110] [--dry-run]
  --mode auto（默认）：ROI 全是纯留白 → 填充；否则 → 原反解/inpaint 路径。
  --mode model：强制旧路径（逃生口）。
输出一律落 --out，绝不在原图上改写。
"""
import _log
import os, sys, glob, argparse

try:
    import numpy as np
    from PIL import Image
    import cv2
except ImportError as _e:          # 缺依赖时说人话，别甩 traceback（见 scripts/_env.py）
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import _env
    _env.die(_e, ['cv2', 'numpy', 'PIL'])

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dewm_io import safe_target  # noqa: E402


# ---- 确定性填充路径（坑 36 续：N=1 降级留鬼影，2026-11-04 实测修复） ----

def fill_edge_weight(h, w, roi, feather=12):
    """ROI 内部羽化权重 (H,W,1)，0..1。

    **贴画面边界的方向不羽化**：边界外没有可混合的像素，羽化会让 m→0，
    把带水印的原图漏回来。2026-11-04 实测：署名贴到 y=863 时四边羽化的
    旧做法在最底 6 行残留 259 个亮像素；贴边不羽化后归零。
    """
    x0, y0, x1, y1 = roi
    H, W = y1 - y0, x1 - x0
    yy, xx = np.mgrid[0:H, 0:W]
    INF = np.full_like(yy, 1e9, dtype=np.float32)
    edge = np.minimum.reduce([
        yy if y0 > 0 else INF,
        H - 1 - yy if y1 < h else INF,
        xx if x0 > 0 else INF,
        W - 1 - xx if x1 < w else INF,
    ]).astype(np.float32)
    return np.clip(edge / max(feather, 1), 0, 1)[..., None]


def is_plain_bg(sub, bg, tol=0.005):
    """ROI 里有没有「不该被整块覆盖」的画面内容。

    平台署名是亮白字，不算暗像素；暗像素或高饱和像素占比一高，就说明
    水印压在主体 / 笔画 / 彩色图形上，必须回退到反解 / inpaint。
    """
    f = sub.astype(np.float32)
    lum, sat = f.mean(2), f.max(2) - f.min(2)
    bgl = float(np.asarray(bg).mean())
    content = (lum < bgl - 25) | ((sat > 60) & (lum < bgl - 10))
    return bool(content.mean() <= tol)


def bright_pixels(sub, bg, delta=6.0):
    """亮于纸底的像素数：平台署名的**残留指示**，不是质量判据。"""
    return int(((sub.astype(np.float32) - np.asarray(bg)).mean(2) > delta).sum())


def patch_fill(arr, roi, bg, feather=12, gap=16):
    """用同 x 范围的上方纯背景条带整块覆盖 ROI。

    返回 (新 uint8 数组, 统计 dict)；上方空间不足或找不到干净参照时
    返回 (None, {reason})，由调用方回退模型路径 —— 不硬造背景。
    """
    h, w, _ = arr.shape
    x0, y0, x1, y1 = roi
    H, W = y1 - y0, x1 - x0
    sy0 = y0 - gap - H
    if sy0 < 0:
        return None, {"reason": "no_room_above"}
    patch = arr[sy0:sy0 + H, x0:x1].copy()
    region = arr[y0:y1, x0:x1].astype(np.float32)
    clean = region[((region - np.asarray(bg)).mean(2) <= 6)]
    if clean.size < 300:
        return None, {"reason": "no_clean_reference"}
    bias = clean.reshape(-1, 3).mean(0) - patch.reshape(-1, 3).mean(0)
    patch = np.clip(patch.astype(np.float32) + bias[None, None, :], 0, 255)
    m = fill_edge_weight(h, w, roi, feather)
    out = arr.astype(np.float32).copy()
    out[y0:y1, x0:x1] = patch * m + region * (1 - m)
    out = np.clip(out, 0, 255).round().astype(np.uint8)
    diff = np.abs(out.astype(np.int16) - arr.astype(np.int16)).max(2)
    return out, {
        "bias": np.round(bias, 1).tolist(),
        "bright_before": bright_pixels(region, bg),
        "bright_after": bright_pixels(out[y0:y1, x0:x1], bg),
        "changed_pct": round(float((diff > 0).mean() * 100), 3),
    }


def clean_imprint_array(arr, roi=None, feather=12, gap=16, min_bright=30,
                        thresh=0.05, cap=0.45, dark=55.0, zoom_path=None):
    """单图内存级平台署名检测与清除（供 postcheck --auto-fix 复用）。

    优先纯留白确定性填充；若 ROI 含画面内容或上方空间不足，自动回退单图模型路径
    （α 反解 / inpaint，受 60% 覆盖率守卫保护）。命中且给出 zoom_path 时同步导出 4x 裁片。
    """
    h, w, _ = arr.shape
    if roi is None:
        roi = (int(w * 0.82), int(h * 0.85), w, h)
    x0, y0, x1, y1 = roi
    sub = arr[y0:y1, x0:x1]
    bg = np.median(sub.reshape(-1, 3), axis=0)
    b_before = bright_pixels(sub, bg)
    if b_before < min_bright:
        return arr, {"status": "none", "roi": roi, "bright_before": b_before}

    # 1) 纯留白优先走确定性背景条带填充
    if is_plain_bg(sub, bg):
        out, st = patch_fill(arr, roi, bg, feather=feather, gap=gap)
        if out is not None:
            if zoom_path:
                zoom_compare([(arr, out)], roi, zoom_path)
            return out, {"status": "filled", "roi": roi, "zoom_path": zoom_path, **st}

    # 2) 非纯白/含画面内容：回退单图模型路径（受 60% 覆盖率守卫保护）
    g = cv2.cvtColor(sub, cv2.COLOR_RGB2GRAY).astype(np.float32)
    D = g - cv2.medianBlur(g.astype(np.uint8), 31).astype(np.float32)
    m = cv2.dilate((D > 6).astype(np.uint8) * 255, np.ones((5, 5), np.uint8))
    A = cv2.blur(np.clip(est_alpha(sub), 0.0, cap), (3, 3))
    n_g = A.max(axis=2) > thresh
    cov = float(n_g.mean() * 100)
    if cov <= 0.01 or cov > 60.0:
        return arr, {
            "status": "needs_manual",
            "reason": f"model_guard_cov_{cov:.1f}pct",
            "roi": roi,
            "bright_before": b_before,
        }

    full = np.zeros((h, w), np.uint8)
    full[y0:y1, x0:x1] = m
    sub_bg = _median_bg(sub)
    lum = sub_bg.mean(2)
    sat = sub_bg.max(2) - sub_bg.min(2)
    go_inpaint = ((lum > 185) & (sat < 45)) | (lum < dark)

    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    filled = cv2.cvtColor(cv2.inpaint(bgr, full, 4, cv2.INPAINT_TELEA), cv2.COLOR_BGR2RGB)
    restored = np.clip((sub.astype(np.float32) - 255.0 * A) / np.maximum(1.0 - A, 0.08), 0, 255)
    pick = (n_g & ~go_inpaint)[:, :, None]
    base_m = (n_g & go_inpaint)[:, :, None]
    out_sub = np.where(pick, restored,
                       np.where(base_m, filled[y0:y1, x0:x1].astype(np.float32),
                                sub.astype(np.float32)))
    out = arr.astype(np.float32).copy()
    out[y0:y1, x0:x1] = out_sub
    out_u8 = np.clip(out, 0, 255).round().astype(np.uint8)
    if zoom_path:
        zoom_compare([(arr, out_u8)], roi, zoom_path)
    return out_u8, {
        "status": "model_cleaned",
        "roi": roi,
        "cov_pct": round(cov, 2),
        "bright_before": b_before,
        "bright_after": bright_pixels(out_u8[y0:y1, x0:x1], bg),
        "zoom_path": zoom_path,
    }


def zoom_compare(pairs, roi, path, scale=4):
    """把「4x 目检」变成可执行的一步：每对 (前,后) 上下拼接后横向排开。"""
    x0, y0, x1, y1 = roi
    W, H = (x1 - x0) * scale, (y1 - y0) * scale
    cols = []
    for before, after in pairs:
        a = Image.fromarray(before[y0:y1, x0:x1]).resize((W, H), Image.LANCZOS)
        b = Image.fromarray(after[y0:y1, x0:x1]).resize((W, H), Image.LANCZOS)
        col = Image.new("RGB", (W, H * 2 + 8), (255, 255, 255))
        col.paste(a, (0, 0))
        col.paste(b, (0, H + 8))
        cols.append(col)
    canvas = Image.new("RGB", (W * len(cols) + 8 * (len(cols) - 1), H * 2 + 8),
                       (255, 255, 255))
    for i, col in enumerate(cols):
        canvas.paste(col, (i * (W + 8), 0))
    canvas.save(path)
    return path


def _median_bg(sub, k=31):
    """逐通道中值背景：细笔画署名被滤掉，剩下的即底层。"""
    return np.stack([cv2.medianBlur(sub[:, :, c], k) for c in range(3)],
                    axis=2).astype(np.float32)


def est_alpha(sub, k=31, floor=12.0):
    """逐像素估计该图的 αM（RGB 三通道分别估）。"""
    x = sub.astype(np.float32)
    bg = _median_bg(sub, k)
    return (x - bg) / np.maximum(255.0 - bg, floor)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--roi", default=None, help="默认右下角 18%% x 15%%（百分号须转义，否则 --help 崩溃）")
    ap.add_argument("--thresh", type=float, default=0.05, help="αM 判定阈值")
    ap.add_argument("--cap", type=float, default=0.92, help="αM 上封顶")
    ap.add_argument("--dark", type=float, default=110.0,
                    help="底层亮度低于此值走 inpaint（深色场反解会残留）")
    ap.add_argument("--mode", choices=("auto", "fill", "model"), default="auto",
                    help="auto=纯留白走确定性填充、有内容回退模型路径(默认)；"
                         "fill=强制填充；model=强制原反解/inpaint路径")
    ap.add_argument("--feather", type=int, default=12, help="填充路径内部羽化像素数")
    ap.add_argument("--gap", type=int, default=16, help="源背景条带与 ROI 的间隔像素数")
    ap.add_argument("--zoom", action="store_true",
                    help="额外产出 _imprint_zoom.png：ROI 去前/去后 4 倍放大对比裁片")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    files = []
    for pat in args.images:
        files.extend(sorted(glob.glob(pat)) or [pat])
    # 目检裁片是自己产出的中间图，再次扫目录时不能被当成输入图
    files = [f for f in files
             if "_textband" not in f and "_imprint_zoom" not in f]
    if not files:
        # 用法/输入错误一律退出码 2（与 _env.die、fill_meta.fail、explore.fail 同码）。
        # 原先是 `sys.exit("no input")` —— 那是退出码 **1**，而 1 在本技能的约定里
        # 表示「blocker / 有阻断项」（postcheck 判 blocker、preflight 有 BLOCK、fill_meta
        # 有阻断）。把自己的入参写错报成「图的毛病」，会让调用方去查图而不是查参数。
        print("dewm_imprint: 没有输入文件", file=sys.stderr)
        sys.exit(2)

    ims = []
    for f in files:
        im = Image.open(f)
        # >8 位输入必须拒绝，不能「转一下继续」（2026-09-23 实测）：
        # PIL 把 I / I;16 / F 转 RGB 时是按 255 截断的，实测一张 16 位灰图
        # （值域 40000–60000）产出 **100% 纯白的图**，而脚本照旧打印 `[ok]`——
        # 静默产出坏图并报成功，比直接报错坏得多。要 8 位输入就明说。
        if im.mode in ("I", "I;16", "I;16B", "I;16L", "I;16N", "F"):
            print(f"[abort] {os.path.basename(f)} 是 {im.mode}（超过 8 位）。"
                  f"本脚本只处理 8 位图：直接 convert('RGB') 会把它按 255 截断、整张变纯白，"
                  f"而输出仍会被当成成功。请先降到 8 位（或换 8 位原图）再跑。",
                  file=sys.stderr)
            sys.exit(2)
        ims.append(im.convert("RGB"))
    sizes = {im.size for im in ims}
    if len(sizes) != 1:
        print(f"尺寸不一致，无法跨图统计：{sizes}（请按系列分批）", file=sys.stderr)
        sys.exit(2)
    w, h = sizes.pop()
    # 2026-11-04 放宽：实测署名左缘可到 x≈0.84w、上缘可到 y≈0.86h，旧的
    # 15%x12% 起点 (0.85w,0.88h) 有余量不足的风险；且署名会贴到画面最底边。
    x0, y0, x1, y1 = (tuple(int(v) for v in args.roi.split(",")) if args.roi
                      else (int(w * 0.82), int(h * 0.85), w, h))

    arrs = [np.asarray(im) for im in ims]
    subs = [a[y0:y1, x0:x1] for a in arrs]
    n = len(files)

    # ---- 确定性填充路径（默认 auto 优先；署名压在纯留白区时最干净） ----
    # 逐图取纸白：同批图的纸白可能差 9 级（实测 Hy4 三张 233/242/233），
    # 合并取中位会把较亮那张的整块背景误判成「亮字」，残留指示当场失真。
    bgs = [np.median(s.reshape(-1, 3), axis=0) for s in subs]
    plain = [is_plain_bg(s, b) for s, b in zip(subs, bgs)]
    use_fill = args.mode == "fill" or (args.mode == "auto" and all(plain))
    if args.mode == "fill" and not all(plain):
        print("  [warn] --mode fill：ROI 内含画面内容，整块覆盖会抹掉它 -> 回退模型路径",
              file=sys.stderr)
        use_fill = False
    filled = []
    if use_fill:
        filled = [patch_fill(a, (x0, y0, x1, y1), b, args.feather, args.gap)
                  for a, b in zip(arrs, bgs)]
        if any(o is None for o, _ in filled):
            why = next(st.get("reason") for o, st in filled if o is None)
            print(f"  [warn] 填充路径不可用({why}) -> 回退模型路径", file=sys.stderr)
            use_fill = False

    if use_fill:
        print(f"[imprint] mode=fill ROI=({x0},{y0})-({x1},{y1}) "
              f"纯留白={sum(plain)}/{n} 张")
        if args.dry_run:
            print("  [dry] 仅统计，不写出")
            return
        pairs = []
        for f, a, (o, st) in zip(files, arrs, filled):
            dst = safe_target(f, args.out)
            if os.path.splitext(dst)[1].lower() in (".jpg", ".jpeg"):
                Image.fromarray(o).save(dst, quality=95, subsampling=0)
            else:
                Image.fromarray(o).save(dst)
            pairs.append((a, o))
            print(f"  [fill] {os.path.basename(f)}  亮像素 "
                  f"{st['bright_before']} -> {st['bright_after']}  "
                  f"bias={st['bias']}  改动像素={st['changed_pct']:.3f}%")
        if args.zoom:
            zdir = os.path.dirname(safe_target(files[0], args.out)) or "."
            zp = os.path.join(zdir, "_imprint_zoom.png")
            zoom_compare(pairs, (x0, y0, x1, y1), zp)
            print(f"  [zoom] 目检裁片 -> {zp}")
        _log.note("dewm_imprint", ev="fill", n=n, mode=args.mode,
                  bright_total=sum(st["bright_after"] for _, st in filled))
        print("  [warn] 平台署名对 wm_auto/audit_wm 是假阴性；亮像素归零只是指示，"
              "必须看 4x 裁片目检（--zoom）")
        return
    if args.mode == "auto" and not all(plain):
        print(f"[imprint] mode=model（ROI 含画面内容 {n - sum(plain)}/{n} 张，"
              f"整块填充会抹掉结构）")

    # ---- 掩膜：N≥2 用共识，N=1 用单图高亮 ----
    if n >= 2:
        d = []
        for s in subs:
            g = cv2.cvtColor(s, cv2.COLOR_RGB2GRAY).astype(np.float32)
            d.append(g - cv2.medianBlur(g.astype(np.uint8), 31).astype(np.float32))
        D = np.min(np.stack(d), axis=0)
    else:
        g = cv2.cvtColor(subs[0], cv2.COLOR_RGB2GRAY).astype(np.float32)
        D = g - cv2.medianBlur(g.astype(np.uint8), 31).astype(np.float32)
    m = cv2.dilate((D > 6).astype(np.uint8) * 255, np.ones((5, 5), np.uint8))

    # ---- αM 场 ----
    A = np.median(np.stack([est_alpha(s) for s in subs]), axis=0) if n >= 2 \
        else est_alpha(subs[0])
    A = cv2.blur(np.clip(A, 0.0, args.cap), (3, 3))
    n_g = A.max(axis=2) > args.thresh

    cov = n_g.mean() * 100
    print(f"[imprint] n={n} ROI=({x0},{y0})-({x1},{y1}) 待修={cov:.2f}% "
          f"掩膜覆盖={(m>0).mean()*100:.2f}%")
    if cov > 60:
        _log.note("dewm_imprint", ev="abort", why="coverage_over_60",
                  cov=round(float(cov), 2), n=n)
        print("  [abort] 判定覆盖率 >60%，判据退化（坑 35 同类）—— 拒绝写出")
        # 退出码 2：与「跑完了但没写出」区分开。原先 return 即 rc=0，调用方（含 Agent）
        # 只看退出码会以为成功产出，等于把「没做」报成「做好了」。
        sys.exit(2)
    if args.dry_run:
        print("  [dry] 仅统计，不写出")
        return

    full = np.zeros((h, w), np.uint8)
    full[y0:y1, x0:x1] = m
    for f, a, s in zip(files, arrs, subs):
        sub_bg = _median_bg(s)
        lum = sub_bg.mean(2)
        sat = sub_bg.max(2) - sub_bg.min(2)
        go_inpaint = ((lum > 185) & (sat < 45)) | (lum < args.dark)

        bgr = cv2.cvtColor(a, cv2.COLOR_RGB2BGR)
        filled = cv2.cvtColor(cv2.inpaint(bgr, full, 4, cv2.INPAINT_TELEA),
                              cv2.COLOR_BGR2RGB)
        restored = np.clip((s.astype(np.float32) - 255.0 * A) / np.maximum(1.0 - A, 0.08),
                           0, 255)
        pick = (n_g & ~go_inpaint)[:, :, None]
        base = (n_g & go_inpaint)[:, :, None]
        out_sub = np.where(pick, restored,
                           np.where(base, filled[y0:y1, x0:x1].astype(np.float32),
                                    s.astype(np.float32)))
        out = a.astype(np.float32).copy()
        out[y0:y1, x0:x1] = out_sub
        # 输出守卫：--out 传源目录时 join(basename) 会静默覆盖原图（同族 2026-09-08 踩过）。
        dst = safe_target(f, args.out)
        img_out = Image.fromarray(np.clip(out, 0, 255).round().astype(np.uint8))
        if os.path.splitext(dst)[1].lower() in (".jpg", ".jpeg"):
            # JPEG 是有损的：PIL 默认 quality=75，会把**水印区之外**的像素也重编码
            # （实测 ROI 外最大改动 17 灰阶），A/B 对比能力当场作废。默认提到 95 并关色度下采样。
            img_out.save(dst, quality=95, subsampling=0)
        else:
            img_out.save(dst)
        print(f"  [ok] {os.path.basename(f)}  反解区={pick.mean()*100:.1f}%  "
              f"inpaint区={base.mean()*100:.1f}%")


if __name__ == "__main__":
    _log.run("dewm_imprint", main)
