#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fill_meta 域：类型 C 机械填槽（17 槽、空括号清理、缺槽报错）。"""
import os
import re
import subprocess
import sys

from _harness import HERE, check


# ── 类型 C 机械填槽 ──────────────────────────────────────────────
def test_fill_meta_track_c():
    fm = os.path.join(HERE, "fill_meta.py")
    r = subprocess.run([sys.executable, fm, "C", "--list"],
                       capture_output=True, text=True)
    check("fill_meta C --list 可用", r.returncode == 0 and "槽位" in r.stdout,
          f"rc={r.returncode}")

    sets = ["--set", "三比四=三比四", "--set", "浅灰/中灰=浅灰",
            "--set", "三分之二/四分之三=三分之二",
            "--set", "形态+材质+物理细节：褶皱/厚度/贴地承重=哑光自立纸袋",
            "--set", "哪个面=正面", "--set", "单色/双专色=单色",
            "--set", "纸材/涂层=未涂布哑光纸", "--set", "一/两=一",
            "--set", "色A=深焙棕", "--set", "+色B=",
            "--set", "一个隐喻物，一句话说死=冒烟火山",
            "--set", "跟随曲面/褶皱/压纹=跟随褶皱",
            "--set", "词1=SLOW", "--set", "词2=ROAST",
            "--set", "品类英文=COFFEE", "--set", "规格=250G"]
    r2 = subprocess.run([sys.executable, fm, "C"] + sets, capture_output=True, text=True)
    check("fill_meta C 组装成功", r2.returncode == 0, f"rc={r2.returncode} {r2.stderr[:120]}")
    check("fill_meta C 无残留【】槽位", "【" not in r2.stdout,
          "仍有未填槽位")
    check("fill_meta C 单专色清掉空括号", "（）" not in r2.stdout and "()" not in r2.stdout,
          "残留空括号（坑：单专色时 【+色B】 留空会留下（））")
    check("fill_meta C 文案逐字保留", "SLOW" in r2.stdout and "ROAST" in r2.stdout,
          "品牌名丢失")

    # 缺槽必须报错
    r3 = subprocess.run([sys.executable, fm, "C", "--set", "词1=X"],
                        capture_output=True, text=True)
    check("fill_meta C 缺槽报错", r3.returncode == 2,
          f"缺槽未报错 rc={r3.returncode}")


