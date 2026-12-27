"""Local evidence checks shared by the authoring CLI and the independent reviewer."""
import ast
import re
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext


# Longest units first. An ASCII boundary still allows "45 min后" in translated prose.
_NUMBER = r"[+−-]?(?:\d*\.\d+|\d+)(?:[eE][+−-]?\d+)?"
_UNIT = (r"个百分点|百分点|percentage\s+points?|percent|[％%‰]|folds?|倍|°[CF]|℃|℉|K|"
         r"[μµunm]?mol(?:/m(?:²|\^?2)(?:/s)?|/L)?|[μµunm]?M|"
         r"[μµunmk]?g(?:/[μµum]?L|/m(?:³|\^?3)|\s+m(?:⁻³|[-−]3)|/ha)?|t/ha|"
         r"[μµunm]?A(?:/cm(?:²|\^?2))?|C|[μµum]?L|m(?:³|\^?3)/s|m/s|[μµunmck]?m(?:[²³]|\^?[23])?|"
         r"ms|seconds?|secs?|s|minutes?|mins?|h(?:ours?)?|d(?:ays?)?|秒|分钟|小时|"
         r"m?V|m?W|m?J|eV|[khM]?Pa|[kMG]?Hz|rpm|ppm|ppb|SPAD|NTU|S/cm")
QUANTITY = re.compile(r"(?<![a-zA-Z0-9_.α-ωΑ-Ω])(?<![A-Za-zα-ωΑ-Ω][_\-−‐‑])(" + _NUMBER + r")(?:\s*(" + _UNIT +
                      r")(?![A-Za-z0-9]|/[A-Za-z]))?")
_UNIT_RE = re.compile(r"(?<![A-Za-z])(" + _UNIT + r")(?![A-Za-z0-9]|/[A-Za-z])")
_IDENTIFIER = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-zα-ωΑ-Ω]+[-_−‐‑]\d+[A-Za-z]*|[A-Za-zα-ωΑ-Ω]{1,8}\d{1,8}[A-Za-z]*)(?![A-Za-z0-9])")
_LABEL = re.compile(r"(?:\b(?:fig(?:ure)?|table|slide|group|panel|page|p|section|eq|appendix|ref|step)"
                    r"\.?\s*|[图表第页组]\s*)$", re.I)
_TIMING = re.compile(r"(?:\b(?:spend|allow|take|budget|allocate|pause|give|wait|speak for|use)"
                     r"(?:\s+(?:about|around|roughly|for|the|next|another|up to))?|"
                     r"讲解|用时|停留|停顿|预留|用|留出|介绍|讲述|讲|约用)\s*(?:约|~|≈)?\s*$", re.I)
PRIOR = re.compile(r"\b(?:baseline|previous (?:work|stud(?:y|ies)|research)|prior (?:work|stud(?:y|ies)|research)|"
                   r"earlier (?:work|stud(?:y|ies)|research)|et al\.)|已有方法|基线方法|前人(?:研究|工作)?|既有研究|先前研究", re.I)


def prior_only(excerpt):
    """An attribution must govern the claim. A parenthetical bibliography is insufficient."""
    if not PRIOR.search(excerpt):
        return False
    text = re.sub(r"[（(][^()（）]*(?:et al\.|(?:19|20)\d{2})[^()（）]*[）)]", " ", excerpt, flags=re.I)
    if re.search(r"\b(?:we|our|ours|this (?:work|study|paper|method)|here we|(?:new|proposed|current|present) "
                 r"(?:work|study|method|model|approach|system)|compared (?:to|with)|versus|vs\.?)\b|"
                 r"本文|本研究|本工作|我们|本方法|新方法|所提|提出的|相比|对比|相较|本次|本文实测", text, re.I):
        return False
    text = re.sub(r"^\s*(?:fig(?:ure)?\.?|table|图|表)\s*[A-Z]?\d+[a-z]?\s*[:：.]?\s*", "", text, flags=re.I)
    return bool(re.match(r"(?:(?:according to|as (?:reported|shown) by|in)\s+)?(?:the |an? )?"
                         r"(?:(?:[A-Za-z'-]+\s+){1,3}et al\.|(?:previous|prior|earlier) "
                         r"(?:work|research|stud(?:y|ies))|(?:据|根据)?(?:前人|已有方法|先前研究|既有研究|基线方法))",
                         text.strip(), re.I))


