"""Shared chart inputs and independent OOXML checks. Workbook parsing uses stdlib only."""
import io
import math
import re
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile


def series_data(bars):
    """Keep the precision of supplied strings through both chart and workbook writers."""
    if not isinstance(bars, dict) or bars.get("type", "column") not in ("column", "bar", "line"):
        raise ValueError("原生图类型须为 column、bar 或 line")
    levels, unit = bars.get("levels"), bars.get("unit")
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError("原生图单位缺失")
    if not isinstance(levels, list) or not levels or not all(isinstance(s, str) and s.strip() for s in levels):
        raise ValueError("原生图分组缺失")
    if len(set(levels)) != len(levels):
        raise ValueError("柱图分组重复")
    if "series" in bars:
        rows = bars["series"]
        if "values" in bars or not isinstance(rows, list) or not 2 <= len(rows) <= 4:
            raise ValueError("多系列须声明 2–4 组且不重复声明 values")
    else:
        rows = [dict(name=unit, values=bars.get("values"))]
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"].strip():
            raise ValueError("图表系列缺少名称")
        if any(name == row["name"] for name, _ in result):
            raise ValueError("图表系列名称重复")
        raw = row.get("values")
        if not isinstance(raw, list) or len(raw) != len(levels):
            raise ValueError("图形数据不完整或版面冲突")
        values = []
        for v in raw:
            token = str(v).strip().replace("−", "-")
            if type(v) not in (int, float, str) or not re.fullmatch(r"[+-]?(?:\d*\.?\d+|\d+\.)(?:[eE][+-]?\d+)?", token):
                raise ValueError("核对分组和有限数值")
            n = Decimal(token)
            if not math.isfinite(float(n)) or (n and not float(n)):
                raise ValueError("图表读数超出可表示范围")
            values.append(n)
        result.append((row["name"], values))
    return result


def workbook(chart, b):
    """Validate every referenced range, header, category and numeric worksheet cell."""
    xlsx = chart.part.chart_workbook.xlsx_part
    if xlsx is None:
        raise ValueError("图表缺少内嵌工作簿")
    end = len(b["levels"]) + 1
    def address(col):
        return "Sheet1!$" + col + "$2" + (":$" + col + "$" + str(end) if end > 2 else "")
    expected = {"A" + str(i): level for i, level in enumerate(b["levels"], 2)}
    ranges = []
    for col, (name, series) in zip("BCDE", series_data(b)):
        ranges.extend(["Sheet1!$" + col + "$1", address("A"), address(col)])
        expected[col + "1"] = name
        expected.update({col + str(i): n for i, n in enumerate(series, 2)})
    formulas = [(v.text or "").replace("'", "") for v in chart._element.xpath(".//c:f")]
    if end == 2:
        # python-pptx versions emit both $A$2 and the equivalent $A$2:$A$2.
        formulas = [re.sub(r"(\$[A-E]\$2):\1$", r"\1", f) for f in formulas]
    if formulas != ranges:
        raise ValueError("图表与内嵌工作簿引用不符")
    try:
        with ZipFile(io.BytesIO(xlsx.blob)) as z:
            tabs = ET.fromstring(z.read("xl/workbook.xml")).findall("./{*}sheets/{*}sheet")
            rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            if len(tabs) != 1 or tabs[0].get("name") != "Sheet1" or tabs[0].get("state", "visible") != "visible":
                raise ValueError("内嵌工作簿工作表与图表引用不符")
            link = tabs[0].get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            targets = [r.get("Target") for r in rels if r.get("Id") == link and
                       r.get("Type", "").endswith("/worksheet") and r.get("TargetMode") != "External"]
            if targets != ["worksheets/sheet1.xml"]:
                raise ValueError("内嵌工作簿工作表链接不符")
            sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            strings = (["".join(si.itertext()) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
                       if "xl/sharedStrings.xml" in z.namelist() else [])
            actual = {}
            for cell in sheet.iterfind(".//{*}c"):
                if cell.find("{*}f") is not None:
                    raise ValueError("生成的工作簿不应包含公式")
                ref, kind = cell.get("r"), cell.get("t", "n")
                raw = cell.findtext("{*}v")
                if raw is None and kind != "inlineStr":
                    continue
                if ref in actual:
                    raise ValueError("工作簿单元格重复")
                if kind == "s" and raw.isdigit():
                    actual[ref] = strings[int(raw)]
                elif kind == "inlineStr":
                    actual[ref] = "".join(cell.itertext())
                elif kind == "n":
                    actual[ref] = Decimal(raw)
                else:
                    raise ValueError("内嵌工作簿单元格类型异常")
    except (BadZipFile, KeyError, IndexError, ET.ParseError, InvalidOperation) as exc:
        raise ValueError("内嵌工作簿损坏") from exc
    if actual != expected:
        raise ValueError("内嵌工作簿与原始证据不一致")


def review_chart(chart, b):
    series = series_data(b)
    kind = b.get("type", "column")
    root = chart._element
    plot = "lineChart" if kind == "line" else "barChart"
    if (len(chart.plots) != 1 or not root.xpath(".//c:" + plot)
            or len(chart.series) != len(series)
            or root.xpath(".//c:grouping/@val") != ["standard" if kind == "line" else "clustered"]
            or (len(series) > 1 and not chart.has_legend)
            or (kind != "line" and root.xpath(".//c:barDir/@val") != ["bar" if kind == "bar" else "col"])):
        raise ValueError("图表类型或系列结构变化")
    if root.xpath(".//c:valAx/c:title//a:t/text()") != [b["unit"]]:
        raise ValueError("图表单位漂移")
    for idx, (obj, (name, values)) in enumerate(zip(chart.series, series)):
        node = obj._ser
        if (obj.name != name or node.xpath("./c:idx/@val") != [str(idx)]
                or node.xpath("./c:order/@val") != [str(idx)]):
            raise ValueError("图表系列或顺序漂移")
        for role, wanted in (("cat", b["levels"]), ("val", values)):
            path = "./c:" + role + "/*/*/"
            points = node.xpath(path + "c:pt")
            if (node.xpath(path + "c:ptCount/@val") != [str(len(wanted))]
                    or [point.get("idx") for point in points] != [str(i) for i in range(len(wanted))]):
                raise ValueError("图表分组或数据点顺序漂移")
            try:
                raw = [point.findtext("{*}v") for point in points]
                got = [Decimal(v) for v in raw] if role == "val" else raw
            except (InvalidOperation, TypeError) as exc:
                raise ValueError("图表数值无效") from exc
            if got != wanted:
                raise ValueError("图表数值、分组或单位漂移")
        if kind != "line" and node.xpath("./c:invertIfNegative/@val") != ["0"]:
            raise ValueError("负值反色开关不安全")
    if any(min(values) < 0 for _, values in series):
        if (root.xpath(".//c:catAx/c:crosses/@val | .//c:valAx/c:crosses/@val") != ["autoZero", "autoZero"]
                or root.xpath(".//c:crossesAt")):
            raise ValueError("负值图表须以 autoZero 交叉")
        if root.xpath(".//c:catAx/c:tickLblPos/@val") != ["low"]:
            raise ValueError("负值图表的分类标签必须置于低位")
    workbook(chart, b)
