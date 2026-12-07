#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fill_meta — 机械填槽组装出图提示词（配套 skill: taxue-imagegen）。

设计借鉴 taxue-halftone 的 fill_meta/lint_prompt 流水线，第一性原理：
**模板是已验证资产，不该由 LLM 每次手工重抄**——重抄一次消耗数百 output token，
还可能漏段、漏禁令、漏硬底线。本脚本做外科手术式填槽：精确替换、标点前置校验、
逐字声明与词数自动推导、残留槽位报告，组装完内嵌跑一遍 preflight。

模板单一真源：类型 A = references/poster-v5.md §一 首个代码块；
类型 B = references/crowd-themes.md 各主题节。脚本不内嵌模板文本，改模板只改 md。

用法：
  python3 fill_meta.py A --list
      列出类型 A 全部槽位（西文主标题轨；必填 / 有默认 / 自动推导）
  python3 fill_meta.py A --cn --list
      列出类型 A 中文主标题轨的槽位（汉字巨字做主标题，模板见 poster-v5.md §一·戊）
  python3 fill_meta.py A --set 视觉风格=浮世绘 --set 内容主题=无常 ... [--manpu] [--out FILE] [--allow-partial]
      填槽出稿；{N} 与 {逐字列出} 由 英文主标题/中文短句 自动推导；
      --manpu 按硬底线二选一（poster-v5.md §五）切换满铺型：删纯白背景与顶部留白条款
  python3 fill_meta.py A --cn --set 中文主标题=花 --set 中文短句=旗袍 --set 微型句=少女 ...
      汉字海报出稿；三组「逐字列出」分别由 中文主标题/中文短句/微型句 自动推导（坑 12① 锁字序）
  python3 fill_meta.py B --list
      列出类型 B 全部主题
  python3 fill_meta.py B --theme 鸟
      输出该主题完整英文提示词（正向 + 负向）