def credit_text(credit):
    if not credit:
        return ""
    names = credit if isinstance(credit, list) else [credit]
    if not all(isinstance(name, str) and name.strip() for name in names):
        raise ValueError("credit 需为作者或作者列表")
    return ", ".join(name.strip() for name in names)


def _attribution(row, quote):
    if row["role"] == "result" and prior_only(quote):
        raise ValueError("基线不得归入本文实测")
    if row["role"] == "prior":
        credit = row.get("credit")
        def tokens(value):
            return " ".join(re.findall(r"[a-z0-9]+|[\u3400-\u9fff]", value.casefold()))
        source = " " + tokens(quote) + " "
        if not credit_text(credit) or any(not tokens(name) or " " + tokens(name) + " " not in source
                                          for name in (credit if isinstance(credit, list) else [credit])):
            raise ValueError("基线需在引文中指明归属")


def _unit(value):
    value = re.sub(r"\s+", " ", value.strip().replace("µ", "μ").replace("²", "2").replace("³", "3").replace("^", ""))
    value = re.sub(r"g m[⁻−-]3", "g/m3", value)
    value = re.sub(r"^u(?=g|m|L|M|A)", "μ", value)
    return {"℃": "°C", "℉": "°F", "％": "%", "percent": "%", "percentage points": "百分点", "percentage point": "百分点",
            "个百分点": "百分点", "倍": "fold", "folds": "fold", "秒": "s", "秒钟": "s", "sec": "s", "secs": "s",
            "second": "s", "seconds": "s", "分钟": "min", "minute": "min", "minutes": "min", "mins": "min",
            "hour": "h", "hours": "h", "小时": "h", "days": "d", "day": "d", "1": ""}.get(value, value)


def _decimal(value):
    text = str(value).strip().replace("−", "-")
    if not re.fullmatch(_NUMBER, text) or len(text) > 80:
        raise ValueError("需使用有限数值")
    try:
        number = Decimal(text)
    except DecimalException as exc:
        raise ValueError("需使用有限数值") from exc
    if not number.is_finite() or abs(number.adjusted()) > 500:
        raise ValueError("需使用有限数值")
    return number


@dataclass(frozen=True)
class Reading:
    value: Decimal
    unit: str
    start: int
    end: int
    raw: str


def _scan(text, speech=False):
    """Skip metadata even when it appears next to a possible unit, e.g. Panel 1 A."""
    for match in QUANTITY.finditer(text):
        raw, unit = match[1], _unit(match[2] or "")
        before, after = text[:match.start()], text[match.end():]
        if not unit and _LABEL.search(before):
            continue
        if unit in ("A", "C", "K", "L", "V", "W", "J", "M") and re.search(
                r"(?:\b(?:fig(?:ure)?|table|slide|group|panel|section|page)\.?|图|表|第)\s*$", before, re.I):
            continue
        if (not unit or (unit == "A" and re.match(r"\s+[a-z]", after))) and (re.fullmatch(r"(?:19|20)\d{2}", raw)
                         or re.match(r"(?:st|nd|rd|th)\b|\s*(?:groups?\b|组|页|个组)", after, re.I)):
            continue
        if speech and unit == "s" and _TIMING.search(before):
            continue
        yield Reading(_decimal(raw), unit, match.start(), match.end(), raw)


def measurements(text):
    """Use the same metadata exemptions when selecting facts for an automatic draft."""
    return [text[q.start:q.end] for q in _scan(text) if q.unit]