# ── 类型 A 中文主标题轨（--cn，2026-09-24 新增）────────────────────
def test_fill_meta_track_a_cn():
    """汉字主标题必须能走脚本出稿，不能逼人手写出图提示词。

    2026-09-23 实测：类型 A 主模板的【三组文案】把「英文主标题」写成必填槽
    （{N} 个词 / 逐字母声明都是为拉丁字母设计的），汉字主标题**填不进去**，
    只能手写——一手写就绕过顶部留白、三级字高比例、单一文字带、网点禁区四条硬底线。
    实测后果是画面不和谐（paper% 58.5 / sat 32.1 / base 176，顶部被网点画满 dark% 29.1）。
    故固化为第二条机械轨（poster-v5.md §一·戊）。

    判据：
      ① --cn --list 列出中文主标题槽；
      ② 填齐能组装成功、无残留槽位、三组文案逐字声明都在；
      ③ 缺槽报错；
      ④ 巨字非纯汉字要拦（汉字巨字没有「逐字母声明」可补救，笔画一多必崩成伪字）；
      ⑤ --cn 只能用于类型 A。
    """
    fm = os.path.join(HERE, "fill_meta.py")
    r = subprocess.run([sys.executable, fm, "A", "--cn", "--list"],
                       capture_output=True, text=True)
    check("fill_meta A --cn --list 可用", r.returncode == 0 and "中文主标题" in r.stdout,
          f"rc={r.returncode} {r.stdout[:80]}")

    sets = ["--set", "视觉风格=民国铅印旧宋体", "--set", "内容主题=旗袍",
            "--set", "表达意图=花别上去了", "--set", "主体形象=一位着旗袍的少女半身像",
            "--set", "风格三特点=衬线决定领口曲线；内白决定鬓花负形；版心栏线决定分区",
            "--set", "中文主标题=花", "--set", "中文短句=旗袍", "--set", "微型句=少女"]
    r2 = subprocess.run([sys.executable, fm, "A", "--cn"] + sets,
                        capture_output=True, text=True)
    check("fill_meta A --cn 组装成功", r2.returncode == 0,
          f"rc={r2.returncode} {r2.stderr[:160]}")
    out = r2.stdout
    check("fill_meta A --cn 无残留 {} 槽位", "{" not in out, "仍有未填槽位")
    # 逐字声明：中文轨锁字序靠「依次为…」的顿号串（坑 12①）
    check("fill_meta A --cn 三组文案都逐字声明",
          "旗、袍" in out and "少、女" in out and "依次为花" in out,
          "逐字声明缺失")
    check("fill_meta A --cn 保留唯一性声明（坑 14A）", "只出现一次" in out,
          "主标题穿插缺唯一性声明")
    check("fill_meta A --cn 保留顶部留白硬底线", "连续留白" in out, "顶部留白条款丢失")

    # 缺槽必须报错
    r3 = subprocess.run([sys.executable, fm, "A", "--cn", "--set", "中文主标题=花"],
                        capture_output=True, text=True)
    check("fill_meta A --cn 缺槽报错", r3.returncode == 2, f"缺槽未报错 rc={r3.returncode}")

    # 巨字非汉字要拦
    r4 = subprocess.run([sys.executable, fm, "A", "--cn"] + sets[:-3]
                        + ["--set", "中文主标题=FLOWER", "--set", "中文短句=旗袍",
                           "--set", "微型句=少女"], capture_output=True, text=True)
    check("fill_meta A --cn 巨字非汉字被拦", r4.returncode == 2,
          f"英文主标题未拦 rc={r4.returncode}")

    # --cn 只能用于 A
    r5 = subprocess.run([sys.executable, fm, "B", "--cn", "--theme", "猫"],
                        capture_output=True, text=True)
    check("fill_meta --cn 限类型 A", r5.returncode == 2, f"rc={r5.returncode}")


# ── 一类 bug：do_track_* 漏接内嵌 preflight ──────────────────────
def test_all_tracks_run_embedded_preflight():
    """文档承诺「A/B/C/E 组装完都自动过 preflight」，代码必须真的接线。

    2026-09-23 实测：`do_track_b` **从未调用** `run_preflight` —— A/C/E 三个分支都有，
    只有 B 漏了。而 SKILL.md §3 步 2 与 §8 都写着「全走它，组装完自动过 preflight」。
    「文档说检查过了、代码没检查」是最坏的一种不一致：用户会以为已经拦过了，直接提交。
    （与 v1.20.1 那个「定义了但 main() 漏接线、从未跑过的回归测试」属同一类缺陷。）

    判据两层：
      ① 静态：源码里四个 track 都要有 run_preflight 调用点（改回漏接线立刻红）；
      ② 行为：跑一次 `fill_meta B --theme <第一个主题>`，stderr 必须出现 preflight 结果行
         （不能只靠静态字符串——接线了但没输出等于没接）。

    另附一条**债务预算**：B 主题库命中坑1 的主题数当前是 5（4 个共用调色板句用色相词
    cream white / warm grey，1 个命中在文档段里）。本轮不阻断、也不改主题内容（改它要用
    hex 写法重跑出图验证），但**这个数不许再涨**——新主题若不按硬规则 1 写就会红。
    """
    fm_path = os.path.join(HERE, "fill_meta.py")
    src = open(fm_path, encoding="utf-8").read()
    # 逐 track 检查是否有把该 track 当第二参数的调用（前一版先写了一条宽松判据又被
    # 下一行整条覆盖，读起来像两条验算、实际只有一条在跑，2026-09-23 删掉死代码）
    missing = [t for t in ("A", "B", "C", "E")
               if not re.search(r'run_preflight\([^)]*,\s*"%s"' % t, src)]
    check("四个类型都接了内嵌 preflight（静态判据）", not missing,
          f"漏接线：{'、'.join(missing)}")

    r = subprocess.run([sys.executable, fm_path, "B", "--theme", "猫"],
                       capture_output=True, text=True)
    blob = (r.stdout or "") + (r.stderr or "")
    check("fill_meta B 真的会报出 preflight 结果（行为判据）",
          "preflight" in blob or "坑1" in blob,
          f"stderr 里没有 preflight 结果：{(r.stderr or '')[-160:]}")

    # 债务预算：B 主题库命中数不得增长
    sys.path.insert(0, HERE)
    import importlib.util
    def _load(name):
        sp = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
        m = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(m)
        return m
    fm = _load("fill_meta")
    pf = _load("preflight")
    themes, order = fm.load_track_b_themes()
    hit = []
    for name in order:
        if any(lv == "BLOCK" for lv, _, _ in pf.check(themes[name].rstrip() + "\n", "B")):
            hit.append(name)
    check("B 主题库命中坑1 的数量不超过已登记债务（5）", len(hit) <= 5,
          f"涨到 {len(hit)} 个：{'、'.join(hit)}——新主题没按硬规则 1 写"
          f"（色相词要换成 hex 或纹理词）")


