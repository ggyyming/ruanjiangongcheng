"""离线通用校对。只提供有原文依据的疑点，不替作者修改文字。"""

import re

from .report_checks import finding, structure

SPELLING = {
    "用户登路": "用户登录",
    "系统登路": "系统登录",
    "登陆界面": "登录界面",
    "按扭": "按钮",
    "登陆帐号": "登录账号",
    "登陆功能": "登录功能",
    "注册帐户名": "注册账户名",
    "因该完成": "应该完成",
    "以经完成": "已经完成",
    "以经提交": "已经提交",
    "因该提供": "应该提供",
    "操做": "操作",
    "需秋": "需求",
    "测式报告": "测试报告",
    "测式用例": "测试用例",
    "侧试": "测试",
    "结杲": "结果",
    "资科": "资料",
    "录人信息": "录入信息",
    "备份文挡": "备份文档",
    "的的": "的",
    "是是": "是",
    "错务": "错误",
    "自已": "自己",
    "建义": "建议",
    "意建": "意见",
    "分折": "分析",
    "检査": "检查",
    "计蒜": "计算",
    "完毕毕": "完毕",
    "遵遁": "遵循",
    "帐户密玛": "账户密码",
    "大慨": "大概",
    "不知所错": "不知所措",
    "通迅": "通讯",
    "一但发生": "一旦发生",
    "决对不能": "绝对不能",
    "以至于于": "以至于",
    "用戸": "用户",
    "登陆系统": "登录系统",
    "登陆账号": "登录账号",
    "用户登陆": "用户登录",
    "登陆密码": "登录密码",
    "登陆页面": "登录页面",
    "登陆成功": "登录成功",
    "登陆失败": "登录失败",
    "登陆后": "登录后",
    "密玛": "密码",
    "帐昊": "账号",
    "数椐": "数据",
    "数剧库": "数据库",
    "数据厍": "数据库",
    "数据丢矢": "数据丢失",
    "软体件": "软件",
    "需球": "需求",
    "需耍": "需要",
    "功嫩": "功能",
    "功熊": "功能",
    "权艰": "权限",
    "权根": "权限",
    "验正码": "验证码",
    "验收标淮": "验收标准",
    "响映时间": "响应时间",
    "返馈": "反馈",
    "错别宇": "错别字",
    "文挡": "文档",
    "文档格试": "文档格式",
    "提文档交": "提交文档",
    "测拭": "测试",
    "输人框": "输入框",
    "输岀": "输出",
    "输人密码": "输入密码",
    "应孩": "应该",
    "己经": "已经",
    "己完成": "已完成",
    "在次提交": "再次提交",
    "在次确认": "再次确认",
    "在此基础之上上": "在此基础之上",
    "按装": "安装",
    "布署": "部署",
    "进行行测试": "进行测试",
    "进行进行": "进行",
    "系统系统": "系统",
    "可以可以": "可以",
    "以及以及": "以及",
    "必需遵守": "必须遵守",
    "必需完成": "必须完成",
    "截止目前": "截至目前",
    "再接再励": "再接再厉",
    "一如继往": "一如既往",
    "迫不急待": "迫不及待",
    "不言而谕": "不言而喻",
    "毋庸质疑": "毋庸置疑",
    "一愁莫展": "一筹莫展",
    "一目了然然": "一目了然",
    "相辅相承": "相辅相成",
    "不尽人意意": "不尽人意",
    "错综复朵": "错综复杂",
    "循序渐近": "循序渐进",
    "不可思意": "不可思议",
    "进一部完善": "进一步完善",
}
WORDS = re.compile("|".join(map(re.escape, sorted(SPELLING, key=len, reverse=True))))
ORDINAL = re.compile(
    r"(第[一二三四五六七八九十\d]+[条次笔件本])(?:申请|请求|提交|登记|预约)?(?:必须|应当|应)(成功|通过|允许|拒绝|失败)"
)
PERMISSION = re.compile(
    r"^(?:每名|所有)?(学生|教师|老师|管理员|用户|访客|游客|成员|申请人|普通用户)(可以|允许|可|不得|不能|不可|禁止|不允许)(.{2,35})$"
)
LIMIT = re.compile(
    r"^(.{1,26}?)(最多|至多|不得超过|不能超过|不超过|至少|不得少于|不少于|上限为|下限为)(.{0,8}?)(\d+(?:\.\d+)?|[零一二两三四五六七八九十]+)(分钟|小时|秒|天|次|份|本|件|条|个|人|张|页|字|MB|MiB|GB|%)(.{0,18})$"
)
DIGITS = dict(zip("零一二三四五六七八九两", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 2], strict=True))