def _observed(text):
    """Recover shared trailing units in enumerations such as 'East -3 and West 7 ppb'."""
    readings = list(_scan(text))
    for i in range(len(readings) - 2, -1, -1):
        a, b = readings[i:i+2]
        gap = text[a.end:b.start]
        if not a.unit and b.unit and len(gap) < 65 and not re.search(r"[。；;!?]|\.\s", gap) and re.search(
                r"\b(?:and|or|vs|versus|to)\b|[,，、和与及至~–—]", gap, re.I):
            readings[i] = Reading(a.value, b.unit, a.start, a.end, a.raw)
    return readings


def _matches(readings, number, unit):
    return any(q.value == number and (not unit or q.unit == unit) for q in readings)


def _origin(spec, excerpt, pages, citation_match, leaf):
    if not isinstance(spec, dict):
        return excerpt, leaf
    page = spec.get("leaf", leaf)
    quote = spec.get("quote", excerpt if page == leaf else None)
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError("跨页推导必须提供连续引文")
    if pages is not None:
        match = citation_match or (lambda clip, body: clip in body)
        if type(page) is not int or not 1 <= page <= len(pages) or not match(quote, pages[page-1]):
            raise ValueError("推导操作数的物理页或引文不符")
    elif page != leaf or quote not in excerpt:
        raise ValueError("无法核实跨页操作数")
    return quote, page


def _calculate(item, excerpt, pages=None, citation_match=None, leaf=1):
    if not isinstance(item, dict):
        raise ValueError("推导公式需为对象")
    readings, rule = item.get("readings"), item.get("rule")
    if (not isinstance(readings, dict) or not 1 <= len(readings) <= 12
            or not isinstance(rule, str) or not 1 <= len(rule) <= 140):
        raise ValueError("推导需少量具名原始读数")
    operands, values, aggregations = {}, {}, set()
    for name, raw in readings.items():
        if not isinstance(name, str) or not name.isidentifier():
            raise ValueError("推导读数名称无效")
        spec = raw if isinstance(raw, dict) else {"value": raw}
        value = _decimal(spec.get("value"))
        quote, page = _origin(raw, excerpt, pages, citation_match, leaf)
        units = {q.unit for q in _observed(quote) if q.value == value}
        if len(name) > 1 and _label_pattern(name).search(quote):
            observed = _observed(quote)
            named = _bindings(quote, observed).get(name.casefold(), set())
            if len(named) == 1 and value not in named:
                raise ValueError("推导操作数分组与原文不符 " + name)
        declared = spec.get("unit")
        if declared is not None:
            if not isinstance(declared, str):
                raise ValueError("推导操作数单位格式不符")
            units &= {_unit(declared)}
        if len(units) != 1:
            raise ValueError("推导操作数缺少明确数值或单位引文依据 " + name)
        unit = units.pop()
        aggregation = spec.get("aggregation")
        if aggregation is not None:
            if aggregation not in ("single", "mean"):
                raise ValueError("操作数 aggregation 仅允许 single 或 mean")
            aggregations.add(aggregation)
        values[name] = (value, unit, False)
        operands[name] = dict(value=str(spec["value"]), unit=unit, leaf=page, quote=quote, aggregation=aggregation)
    if len(aggregations) > 1:
        raise ValueError("禁止混算单样本与均值")
    try:
        root = ast.parse(rule.strip(), mode="eval")
    except (SyntaxError, ValueError) as exc:
        raise ValueError("推导公式语法错误") from exc
    seen = set()

    def evaluate(node):
        if isinstance(node, ast.Name) and node.id in values:
            seen.add(node.id)
            return values[node.id]
        if isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value in (1, 100):
            return Decimal(str(node.value)), "", False
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            a, unit, ratio = evaluate(node.operand)
            return (-a if isinstance(node.op, ast.USub) else a), unit, ratio
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if node.func.id == "abs" and len(node.args) == 1:
                a, unit, ratio = evaluate(node.args[0])
                return abs(a), unit, ratio
            if node.func.id == "round" and len(node.args) == 2:
                arg = node.args[1]
                sign = -1 if isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.USub) else 1
                places = arg.operand if sign < 0 else arg
                if isinstance(places, ast.Constant) and type(places.value) is int and 0 <= places.value <= 30:
                    a, unit, ratio = evaluate(node.args[0])
                    return a.quantize(Decimal(1).scaleb(-sign * places.value)), unit, ratio
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, ua, ra = evaluate(node.left)
            b, ub, rb = evaluate(node.right)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                if ua != ub:
                    raise ValueError("推导操作数单位不一致")
                return (a+b if isinstance(node.op, ast.Add) else a-b), ua, ra or rb
            if isinstance(node.op, ast.Mult):
                if ua and ub:
                    raise ValueError("推导乘积需明确复合单位")
                return a*b, ua or ub, ra or rb
            if not b:
                raise ValueError("推导分母为零")
            if ub and ua != ub:
                raise ValueError("比率须以同量纲读数相除")
            return a/b, (ua if not ub else ""), ra or rb or ua == ub
        raise ValueError("推导仅接受具名操作数、常量 1/100、四则运算、正负号、abs 和 round")

    try:
        with localcontext() as ctx:
            ctx.prec = 60
            outcome, dimension, ratio = evaluate(root.body)
            answer = _decimal(item.get("answer"))
            digits = item.get("decimals", item.get("precision", max(0, -answer.as_tuple().exponent)))
            if type(digits) is not int or not 0 <= digits <= 60:
                raise ValueError("声明小数位数无效")
            tolerance = Decimal("0.5").scaleb(-digits)
            if seen != set(values) or not outcome.is_finite() or abs(outcome - answer) > tolerance:
                raise ValueError("推导公式与声明结果不符")
    except DecimalException as exc:
        raise ValueError("推导计算超出有效范围") from exc
    target = item.get("unit", "")
    if not isinstance(target, str):
        raise ValueError("推导单位无效")
    out = _unit(target)
    if out != dimension and not ((ratio and not dimension and out in ("%", "fold", "百分点"))
                                 or (dimension == "%" and out in ("百分点", "fold"))):
        raise ValueError("推导单位未溯源或与计算量纲不符")
    return dict(rule=rule, operands=operands, answer=str(item["answer"]), unit=target,
                recomputed=str(outcome), tolerance=str(tolerance))