def test_b_theme_texts_are_actually_prompts():
    """一类 bug：主题加载器把**文档段**当提示词交出去。

    2026-09-23 实测：`load_track_b_themes()["百相"]` 返回的是该节在 crowd-themes.md 里的
    全部内容——4,485 字符的**中文方法说明 + 23 行指标表格 + 一行工作区出图路径**，
    而真正的提示词早已「收编」到 `crowd-100-faces-prompt-v2.md`（该节末尾就这么写着）。
    于是 `fill_meta B --theme 百相` 打印的东西一个英文提示词都没有，用户提交上去
    等于把一张指标表交给模型（硬规则 5 / 坑 8：元信息约 50% 概率被画进画面）。

    判据对**全部 7 个主题**统一施加（不针对百相）。这样将来任何一个主题把档案混进正文，
    都会被立刻抓住：
      · 不得出现 markdown 表格行（指标表的指纹）
      · 不得出现「工作区出图」「generated-images」「### 实测」这类档案痕迹
      · 必须是非空正文，且含英文（类型 B 的提示词硬性要求英文，见坑 12）
    """
    sys.path.insert(0, HERE)
    import importlib.util
    sp = importlib.util.spec_from_file_location("fill_meta", os.path.join(HERE, "fill_meta.py"))
    fm = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(fm)
    themes, order = fm.load_track_b_themes()

    check("类型 B 主题数未变（判据覆盖完整）", len(order) == 7, f"现 {len(order)} 个：{order}")
    bad_tables, bad_archives, bad_lang = [], [], []
    for name in order:
        t = themes[name]
        if any(l.strip().startswith("|") for l in t.splitlines()):
            bad_tables.append(name)
        if any(k in t for k in ("工作区出图", "generated-images", "### 实测")):
            bad_archives.append(name)
        # 判据是「英文字母**总量**」而不是「连续 20 个字母」——英文有成段散文，
        # 但单个单词不会超过 20 个字母（实测把 7 个主题全判错）。写判据时先想清楚
        # 度量的是什么，否则门禁自己制造假红。
        if sum(1 for ch in t if ch.isascii() and ch.isalpha()) < 200:
            bad_lang.append(name)
    check("B 主题正文里没有指标表（档案没被当提示词）", not bad_tables,
          "含表格：" + "、".join(bad_tables))
    check("B 主题正文里没有档案痕迹（实测记录/工作区路径）", not bad_archives,
          "含档案：" + "、".join(bad_archives))
    check("B 主题正文是英文提示词（类型 B 硬规则）", not bad_lang,
          "英文量不足 200 字符：" + "、".join(bad_lang))