def number(text):
    if text[0].isdigit():
        return float(text)
    if text in DIGITS:
        return DIGITS[text]
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", text):
        tens, units = text.split("十")
        return DIGITS.get(tens, 1) * 10 + DIGITS.get(units, 0)
    return None


def conflicts(segments):
    # ponytail: 比较同主语、动作和单位的显式约束，复杂条件与推理留给教师。
    actions = {}
    limits = {}
    accepted = {}
    for s in segments:
        for m in ORDINAL.finditer(s["text"]):
            actions.setdefault(m[1], {})[m[2] in ("拒绝", "失败")] = s
        for match in re.finditer(
            r"(预约|借阅|提交|上传)第([一二三四五六七八九十\d]{1,8})([本份件张条])([^，。；]{0,8}?)(?:时)?[，,]?(?:系统)?(?:应当|应该|必须|应)(?:允许|成功|通过)",
            s["text"],
        ):
            ordinal = number(match[2])
            key = (match[1], match[3], match[4])
            if ordinal is not None and (key not in accepted or ordinal > accepted[key][0]):
                accepted[key] = (ordinal, match[2], s)
        for sentence in re.split(r"[。！？；;\n]", s["text"]):
            if len(sentence) > 100:
                continue
            text = re.sub(r"^(?:(?:DR-)?R-\d+|[-*•]|\d+[.、])\s*", "", sentence.strip())
            text = re.sub(r"\s", "", text)
            if m := PERMISSION.fullmatch(text):
                actions.setdefault(m[1] + m[3], {})[m[2] not in ("允许", "可", "可以")] = s
            if m := LIMIT.fullmatch(text):
                subject, op, action, value, unit, suffix = m.groups()
                count = number(value)
                if count is None:
                    continue
                side = "min" if op in {"至少", "不得少于", "不少于", "下限为"} else "max"
                bounds = limits.setdefault((subject + action, unit, suffix), {"min": {}, "max": {}})
                bounds[side][count] = s
    for label, pair in actions.items():
        if len(pair) == 2:
            yield finding(
                "conflict",
                f"「{label}」的处理结果可能冲突",
                "原文同时出现肯定与否定要求。",
                "核对适用对象和前提是否相同，再统一两处要求。",
                list(pair.values()),
                "high",
            )
    for (subject, unit, suffix), bounds in limits.items():
        low, high = bounds["min"], bounds["max"]
        if low and high and max(low) > min(high):
            reason = "最低要求高于允许的上限。"
        elif len(low) > 1 or len(high) > 1:
            reason = "同一表述出现不同的数量限制。"
        else:
            result = accepted.get((subject[-2:], unit, suffix))
            if high and result and result[0] > min(high):
                yield finding(
                    "conflict",
                    f"第{result[1]}{unit}可能超过上限",
                    "数量上限与允许通过的序号不一致。",
                    "核对是否属于同一时段、同一对象，或存在已释放的名额。",
                    [high[min(high)], result[2]],
                    "high",
                )
            continue
        yield finding(
            "conflict",
            f"「{subject}」的数量限制待核对",
            reason,
            "核实两处是否适用同一条件，统一数值或注明例外。",
            [*low.values(), *high.values()],
            "high",
        )


def run_rules(segments, spec=None):
    segments = list(segments)
    issues = list(conflicts(segments))
    for item in issues:
        item["evidence"] = sorted(
            {s["index"]: s for s in item["evidence"]}.values(), key=lambda s: s["index"]
        )
    mistakes = {}
    for s in segments:
        text = re.sub("目的的|的的确确|是是非非|是否是|自已知|分折线", " ", s["text"])
        for word in dict.fromkeys(WORDS.findall(text)):
            mistakes.setdefault(word, []).append(s)
    for word, refs in mistakes.items():
        replacement = SPELLING[word]
        issues.append(
            finding(
                "typo",
                f"「{word}」是否应为「{replacement}」？",
                f"在 {len(refs)} 处原文片段中发现疑似误写或重复用字。",
                f"结合语境核对「{replacement}」的写法，引用及专有名称请保留原意。",
                refs,
            )
        )
    if spec:
        issues.extend(structure(segments, spec["sections"]))
    return issues