def formula(item, excerpt, quantities=None, pages=None, citation_match=None):
    """Keep the original three-argument API. Always re-read the actual quote."""
    result = _calculate(item, excerpt, pages, citation_match)
    return result["answer"], result["unit"]

# Use words local to a clause, never an assumed list of scientific topics.
_STOP = set("""a an the in of for with as to from per at by under during on within when after before into
if or and is are was were be been being were have has had do did does not no yet still remains remain
only also here this that these those all its there it their our we they than then while whereas but
show shows shown showed reported reports found observed reached achieves achieved records measured
recorded values value increased increase increases improved improves improvement improve higher lower
decreased compared versus vs about above below beyond more less than up significant significantly
difference differences effect effects validated validation verified verification confirmed confirm
tested testing untested unverified evaluated evaluation demonstrated established
single mean average averaged result results data study studies group groups condition conditions
theirs both two respectively method methods for so far at et al fig table figure overall
were point points percentage between respectively provided gave produced
indicates indicate each reached measured obtained over""".split())
_CH_STOP = re.compile(r"尚未|仍未|未经|没有|不存在|未能|未见|无法|不可|尚无|不|无|未|"
                      r"已完成|已经|仍然|尚需|需要|显著性?|差异|测试|验证|证实|确认|检验|评估|"
                      r"平均值?|均值|单个|单一|提高|增加|下降|降低|提升|改善|超过|低于|高于|结果|"
                      r"分别|达到|测得|报告|观察到|显示|产生|相比|相较|本研究|研究|在|的|和|与|及|"
                      r"为|是|已|仅|从|至|但|而|对比|达到|表示|得到|条件下|这一|该|了|更")
_ALIASES = {"对照": "control", "处理组": "treatment", "实验组": "experimental", "试验组": "experimental",
            "基线": "baseline", "新方法": "new", "传统": "conventional", "放大": "scaleup",
            "器件": "device", "样本": "sample", "站点": "station", "小区": "plot"}