def test_fill_meta_track_a_compiler_and_budget():
    """类型 A 编译器（v5.5）：剥离元散文后默认 ≤430 中文字（不触发坑 16），并覆盖变体与简繁轨。"""
    fm = os.path.join(HERE, "fill_meta.py")
    base_a = ["--set", "视觉风格=包豪斯", "--set", "内容主题=通勤",
              "--set", "表达意图=早高峰站台静止等待",
              "--set", "主体形象=巨大混凝土圆拱与红伞人影",
              "--set", "英文主标题=TRANSIT", "--set", "中文短句=所有人都在等",
              "--set", "英文短句=waiting for arrival"]
    r_a = subprocess.run([sys.executable, fm, "A"] + base_a, capture_output=True, text=True)
    cn_len_a = len(re.findall(r"[\u4e00-\u9fff]", r_a.stdout))
    check("类型 A 默认组装通过 preflight 且中文字数 ≤ 430",
          r_a.returncode == 0 and cn_len_a <= 430 and "坑16" not in r_a.stderr,
          f"rc={r_a.returncode} cn={cn_len_a} stderr={r_a.stderr[:120]}")

    r_manpu = subprocess.run([sys.executable, fm, "A", "--manpu"] + base_a,
                             capture_output=True, text=True)
    check("类型 A --manpu 满铺切换正常", r_manpu.returncode == 0 and "满铺型" in r_manpu.stdout,
          f"rc={r_manpu.returncode} {r_manpu.stderr[:120]}")

    # 中文轨：≤430 字、--manpu、简体预警与 --script simp
    base_cn = ["--set", "视觉风格=民国铅印旧宋体", "--set", "内容主题=夜读",
               "--set", "表达意图=灯光落下", "--set", "主体形象=极简台灯剪影",
               "--set", "风格三特点=线框、留白、垂直排布",
               "--set", "中文主标题=夜讀", "--set", "中文短句=燈下獨坐", "--set", "微型句=靜夜"]
    r_cn = subprocess.run([sys.executable, fm, "A", "--cn"] + base_cn,
                          capture_output=True, text=True)
    cn_len_cn = len(re.findall(r"[\u4e00-\u9fff]", r_cn.stdout))
    check("类型 A --cn 默认组装中文字数 ≤ 430（零坑 16 告警）",
          r_cn.returncode == 0 and cn_len_cn <= 430 and "坑16" not in r_cn.stderr,
          f"rc={r_cn.returncode} cn={cn_len_cn} stderr={r_cn.stderr[:120]}")

    r_cn_manpu = subprocess.run([sys.executable, fm, "A", "--cn", "--manpu"] + base_cn,
                                capture_output=True, text=True)
    check("类型 A --cn --manpu 满铺切换正常",
          r_cn_manpu.returncode == 0 and "满铺型" in r_cn_manpu.stdout,
          f"rc={r_cn_manpu.returncode} {r_cn_manpu.stderr[:120]}")

    simp_sets = base_cn[:-6] + ["--set", "中文主标题=夜读", "--set", "中文短句=灯下独坐", "--set", "微型句=静夜"]
    r_simp_warn = subprocess.run([sys.executable, fm, "A", "--cn"] + simp_sets,
                                 capture_output=True, text=True)
    check("--cn 繁体轨传入简体字时发出简繁提醒",
          "简体汉字" in r_simp_warn.stderr, f"stderr={r_simp_warn.stderr[:120]}")

    r_simp_ok = subprocess.run([sys.executable, fm, "A", "--cn", "--script", "simp"] + simp_sets,
                               capture_output=True, text=True)
    check("--cn --script simp 切换简体声明",
          r_simp_ok.returncode == 0 and "简体汉字" in r_simp_ok.stdout,
          f"rc={r_simp_ok.returncode}")

    # 变体与 --canvas-only
    for extra, label in (
        (["--variant", "interleave"] + base_a, "interleave"),
        (["--variant", "wide"] + base_a[:-4] + base_a[-2:], "wide"),
        (["--variant", "rules"] + base_a + ["--set", "主规则=网格", "--set", "辅助规则=四条弧线"], "rules"),
        (["--canvas-only"] + base_a[:8], "canvas-only"),
    ):
        rv = subprocess.run([sys.executable, fm, "A"] + extra, capture_output=True, text=True)
        check(f"类型 A {label} 组装通过且无残留槽位",
              rv.returncode == 0 and "{" not in rv.stdout,
              f"rc={rv.returncode} {rv.stderr[:120]}")


TESTS = [test_fill_meta_track_c, test_fill_meta_track_a_cn,
         test_fill_meta_track_a_compiler_and_budget,
         test_b_theme_texts_are_actually_prompts, test_all_tracks_run_embedded_preflight]