"""

import _log
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REF = os.path.join(os.path.dirname(HERE), "references")
SLOT_RE = re.compile(r"\{([^{}]+)\}")

# 有默认值的槽位（填空规则见 poster-v5.md §二）
DEFAULTS = {
    "比例": "2:3",
    "背景色": "明亮纯白（bright pure white），不是浅灰",
}

# 中文主标题轨（--cn）的默认值：铅印/纸本母题下纯白太冷，默认给「hex 写法的极浅纸白」——
# 写色值不写色相词（硬规则 1 / 坑 1：写「米白」= 触发泛黄，写 hex 实测能压住）
DEFAULTS_CN = {
    "比例": "2:3",
    "背景色": "色值 F4F1EA 的极浅纸白，不是浅灰",
    "强调色落点": "朱红局部点睛，仅落在一处细节",
}

# 自动推导槽位 ← 源槽位（两类：西文轨算词数，中文轨逐字声明锁字序）
AUTO_SRC = {
    "N": "英文主标题",
    "把这几个字用顿号逐个列出": "中文短句",
    "把主标题这几个字用顿号逐个列出": "中文主标题",
    "把短句这几个字用顿号逐个列出": "中文短句",
    "把微型句这几个字用顿号逐个列出": "微型句",
}

# 引号与槽位括号在任何文案槽都是非法字符（坑 5 / 坑 8）
FORBIDDEN_COPY = list("“”「」『』\"'‘’【】{}=＝")
FORBIDDEN_PLAIN = list("{}【】")

# 严格简体专属字集（不含简繁共用字如「夜/花/旗/袍/少/女」），用于 --cn 默认繁体轨防简繁混用
SIMP_ONLY_CHARS = set(
    "读灯独静写画书车门风飞龙马鸟鱼语说请让这为与东丝两严丰临举义乐习乡买乱争"
    "亚产亲亿仅从仓仪们价众优会伟传伤伦伪体佣侠侣保信修俯俱倒借倦值倾假偏偿储"
    "儿党兰关兴养内册军农冠冯冲决况冻净凑凌凤凭凯击凿划刘则创删剂剑剧劝办务动"
    "励劲劳势勤汇区医华协单卖卢卫厂厅历厉压厌厕厢县参双发变叠叶号叹听启响哑哗唤"
    "喷国图圆圣场坏块坚坛坝坟坠垄垦垫墙增声处备复夏头夸夺奋奖奥妇妈妹妻姐姑"
    "姓威娇学宝实审宪宫宽宾宿密对寻导寿将尘尚尝尤尧尽层属岁岂岗岛岩岭岳岸峡"
    "峰币师帅帐带常干广庄庆库应底店庙府庞废开异弃张弥弦弹归当录彦彻态怀怜思"
    "总恋恳恶恼悬惊惨惯战户扩扫扬扰扶批找技抄把抑抓投抗折抢护报拟拥拨择挂挡"
    "挣挤挥损换据捷扫授掉掌排探接控推掩措掷提插握援搅搜摆摇摊摔摘摩摸撑撒撕"
    "撞撤播操擎擦支政敌敛数整斋断旋无时昼显晋晒晓晕暂术机杀杂权条来杨极构林"
    "果枝枪枫架柏某染柜标栈栏树校样根格桂桃框案桌档桥桦桩梦检棉棋棒棚森棱植"
    "楼概榜模横樱橱栏欣欧欲欢步岁历归残杀毁毕毛气氢氧氨氯水汇汉汗汝江池汤汪"
    "汹汽汰汲决没冲沙沟没沪沉没浅法泛波注泪泥泽洁洋洒洗洛洞津洪洲活洽派流浅"
    "测济浑浓浙浚浦浩浪浮浴海浸涂消涉涌涛涨润涧涩淋淡净深混清渐渡渣温港渴游"
    "湖湘湾湿溃溅滞满滤滥滨滩滴演漠漫漱涨潜潮澄澈澎澜澡泽澳激浊浓濒济湿火灭"
    "灰灵灶灾灿炉炎炒炕炖炜炫炮炼烁烂烈烛烟烦烧热焕焖焦焰然煌煤照煮熏熄熊熟"
    "燃爱爷牵特牺犊犬状犹狂狐狗狠独狭狮狱猎猫献玄率玉王玛玩环现玲玻珀珊珍珠"
    "班球理琉琐琢琳琴琼瑶瓜瓦瓶瓷电画畅留略番畴疏疑疗疯症疮痛痪瘤瘦瘫瘪白百"
    "皱盒盖盘盛盗盟尽监盘卢目直盲看真眠睁着睛睡督瞒瞩矛矫矿码研砖砚砍破砸硬"
    "确碑碗碟碧碰碱碳磁磨礼社祈祖神祝祥祸福禅离秀私秋科秒秘租秤秦积称移稀税"
    "程稳稿稻稼谷穷窑窗立竞章童端竹竿笔笋笑第笼等筋筑策筛筹签简算管箱节范"
    "苇苍苏茎苗若苦英茅苹范茶草荒荣药荷获莱莲获莹营萧萨落著葛葡蒂蒋蒙蒜蒲蒸"
    "蓄蓝蔓蔗蔽蕊蕴蕾薄薪薯藏虫虽虾蚁蚂蚊蚕蛇蛋蛙蛮融蚁表衬补装裤里复见观规"
    "觅视览觉计订认讨让训议讯记讲讳讶许讹论讼讽设访证评识诈诉诊词译试诗诚话"
    "诞询该详语误诱诲说诵请诸诺读课谁调谅谈谊谋谍谎谐谜谢谣谨谬谱谷豆象豪猪"
    "貌贝贞负贡财责贤败账货质贩贪贫贬购贮贯贱贴贵贷贸费贺贼贾贿资赏赐赔赖赚"
    "赛赞赠赢赤赫走赴赵赶起趁超越趋趣足跃践踏踩踪身躯车轧轨轩转轮软轰轻载较"
    "辅辆辈辉辑输辖辞辩农边辽达迁过迈迎运近返还这进远违连迟追退送适逃选逊递"
    "透逐途通逛逝速造逢连逻逼逾遇遍道遗遥遭遮遵避邀邓那邦邪邮邻郁郊郎郑郝郡"
    "部郭都酒酱酿采释里重野量金鉴针钉钊钙钝钞钟钠钢钦钧铃铁钻铜铝铭铲银铸铺"
    "链销锁锄锅锋锌锐错锡锣锤锦锭键锯镇镜长门闪闭问闯闰闲间闷闸闹闻阀阁阅"
    "阔队防阳阴阵阶阻阿附际陆陈降限院除险陪陵陶陷隅隆随隐隔障难雏雕雨雪雾需"
    "震霉霍霜霞露青静非面革鞋韦韩音韵响页顶顷项顺须顽顾顿颁颂预领颇颈频颗题"
    "颜额颠风飒飞饥饭饮饰饱饲饺饼饿馆首香马驭驯驰驱驳驴驶驻驼驾驿骄验惊骨高"
    "鬼魂魅魔鱼鲁鲜鲤鲸鳄鸟鸡鸣鸥鸦鸭鸽鸿鹅鹊鹏鹤鹰盐麦麻黄黎黑默齐齿龄龙龟"
)


def fail(msg):
    print(f"fill_meta: {msg}", file=sys.stderr)
    sys.exit(2)


def _parse_sets(args):
    """合并 --json（文件 / '-' stdin / 内联 JSON 对象）与 --set KEY=VALUE（--set 优先）。"""
    sets = {}
    spec = getattr(args, "json_spec", None)
    if spec:
        raw = spec.strip()
        if raw == "-":
            text = sys.stdin.read()
        elif raw.startswith("{"):
            text = raw
        else:
            if not os.path.exists(raw):
                fail(f"--json 文件不存在：{raw}")
            text = open(raw, encoding="utf-8").read()
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as e:
            fail(f"--json 解析失败：{e}")
        if not isinstance(obj, dict):
            fail("--json 顶层必须是 JSON 对象（{槽位名: 值}）")
        for k, v in obj.items():
            if v is not None:
                sets[str(k).strip()] = str(v).strip()
    for pair in args.set or []:
        if "=" not in pair:
            fail(f"--set 需要 KEY=VALUE：{pair}")
        key, value = pair.split("=", 1)
        sets[key.strip()] = value.strip()
    return sets


def _fail_missing_slots(missing, all_slots):
    """自愈报错：缺必填槽时直接给出全部合法槽位名与示例，省去再跑 --list。"""
    hint = "、".join(all_slots)
    sample = " ".join(f"--set {m}=..." for m in missing[:3])
    fail(f"缺必填槽位：{'、'.join(missing)} | 全部槽位：{hint} | 示例：{sample}（--allow-partial 允许半成品）")


def write_out(path, text):
    """把组装结果写到 --out。**写失败是环境问题，不是内容问题**（2026-09-23 修）。

    此前四处都直接 `open(args.out, "w").write(...)`：目录不存在 → FileNotFoundError、
    `--out` 传目录 → IsADirectoryError，两者都是**未捕获异常 = 退出码 1**，而 1 在本脚本
    的契约里表示「preflight 有阻断项」——调用方会把「没写成功」读成「提示词有问题」。
    而 prompt 全文此时已经打到 stdout，很容易被当成「写成功了、只是有阻断」。

    故：目录先建；目标是目录则明确报错；写失败统一退出码 4（与 1/2 区分开）。
    """
    d = os.path.dirname(os.path.abspath(path))
    if os.path.isdir(path):
        fail(f"--out 指向的是一个目录：{path}（应给文件路径）")
    try:
        if d:
            os.makedirs(d, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        print(f"fill_meta: --out 写入失败（环境问题，不是提示词问题）：{e}", file=sys.stderr)
        sys.exit(4)
    print(f"written: {path}", file=sys.stderr)


def load_track_a_template():
    """从 poster-v5.md 提取 §一 首个代码块（单一真源，不内嵌副本）。"""
    path = os.path.join(REF, "poster-v5.md")
    text = open(path, encoding="utf-8").read()
    m = re.search(r"^```$\n(.*?)^```$", text, re.S | re.M)
    if not m:
        fail("poster-v5.md 中没有找到 §一 模板代码块")
    return m.group(1).rstrip() + "\n"


def load_track_a_cn_template():
    """从 poster-v5.md §一·戊 提取中文主标题轨模板（单一真源，不内嵌副本）。

    为什么单开一条轨（2026-09-24）：§一 主模板的【三组文案】段把「英文主标题」写成必填槽，
    而汉字海报没有英文主标题——填不进去就只能手写提示词，一手写就绕过全部硬底线
    （顶部留白、三级字高比例、单一文字带、网点禁区），实测后果是画面不和谐
    （paper% 58.5 / sat 32.1 / base 176，顶部被网点画满）。故把汉字版固化为第二条轨。

    定位方式：找含「一·戊」的小节标题，取其后的第一个 fenced 块；找不到就明确报错，
    不静默回退到西文轨（回退 = 用英文骨架出中文海报，正是要防的事）。
    """
    path = os.path.join(REF, "poster-v5.md")
    text = open(path, encoding="utf-8").read()
    m = re.search(r"^#{2,4}\s*.*一·戊.*$", text, re.M)
    if not m:
        fail("poster-v5.md 中没有找到 §一·戊 小节（中文主标题轨模板）")
    sec = text[m.end():]
    blk = re.search(r"^```\n(.*?)^```$", sec, re.S | re.M)
    if not blk:
        fail("poster-v5.md §一·戊 中没有找到 fenced 模板代码块")
    return blk.group(1).rstrip() + "\n"


def parse_slot(label):
    """槽位标签形如「比例，默认 2:3」→ (标签, 默认值 or None)。"""
    if "，默认" in label:
        name, _, default = label.partition("，默认")
        return name.strip(), default.strip()
    return label.strip(), None


def run_preflight(prompt, track, blocking=True):
    """组装结果直接过 preflight；返回 (是否有阻断, 输出行)。

    `blocking=False` 时**只报不拦**：调用方负责决定退出码。当前只有类型 B 用它，
    原因见 `do_track_b` 的注释。
    """
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "preflight", os.path.join(HERE, "preflight.py"))
        pf = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pf)
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ preflight 加载失败（{e}），请手动执行 preflight.py", file=sys.stderr)
        return False, []
    findings = pf.check(prompt, track)
    lines = []
    blocks = 0
    for level, pit, msg in findings:
        mark = "❌" if level == "BLOCK" else "⚠️"
        blocks += level == "BLOCK"
        lines.append(f"{mark} [{pit}] {msg}")
    if not findings:
        lines.append("✅ preflight 通过：无已知坑触发")
    return (blocks > 0 if blocking else False), lines


def _apply_a_variants(template, args, sets):
    """条件编译：把 #一·乙(interleave) / #一·丙(wide) / #一·丁(rules) / --canvas-only /
    --vertical-title / --script 组装进类型 A，消灭手工复制模板。"""
    cn = getattr(args, "cn", False)
    variant = getattr(args, "variant", "standard")
    canvas_only = getattr(args, "canvas_only", False)
    script = getattr(args, "script", "trad")

    if cn and variant == "interleave":
        fail("--cn 本身就是主标题穿插轨，无需再传 --variant interleave")
    if cn and variant == "wide":
        fail("--cn 当前仅固化竖版骨架；横版 16:9 请用类型 A --variant wide")

    result = template

    # 中文轨简繁一致性：默认繁体，检测简体专属字或按 --script simp 切换
    if cn:
        if script == "simp":
            result = result.replace("全部文字为繁体汉字", "全部文字为简体汉字")
        else:
            bad = sorted({ch for k in ("中文主标题", "中文短句", "微型句")
                          for ch in sets.get(k, "") if ch in SIMP_ONLY_CHARS})
            if bad:
                print(f"⚠️ 检测到简体汉字「{''.join(bad[:8])}」，--cn 默认要求繁体汉字；"
                      f"建议改为繁体或加 --script simp，避免简繁混用", file=sys.stderr)

    # 图形规则系统（#一·丁）
    if variant == "rules":
        main_rule = sets.get("主规则", "正交网格或几何结构线构建主体轮廓，密度变化承担明暗")
        aux_rule = sets.get("辅助规则", "局部半调点阵与少数明确运动弧线，仅此两项不再叠加其余特效")
        result = result.replace(
            "\n版面硬底线：",
            f"\n图形规则系统（全图只用以下规则，不额外叠加杂乱纹理或特效）：\n"
            f"- 主规则：{main_rule}\n- 辅助规则：{aux_rule}\n\n版面硬底线：",
        )

    # 穿插型（#一·乙）或横版 16:9（#一·丙）
    if not cn and variant == "interleave":
        pos = sets.get("穿插位置", "与主体交叠处")
        result = re.sub(
            r"- 底部文字带（[\s\S]*?(?=\n\n三组文案均不出现引号字符)",
            f"- 主标题穿插：英文主标题内容只有 {{N}} 个词：{{英文主标题}}，在整张海报中只出现一次，穿插在画面中部{pos}\n"
            f"- 底部文字带（独立置于画面最底部，与主体完全分离、无分隔线或框线；除主标题与以下两行外画面无其他文字、数字或符号）：\n"
            f"  第二行中字（中文短句，字高约为主标题 22%，必须恰好是这几个字，依次为：{{把这几个字用顿号逐个列出}}）：{{中文短句}}\n"
            f"  第三行小字（英文短句，字高约为主标题 12%，清楚可读）：{{英文短句}}",
            result,
        )
    elif not cn and variant == "wide":
        result = result.replace("设计一张竖版 {比例，默认 2:3}", "设计一张横版 {比例，默认 16:9}")
        result = result.replace(
            "- 顶部 25% 为连续留白，是背景色的直接延续，不得画成纸条或实体色块",
            "- 画面上方 25% 与画面右侧保持连续留白，是背景色的直接延续，不得画成纸条或实体色块",
        )
        pos = sets.get("穿插位置", "中左侧主体区域")
        result = re.sub(
            r"- 底部文字带（[\s\S]*?(?=\n\n三组文案均不出现引号字符)",
            f"- 两级文字编排（全图只出现这两组文字，绝不放右下角署名区）：\n"
            f"  主标题（{{N}} 个词，全图只出现一次，穿插在画面{pos}）：{{英文主标题}}\n"
            f"  副标题（字高约为主标题 12%，放在画面右侧约三分之二高度的安静留白区，清楚可读）：{{英文短句}}",
            result,
        )
        result = result.replace("三组文案均不出现引号字符", "两级文案均不出现引号字符")

    # 纯底图 / 混合排版模式（为阶段 2 本地确定性排版预留干净安全区）
    if canvas_only:
        tail_anchor = r"(?=\n\n(?:三组文案|两级文案|文案不出现引号))"
        if cn or variant in ("interleave", "wide"):
            result = re.sub(
                r"- 底部文字带（[\s\S]*?" + tail_anchor,
                "- 底部留白区：画面底部留出足够容纳两行短句的干净背景安全区；除画面中穿插的主标题外，画面任何位置不渲染其他文字、字母、数字或标点",
                result,
            )
            result = re.sub(
                r"  副标题（[^\n]*\n?",
                "  底部与右侧留出安静背景安全区，除主标题外不渲染副标题或其他文字\n",
                result,
            )
        else:
            result = re.sub(
                r"- 底部文字带（[\s\S]*?" + tail_anchor,
                "- 底部留白区：画面底部留出足够容纳三行标题的干净背景安全区；全图无任何文字、字母、数字、标点或符号",
                result,
            )
            result = result.replace(
                "三组文案均不出现引号字符、不带多余标点、无 logo 或水印。",
                "全图不出现任何文字或引号字符，无 logo 或水印。",
            )

    return result


def do_track_a(args):
    cn = getattr(args, "cn", False)
    variant = getattr(args, "variant", "standard")
    canvas_only = getattr(args, "canvas_only", False)
    template = load_track_a_cn_template() if cn else load_track_a_template()
    template = _apply_a_variants(template, args, {})
    defaults = dict(DEFAULTS_CN if cn else DEFAULTS)
    if variant == "wide":
        defaults["比例"] = "16:9"
    slots = [(m.group(1)) for m in SLOT_RE.finditer(template)]

    # 解析槽位标签与默认值
    named = {}
    for raw in slots:
        name, default = parse_slot(raw)
        named[raw] = (name, default or defaults.get(name))

    auto_slots = {raw for raw, (name, _) in named.items() if name in AUTO_SRC}
    required = [name for raw, (name, default) in named.items()
                if default is None and raw not in auto_slots]

    if args.list:
        tag = "·中文主标题轨（--cn）" if cn else (f"·变体 {variant}" if variant != "standard" else "（v5.5）")
        if canvas_only:
            tag += " [canvas-only]"
        print(f"类型 A{tag}：{len(slots)} 个槽位，"
              f"其中必填 {len(required)}，"
              f"自动推导 {len(auto_slots)}，有默认 {len(slots) - len(required) - len(auto_slots)}")
        for i, raw in enumerate(slots, 1):
            name, default = named[raw]
            if name in AUTO_SRC:
                kind = "自动推导"
                note = f"← 由 {AUTO_SRC[name]} 计算"
            elif default:
                kind = f"默认「{default}」"
                note = ""
            else:
                kind = "必填"
                note = ""
            print(f"  #{i} 「{name}」 {kind}{note}")
        return

    sets = _parse_sets(args)

    # 重新执行一次含 sets 的变体校验（如 --cn 简繁预警、rules 自定义规则）
    if cn or variant == "rules" or "穿插位置" in sets:
        template = load_track_a_cn_template() if cn else load_track_a_template()
        template = _apply_a_variants(template, args, sets)
        slots = [(m.group(1)) for m in SLOT_RE.finditer(template)]
        named = {}
        for raw in slots:
            name, default = parse_slot(raw)
            named[raw] = (name, default or defaults.get(name))
        auto_slots = {raw for raw, (name, _) in named.items() if name in AUTO_SRC}
        required = [name for raw, (name, default) in named.items()
                    if default is None and raw not in auto_slots]

    # 标点前置校验：文案类槽位禁引号与标注字符（坑 5 / 坑 8）
    # 「微型句」也要算文案类——它和中文短句一样会被巨字渲染，只是字级更小。
    def is_copy_slot(key):
        return "标题" in key or "短句" in key or key.endswith("句")

    for key, value in sets.items():
        forbidden = FORBIDDEN_COPY if is_copy_slot(key) else FORBIDDEN_PLAIN
        hit = [c for c in forbidden if c in value]
        if hit:
            fail(f"--set {key}=… 含非法字符「{''.join(hit)}」：{value}（坑 5/8：文案禁引号与标注字符）")
    # 坑 8 精准拦截：只拦权重/比例/尺寸元信息（= 100、100:22:12、25%、12px），
    # 放行合法的产品型号与年份数字（M4、Step 5、Hy4、2026），避免误杀逼出 --canvas-only 绕路
    meta_num_re = re.compile(r"(?:=\s*\d|\d+\s*:\s*\d+|\d+\s*%|权重|\b\d+\s*(?:px|pt|mm|cm)\b)", re.I)
    for key in ("英文主标题", "中文主标题", "中文短句", "微型句"):
        if key in sets and meta_num_re.search(sets[key]):
            fail(f"--set {key}=… 含疑似权重/比例元信息（会被画进画面，坑 8）：{sets[key]}")

    # 中文主标题轨：巨字必须是**纯汉字**，且笔画数要压得住
    # （2026-09-23 实测：20 画以上的字如「簪」必被模型写崩成伪字，15 画以内才稳）
    if cn and "中文主标题" in sets:
        title = sets["中文主标题"].replace(" ", "")
        if not title or not all("\u4e00" <= ch <= "\u9fff" for ch in title):
            fail("--set 中文主标题=… 只能是汉字（不出现拼音、英文、数字或标点）")
        if len(title) > 2:
            print(f"⚠️ 巨字主标题 {len(title)} 字（{title}）：字越多、单字笔画越多越容易崩成伪字；"
                  "建议 1–2 字且单字笔画 ≤ 15（坑：20 画以上必崩）", file=sys.stderr)

    # 自动推导（N = 英文词数；中文轨的「逐字列出」= 锁字序的顿号串，坑 12①）
    for raw in slots:
        name, _ = named[raw]
        if name not in AUTO_SRC:
            continue
        src = AUTO_SRC[name]
        if src not in sets:
            continue
        value = sets[src]
        sets.setdefault(name, str(len(value.split())) if name == "N"
                        else "、".join(value.replace(" ", "")))

    # 缺槽报告
    missing = [name for name in required if name not in sets]
    if missing and not args.allow_partial:
        all_names = [named[raw][0] for raw in slots if raw not in auto_slots]
        _fail_missing_slots(missing, all_names)

    # 精确替换（同标签多槽按顺序消费）
    result = template
    consumed = set()
    for raw in slots:
        name, default = named[raw]
        if name in consumed:
            continue
        value = sets.get(name, default)
        if value is None:
            continue
        result = result.replace("{" + raw + "}", value)
        consumed.add(name)

    leftover = re.findall(r"\{[^{}]+\}", result)
    if leftover and not args.allow_partial:
        fail(f"组装后仍有 {len(leftover)} 个残留槽位：{leftover[:5]}（--allow-partial 允许半成品）")

    # 按需附加竖排多词规则（坑 11）：仅在显式 --vertical-title 且英文主标题 ≥2 词时注入，不污染常规横向标题
    if getattr(args, "vertical_title", False) and not cn:
        words = sets.get("英文主标题", "").split()
        if len(words) > 1:
            result = result.rstrip() + "\n主标题竖排时拆成两个独立竖列左右并列，逐字母清晰独立，相邻两词首末字母不连写。\n"

    # 满铺型二选一（poster-v5.md §五，2026-09-06 实测）：删纯白背景与顶部留白两条硬底线
    if getattr(args, "manpu", False):
        result, n1 = re.subn(r"- 背景：单一均匀纯色 [^\n]*\n", "", result)
        result, n2 = re.subn(r"- (?:顶部 25% 为连续留白|顶部百分之二十五为连续留白|画面上方 25% 与画面右侧保持连续留白)[^\n]*\n", "", result)
        if n1 and n2:
            result = result.replace(
                "版面硬底线：\n",
                "版面硬底线：\n- 主体为满铺型：场景铺满画面，纯白背景与顶部留白条款已按二选一主动放弃\n",
            )
            result = result.replace(
                "汉字字形与版面：\n",
                "汉字字形与版面：\n- 主体为满铺型：场景铺满画面，纯白背景与顶部留白条款已按二选一主动放弃\n",
            )
            print("manpu: 已切换满铺型（删除纯白背景 + 顶部留白条款）", file=sys.stderr)
        else:
            fail("manpu: 模板中未找到纯白/留白硬底线原文，模板可能已改动，请人工处理")

    print(result)
    blocked, lines = run_preflight(result, "A")
    for line in lines:
        print(line, file=sys.stderr)
    if args.out:
        write_out(args.out, result)
    sys.exit(1 if blocked else 0)


THEME_ALIASES = {
    "鸟": "主题一：鸟", "猫": "主题二：猫", "狗": "主题三：狗",
    "合影": "主题四", "休息": "主题四", "前行": "主题四",
    "百相": "主题五",
}


def _parse_crowd_themes():
    """把 crowd-themes.md 拆成 {主题别名: 正文}。大多数主题的正文就是提示词，
    例外见 EXTERNAL_THEME_PROMPTS。"""
    path = os.path.join(REF, "crowd-themes.md")
    text = open(path, encoding="utf-8").read()
    parts = re.split(r"(?m)^(## .*)$", text)
    themes = {}
    order = []
    for i in range(1, len(parts), 2):
        head = parts[i].strip()
        body = parts[i + 1]
        for alias, key in THEME_ALIASES.items():
            if head.startswith("## " + key):
                # 主题四按变体小节再拆
                if key == "主题四":
                    subs = re.split(r"(?m)^### ", body)
                    neg = ""
                    for sub in subs:
                        title_line = sub.split("\n")[0]
                        if "共用负向" in title_line:
                            neg = "### " + sub
                            continue
                        for a in ("合影", "休息", "前行"):
                            if a in title_line and a not in themes:
                                themes[a] = "### " + sub
                                order.append(a)
                    for a in ("合影", "休息", "前行"):
                        if a in themes and neg:
                            themes[a] = themes[a].rstrip() + "\n\n" + neg
                    continue
                themes[alias] = "## " + head[3:] + body
                order.append(alias)
    return themes, order


# 「正文即提示词」的例外。百相那一节在 crowd-themes.md 里留的是**档案**：
# 主题设计原理、变化轴、实测 v1/v2 的指标表、修复方向。真正的提示词已收编到独立文件
# （见该节末尾「完整提示词 v1 / v2 已收编为…」一行）。
#
# 这个例外不修会怎样（2026-09-23 实测）：`fill_meta B --theme 百相` 会把 4,485 字符的
# **中文方法说明 + 23 行指标表格 + 一行工作区出图路径**整段打印出来当提示词，
# 而真正的提示词一个字母都不在里面。与硬规则 5（元信息与内容物理分离）直接冲突——
# 那段东西一旦提交，指标表就有约 50% 概率被画进画面（坑 8）。
# 指向 v2 而不是 v1：SKILL.md §1/§4 写明的就是「v2（修复版）」。
EXTERNAL_THEME_PROMPTS = {"百相": "crowd-100-faces-prompt-v2.md"}


def load_prompt_block(path):
    """取文件里**第一个 fenced 代码块**——本技能约定的「可直接提交的提示词」存放形态。"""
    text = open(path, encoding="utf-8").read()
    m = re.search(r"^```\n(.*?)^```$", text, re.S | re.M)
    if not m:
        fail(f"{os.path.basename(path)} 里没有 fenced 提示词块")
    return m.group(1).rstrip() + "\n"


def load_track_b_themes():
    """从 crowd-themes.md 拼出类型 B 的 7 个主题；正文即提示词，例外见下表。"""
    themes, order = _parse_crowd_themes()
    for alias, fname in EXTERNAL_THEME_PROMPTS.items():
        if alias in themes:
            themes[alias] = load_prompt_block(os.path.join(REF, fname))
    return themes, order


def do_track_b(args):
    themes, order = load_track_b_themes()
    if args.list:
        print(f"类型 B：{len(order)} 个主题（提示词必须英文，默认 1024x1536）")
        for a in order:
            print(f"  {a}")
        return
    if not args.theme:
        fail("需要 --theme 主题名（--list 查看）")
    if args.theme not in themes:
        fail(f"主题「{args.theme}」不存在；可选：{'、'.join(order)}")
    section = themes[args.theme].rstrip() + "\n"
    print(section)
    note = (
        "\n--- 出图提示（fill_meta 自动附加，不进 prompt）---\n"
        "1. 提交「正向提示词」代码块全文；负向提示词按原工作流并入或单独处理\n"
        "2. 建议尺寸 1024x1536（2:3），quality=high\n"
        "3. 出图后跑 measure.py 验收（白底 30–65%、R-B<3、sat 20–60）\n"
    )
    print(note, file=sys.stderr)
    if args.out:
        write_out(args.out, section)
    # 2026-09-23 修：**类型 B 此前从未跑过内嵌 preflight**——A/C/E 三个 do_track_* 都有
    # `run_preflight(...)`，只有 B 漏了接线，而 SKILL.md §3 步 2 与 §8 都写着
    # 「A/B/C/E 全走它，组装完自动过 preflight」。文档说检查过、代码没检查，是最坏的一种
    # 不一致：用户会以为已经拦过了。（同 v1.20.1 那个「定义了但 main() 漏接线、从未跑过
    # 的回归测试」属同一类。）
    #
    # 为什么这一处**只报不拦**：B 的 prompt 正文就是主题库整段内容（全英文、历史实测 pass），
    # 而实测 7 个主题里 5 个携带色相词——4 个是共用的调色板句
    # `cream white, warm grey, grey-brown`，1 个（百相）命中在**文档段**里。
    # 直接改成拦会让文档里的默认入口 `fill_meta B --theme 猫` 当场退出 1。
    # 改主题库要用 §一·丙 已定的写法（色相词换成 hex）并重跑出图验证，属内容改动，
    # 已登记在 CHANGELOG 待实施；本轮先把「检查」这件事实补齐并如实报出来。
    blocked_b, lines_b = run_preflight(section, "B", blocking=False)
    for line in lines_b:
        print(line, file=sys.stderr)
    if any(l.startswith("❌") for l in lines_b):
        print("note  类型 B 的命中项**不阻断**（主题库为整段实测内容，改动需重跑验证）；"
              "逐条看过再提交，见 CHANGELOG「待实施」", file=sys.stderr)


def load_track_c_template():
    """从 packaging-editorial.md §一 提取代码块（单一真源，槽位用【】）。"""
    path = os.path.join(REF, "packaging-editorial.md")
    text = open(path, encoding="utf-8").read()
    m = re.search(r"^```\n(.*?)^```$", text, re.S | re.M)
    if not m:
        fail("packaging-editorial.md 中没有找到 §一 模板代码块")
    return m.group(1).rstrip() + "\n"


def load_track_e_template():
    """从 multigrid-layout.md §一 提取代码块（单一真源，槽位用【】）。"""
    path = os.path.join(REF, "multigrid-layout.md")
    text = open(path, encoding="utf-8").read()
    # §一 之后的第一个代码块才是模板（§四 另有示例代码块）
    sec1 = text.split("## 一、元提示词模板", 1)
    if len(sec1) < 2:
        fail("multigrid-layout.md 中没有找到 §一 标题")
    m = re.search(r"^```\n(.*?)^```$", sec1[1], re.S | re.M)
    if not m:
        fail("multigrid-layout.md §一 中没有找到模板代码块")
    return m.group(1).rstrip() + "\n"


# 格数槽位与「逐格清单」条数的对应：清单用「、」分隔，条数必须等于格数
GRID_COUNT_SLOT = "格数"
CELL_LIST_SLOT = "逐格清单"


def do_track_e(args):
    """类型 E 多格排版：按槽位名替换【】，校验格数与清单条数一致，组装完过 preflight。"""
    template = load_track_e_template()
    slots = re.findall(r"【([^】\n]+)】", template)
    unique = []
    for s in slots:
        if s not in unique:
            unique.append(s)

    if args.list:
        print(f"类型 E（多格排版）：{len(slots)} 处槽位，{len(unique)} 个不同名")
        for i, s in enumerate(unique, 1):
            n = slots.count(s)
            print(f"  #{i} 【{s}】" + (f"  ×{n}" if n > 1 else ""))
        return

    sets = _parse_sets(args)

    missing = [s for s in unique if s not in sets and not args.allow_partial]
    if missing:
        fail("缺槽位：" + "、".join(f"【{m}】" for m in missing)
             + "（--list 查看全部；--allow-partial 允许半成品）")

    # 格数 × 逐格清单条数一致性（2026-09-12：本类型最容易出的低级错）
    if GRID_COUNT_SLOT in sets and CELL_LIST_SLOT in sets:
        try:
            want = int(re.sub(r"[^0-9]", "", sets[GRID_COUNT_SLOT]) or "0")
        except ValueError:
            want = 0
        got = len([x for x in re.split(r"[、,，;；]", sets[CELL_LIST_SLOT]) if x.strip()])
        if want and got != want:
            fail(f"格数({want}) 与 逐格清单({got} 条) 不一致 —— "
                 "清单用「、」分隔，条数必须等于格数（见 multigrid-layout.md 硬规则 6）")

    result = template
    for s in unique:
        if s in sets:
            result = result.replace(f"【{s}】", sets[s])

    leftover = re.findall(r"【[^】\n]{1,40}】", result)
    if leftover and not args.allow_partial:
        fail(f"组装后仍有 {len(leftover)} 个残留槽位：{leftover[:5]}（--allow-partial 允许半成品）")

    print(result)
    blocked, lines = run_preflight(result, "E")
    for line in lines:
        print(line, file=sys.stderr)
    if args.out:
        write_out(args.out, result)
    sys.exit(1 if blocked else 0)


def do_track_c(args):
    """类型 C 包装 Mockup：按槽位名替换【】，缺槽报错，组装完过 preflight。"""
    template = load_track_c_template()
    slots = re.findall(r"【([^】\n]+)】", template)

    # 同名字槽位（如【色A】出现两次）一次赋值全部替换
    unique = []
    for s in slots:
        if s not in unique:
            unique.append(s)

    if args.list:
        print(f"类型 C（写实包装 Mockup）：{len(slots)} 处槽位，{len(unique)} 个不同名")
        for i, s in enumerate(unique, 1):
            n = slots.count(s)
            print(f"  #{i} 【{s}】" + (f"  ×{n}" if n > 1 else ""))
        return

    sets = _parse_sets(args)

    # 文案类槽位禁引号（坑 5）；【+色B】是前缀槽位，允许留空
    for key, value in sets.items():
        if key in ("词1", "词2", "品类英文", "规格"):
            hit = [c for c in FORBIDDEN_COPY if c in value]
            if hit:
                fail(f"--set {key}=… 含非法字符「{''.join(hit)}」：{value}（坑 5：文案禁引号）")

    missing = [s for s in unique if s not in sets and not args.allow_partial]
    if missing:
        fail("缺槽位：" + "、".join(f"【{m}】" for m in missing)
             + "（--list 查看全部；--allow-partial 允许半成品）")

    result = template
    for s in unique:
        if s in sets:
            result = result.replace(f"【{s}】", sets[s])

    # 可留空槽位（单专色时 【+色B】 为空）→ 连同紧邻的空括号一并清掉，
    # 避免出现「深焙棕（）。」这种残留（2026-09-08 实测发现）。
    result = re.sub(r"（\s*）", "", result)
    result = re.sub(r"\(\s*\)", "", result)

    leftover = re.findall(r"【[^】\n]{1,40}】", result)
    if leftover and not args.allow_partial:
        fail(f"组装后仍有 {len(leftover)} 个残留槽位：{leftover[:5]}（--allow-partial 允许半成品）")

    print(result)
    blocked, lines = run_preflight(result, "C")
    for line in lines:
        print(line, file=sys.stderr)
    if args.out:
        write_out(args.out, result)
    sys.exit(1 if blocked else 0)


def main():
    ap = argparse.ArgumentParser(description="机械填槽组装出图提示词（taxue-imagegen）")
    ap.add_argument("track", choices=["A", "B", "C", "E"],
                    help="A=竖版概念海报，B=手绘群像，C=包装 Mockup，E=多格排版")
    ap.add_argument("--set", action="append", help="KEY=VALUE，可多次")
    ap.add_argument("--json", dest="json_spec",
                    help="用 JSON 一次传全部槽位（文件路径 / '-' 读 stdin / 内联 '{...}'）；--set 可覆盖单项")
    ap.add_argument("--theme", help="类型 B 主题名（--list 查看）")
    ap.add_argument("--manpu", action="store_true", help="类型 A 满铺型：删纯白背景与顶部留白硬底线（二选一）")
    ap.add_argument("--cn", action="store_true",
                    help="类型 A 中文主标题轨：汉字巨字做主标题（笔画 ≤15、1–2 字为佳），"
                         "三组文案全为汉字，模板见 poster-v5.md §一·戊")
    ap.add_argument("--variant", choices=["standard", "interleave", "wide", "rules"],
                    default="standard",
                    help="类型 A 结构变体：standard(默认竖版底带) / interleave(穿插) / wide(16:9 两级) / rules(图形规则系统)")
    ap.add_argument("--script", choices=["trad", "simp"], default="trad",
                    help="配合 --cn：指定繁体(trad，默认)或简体(simp)汉字")
    ap.add_argument("--vertical-title", action="store_true",
                    help="配合类型 A 多词英文主标题竖排时注入防字母连写保护（坑 11）")
    ap.add_argument("--canvas-only", action="store_true",
                    help="仅输出纯净视觉底图提示词（预留底部安全区，留待本地排版合成）")
    ap.add_argument("--list", action="store_true", help="列出槽位/主题")
    ap.add_argument("--out", help="写入文件")
    ap.add_argument("--allow-partial", action="store_true", help="允许缺槽/残留槽位（半成品）")
    args = ap.parse_args()
    if args.cn and args.track != "A":
        fail("--cn 只用于类型 A（中文主标题轨）")
    if (args.variant != "standard" or args.canvas_only or args.vertical_title) and args.track != "A":
        fail("--variant / --canvas-only / --vertical-title 只用于类型 A")
    if args.track == "A":
        do_track_a(args)
    elif args.track == "B":
        do_track_b(args)
    elif args.track == "C":
        do_track_c(args)
    else:
        do_track_e(args)


if __name__ == "__main__":
    _log.run("fill_meta", main)