def _terms(text):
    # Preserve one-letter group identifiers (Station A, Group C). Strip units
    # attached to measurements before deciding whether two claims share a noun.
    text = _UNIT_RE.sub(lambda m: m[0] if len(m[0]) == 1 and m[0].isupper()
                        and not re.search(r"\d\s*$", m.string[:m.start()]) else " ", text)
    words = set()
    text = re.sub(r"^\s*A\s+(?=(?:single|mean|new|successful|significant)\b)", "", text)
    for match in re.finditer(r"[A-Za-zα-ωΑ-Ω]+(?:[-_−‐‑][A-Za-z0-9]+)*\d*|[\u3400-\u9fff]+", text):
        word = match[0]
        if word[0].isascii() or re.match(r"[α-ωΑ-Ω]", word):
            key = re.sub(r"[−‐‑]", "-", word.lower())
            if len(word) == 1:
                if word.isupper() or not word.isascii():
                    words.add("id:" + word)
                continue
            if key not in _STOP:
                key = re.sub(r"^scal(?:e[-_]?up|ing)$", "scaleup", key)
                words.add(key[:-1] if len(key) > 4 and key.endswith("s") and not key.endswith(("ss", "is", "us")) else key)
                # Token overlap survives ordinary plot-to-caption hyphenation.
                if "-" in word and not re.search(r"\d", word):
                    words.update(token for token in word.lower().split("-") if len(token) > 2 and token not in _STOP)
            continue
        for token in _CH_STOP.split(word):
            words.update(token[j:j+2] for j in range(len(token)-1))
            words.update(meaning for phrase, meaning in _ALIASES.items() if phrase in token)
    return words


_SPLIT = re.compile(r"[\n。！？,，;；!?]|\.(?!\d)|\b(?:but|whereas|while|however|although|yet)\b|但是|但|然而|而且|而(?=[\u3400-\u9fff])", re.I)
_LIMITS = (
    (re.compile(r"\b(?:not (?:yet )?(?:tested|evaluated|validated|verified|confirmed|assessed|established|investigated|examined|demonstrated)|"
                r"untested|unverified|unvalidated|unevaluated|remains? to be (?:tested|evaluated|verified|validated)|"
                r"no evidence)\b|(?:尚未|未经|未|尚无|没有|有待|仍需)(?:完成)?(?:测试|评估|验证|证实|确认|检验|考察|研究)", re.I),
     re.compile(r"\b(?:validated|verified|confirmed|demonstrated|established|tested|evaluated)\b|(?:已|完成|得到|获得|通过|经)(?:完成|了)?(?:验证|测试|评估|证实|确认|检验)|验证通过", re.I)),
    (re.compile(r"\b(?:no (?:statistically )?significant (?:difference|effect|change|increase|improvement)s?|"
                r"not (?:statistically )?significant(?:ly)?|non[- ]?significant|insignificant)\b|"
                r"不显著|无(?:统计学)?显著(?:性)?(?:差异|变化|提升|影响)|未达显著|没有显著|差异无统计学意义", re.I),
     re.compile(r"\bsignificant(?:ly)?\b|显著|有统计学意义", re.I)),
    (re.compile(r"\bsingle[- ]+[a-z]+|单(?:个|一|台|个体|次)?(?:器件|设备|样本|站点|小区|台站|站|样品|个体|试样)|单(?:个|一|台)[\u3400-\u9fff]{1,8}", re.I),
     re.compile(r"\b(?:means?|averages?|averaged)\b|平均|均值", re.I)),
)
_NEGATION = re.compile(r"\b(?:not|never|no|without|cannot|neither|unconfirmed|unverified)\b|"
                       r"不(?:能|可|显著|是|代表|足)|未|并非|无显著|没有|尚待|有待|无法|不可|尚需", re.I)


def _polarity(quote, texts):
    limits = []
    for fragment in _SPLIT.split(quote):
        for guard, positive in _LIMITS:
            if guard.search(fragment):
                keys = _terms(fragment) - {"id:A"}
                if keys:
                    limits.append((keys, guard, positive))
    for text in texts:
        for claim in _SPLIT.split(text):
            for subjects, guard, positive in limits:
                if (positive.search(claim) and not guard.search(claim) and not _NEGATION.search(claim)
                        and subjects.intersection(_terms(claim))):
                    raise ValueError("限定条件、显著性或单样本与均值不符 " + claim.strip()[:75])


def _contexts(text, readings):
    """Bind each number to the local noun phrase, including postposed and paired labels."""
    contexts, shared = [], ""
    for i, q in enumerate(readings):
        start = readings[i-1].end if i else 0
        end = readings[i+1].start if i+1 < len(readings) else len(text)
        left, right = text[start:q.start], text[q.end:end]
        context = re.split(r"[,，;；。!?]|\.\s+|\b(?:versus|vs|while|whereas|and|but|than)\b|而|对比|相比|相较", left, flags=re.I)[-1]
        # A comparison or a "from ... to ..." construction need not assign the
        # reference value to the subject of the sentence.
        context = re.split(r"\b(?:exceeds?|exceeded|surpassed|outperformed|compared (?:with|to)|relative to|from)\b|"
                           r"高于|低于|超过|优于|相比|从|由", context, flags=re.I)[-1]
        reverse = re.match(r"\s*(?:(?:for|at|in|from)\s+|[（(]|来自|对应)([^;,，；。()（）]+)", right, re.I)
        if reverse:
            # In "Rainfall was 21 mm at A and 15 mm at B", rainfall names
            # the metric shared by both observations. A and B name the groups.
            suffix = re.split(r"\b(?:and|while|vs|versus|but)\b|[和而与]|\.\s", reverse[1], flags=re.I)[0]
            if _terms(context):
                shared = context
            elif re.search(r"[。;；]|\.\s", left):
                shared = ""
            context = shared + " " + suffix
        else:
            shared = ""
        contexts.append(context[-100:])
        if i and (re.search(r"\brespectively\b", right[:32], re.I) or "分别" in contexts[i-1]):
            head = text[readings[i-2].end if i > 1 else 0:readings[i-1].start]
            pair = re.split(r"\b(?:and|versus|vs)\b|和|与|、|及", head, flags=re.I)
            if len(pair) >= 2:
                contexts[-2:] = pair[-2:]
    return contexts


def _bindings(text, readings):
    result = {}
    for context, q in zip(_contexts(text, readings), readings):
        for token in _terms(context):
            result.setdefault(token, set()).add(q.value)
    return result


def _check_bound(text, readings, source, bindings):
    unique = {name: next(iter(values)) for name, values in bindings.items() if len(values) == 1}
    if len(set(unique.values())) < 2:
        return
    for context, q in zip(_contexts(text, readings), readings):
        expected = {unique[word] for word in _terms(context) if word in unique}
        if len(expected) == 1 and q.value not in expected and _matches(source, q.value, q.unit):
            raise ValueError("引文与页面的主体分组数值互换 " + context.strip()[-40:] + " " + q.raw)


def _label_pattern(label):
    words = r"\s+".join(re.escape(part) for part in label.strip().split())
    words = re.sub(r"(?:\\-|[−‐‑])(?=\d)", "[-−‐‑]", words)
    start = r"(?<![A-Za-z0-9_-])" if re.match(r"[A-Za-z0-9]", label) else ""
    end = r"(?![A-Za-z0-9_-])" if re.search(r"[A-Za-z0-9]$", label) else ""
    return re.compile(start + words + end, 0 if len(label) == 1 else re.I)


def _axis(quote, source, labels):
    """Carry row/column headings across values until the next explicit heading."""
    hits = sorted((m.start(), m.end(), label) for label in labels for m in _label_pattern(label).finditer(quote))
    groups, last = {}, None
    j = 0
    for q, context in zip(source, _contexts(quote, source)):
        while j < len(hits) and hits[j][1] <= q.start:
            last = hits[j][2]
            j += 1
        direct = [label for label in labels if _label_pattern(label).search(context)]
        name = direct[0] if len(direct) == 1 else last
        if j < len(hits) and re.fullmatch(r"\s*(?:(?:for|at|in)\s+|[（(])", quote[q.end:hits[j][0]], re.I):
            name = hits[j][2]
        if name:
            groups.setdefault(name, []).append(q)
    return groups


def _check_bars(bars, quote, source, derived):
    labels = bars["levels"]
    series = bars.get("series") or [dict(name="", values=bars["values"])]
    unit = _unit(bars["unit"])
    if len(set(labels)) != len(labels):
        raise ValueError("柱图分组重复")
    if not unit or not all(isinstance(label, str) and label.strip() and _label_pattern(label).search(quote) for label in labels):
        raise ValueError("核对分组和有限数值")
    groups = _axis(quote, source, labels)
    bound = _bindings(quote, source)
    names = [s["name"] for s in series]
    by_series = _axis(quote, source, names) if len(names) > 1 else {}
    for s in series:
        if len(s["values"]) != len(labels):
            raise ValueError("图形数据不完整或版面冲突")
        for label, val in zip(labels, s["values"]):
            number = _decimal(val)
            observed = groups.get(label, [])
            # A complete grid of explicit label pairs binds the two axes simultaneously.
            if by_series and all(set(observed).intersection(by_series.get(name, [])) for name in names):
                observed = [q for q in observed if q in by_series[s["name"]]]
            if not _matches(observed or source, number, unit) and not _matches(derived, number, unit):
                raise ValueError("引文中的分组与柱值不符或单位无出处 " + label)
            # A one-category excerpt can still mention other groups that are not plotted.
            # Do not carry the selected label forward over a different named subject.
            if len(labels)==1 or len(observed)>len(series):
                token = f"{label} {val} {bars['unit']}"
                try:
                    _check_bound(token, list(_scan(token)), source, bound)
                except ValueError as exc:
                    raise ValueError("引文中的分组与柱值不符 " + label) from exc


def _ids(text, quote):
    stripped = _UNIT_RE.sub(" ", text)
    for match in _IDENTIFIER.finditer(stripped):
        if not _label_pattern(match[0]).search(quote):
            raise ValueError("表格编号无引文依据 " + match[0])


def _check_grid(grid, quote, source, derived, warnings, page):
    header = grid[0]
    units = []
    for heading in header:
        _ids(heading, quote)
        matches = [_unit(m[1]) for m in _UNIT_RE.finditer(heading)
                   if not (len(m[1]) == 1 and m[1].isupper() and re.search(
                       r"(?:station|site|group|panel|sample|trial|cohort)\s+$", heading[:m.start()], re.I))]
        units.append(matches[0] if len(matches) == 1 else "")
    labels = [line[0].strip() for line in grid[1:]]
    groups = _axis(quote, source, labels)
    # Some papers put the treatments across columns instead of down the rows.
    columns = [re.sub(r"\s*[（(][^()（）]+[）)]\s*$", "", cell).strip() for cell in header]
    headings = [cell for cell in columns[1:] if cell and _label_pattern(cell).search(quote)]
    by_column = _axis(quote, source, headings) if len(set(headings)) >= 2 else {}
    chinese = bool(re.search(r"[\u3400-\u9fff]", "".join(cell for row in grid for cell in row)))
    translated = chinese and not re.search(r"[\u3400-\u9fff]", quote)
    if translated and warnings is not None:
        warnings.append(f"第{page}页跨语言表格已核对读数与单位，请复核译名及行列归属")
    bound = _bindings(quote, source)
    # If every row name was translated and no identifiers remain, an unambiguous
    # one-reading-per-row column must keep the quoted order. Never infer columns
    # from a mixed-unit or otherwise incomplete list.
    ordered = {}
    if translated and len(labels) > 1 and not groups and not any(_terms(v).intersection(bound) for v in labels):
        for col in range(1, len(header)):
            by_row = [list(_scan(line[col])) for line in grid[1:]]
            if not all(len(row) == 1 for row in by_row):
                continue
            kinds = {row[0].unit or units[col] for row in by_row}
            if len(kinds) == 1:
                kind = kinds.pop()
                same = [q.value for q in source if not kind or q.unit == kind]
                if len(same) == len(labels) and len(set(same)) == len(same):
                    ordered[col] = same
    for row_index, line in enumerate(grid[1:]):
        label = labels[row_index]
        for cell in line:
            _ids(cell, quote)
            # A year or group code still needs provenance when it is itself a cell.
            if not list(_scan(cell)):
                for number in QUANTITY.finditer(cell):
                    if not _label_pattern(number[1]).search(quote):
                        raise ValueError("表格数字或编号无引文依据 " + cell)
        if re.fullmatch(r"[A-Za-z-]+\s+[A-Z]", label) and not _label_pattern(label).search(quote):
            raise ValueError("表格编号无引文依据 " + label)
        row_source = groups.get(label, [])
        if not row_source and not by_column and not translated and not _label_pattern(label).search(quote) and not _terms(label).intersection(_terms(quote)):
            if not list(_scan(label)):
                raise ValueError("表格行缺少引文依据 " + label)
        for col, cell in enumerate(line):
            for q in _scan(cell):
                if q.unit and units[col] and q.unit != units[col]:
                    raise ValueError("表格读数与列标题单位不符")
                unit = q.unit or units[col]
                available = row_source or source
                if col and columns[col] in by_column:
                    available = [v for v in available if v in by_column[columns[col]]]
                if not _matches(available, q.value, unit) and not _matches(derived, q.value, unit):
                    raise ValueError("表格行与引文数值或单位不符 " + label + " " + cell)
                if col in ordered and q.value != ordered[col][row_index]:
                    raise ValueError("跨语言表格行与引文数值顺序不符，请保留原文顺序或标注原始组名")
                if col and (not row_source or len(row_source)>1):
                    text = label + " " + cell
                    _check_bound(text, list(_scan(text)), source, bound)


def check_science(row, pages, citation_match, metrics, warnings=None, page=1):
    """Check only assertions, excluding prose metadata. Return a serializable calculation trail."""
    quote = row["quote"]
    _attribution(row, quote)
    main = [row["point"], *row.get("facts", []), *metrics]
    if row.get("air_limit"):
        main.append(row["air_limit"])
    speech = row["speech"]
    spoken = [speech] if isinstance(speech, str) else [speech[k] for k in ("launch", "signal", "horizon", "questions") if k in speech]
    texts = main + spoken
    source = _observed(quote)
    bindings = _bindings(quote, source)
    calculated = [_calculate(item, quote, pages, citation_match, row["leaf"]) for item in row.get("drift_math", [])]
    derived = [Reading(_decimal(rec["answer"]), _unit(rec["unit"]), -1, -1, rec["answer"]) for rec in calculated]
    if any(re.search(r"\b(?:doubled?|twice)\b|翻倍|两倍", t, re.I) and not _NEGATION.search(t) for t in texts):
        comparisons = [[_decimal(op["value"]) for op in record["operands"].values()] for record in calculated]
        if not comparisons and len(source) == 2 and source[0].unit == source[1].unit:
            comparisons.append([q.value for q in source])
        for pair in comparisons:
            if len(pair) == 2 and min(pair) > 0 and max(pair)/min(pair) < Decimal("1.95"):
                raise ValueError("双正操作数比值不足 1.95，不可宣称翻倍")
    if row.get("bars"):
        _check_bars(row["bars"], quote, source, derived)
    if row.get("grid"):
        _check_grid(row["grid"], quote, source, derived, warnings, page)
    _polarity(quote, texts)
    for i, text in enumerate(texts):
        values = list(_scan(text, speech=i >= len(main)))
        for q in values:
            quantitative = (q.unit or q.raw.startswith(("+", "-", "−")) or text in metrics or
                            (derived and re.search(r"\b(?:ratio|difference|delta|fold)\b|比值|差值|增幅|相差|倍率", text, re.I)))
            if quantitative and not _matches(source + derived, q.value, q.unit):
                raise ValueError(f"第{page}页数值或单位无依据 {q.raw} {q.unit}")
        _check_bound(text, values, source, bindings)
    return calculated

