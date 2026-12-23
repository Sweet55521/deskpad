import sys; sys.dont_write_bytecode = True
import csv, io, re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻","0123456789+-")
POLICY = ("same_air","full_sounding","station_rank","hold_front")
DRAFT_KEYS = ("frost_codes","zero_frost_logged","synoptic_dates","air_merge","observer_column",
              "observer_order","weather_bounds","missing_codes")


def notation(s, unit):
    s = re.sub(r"\s*[×·xX]\s*10(?:\^([+−-]?\d+)|([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))",
               lambda m:"e"+(m[1] or m[2]).translate(SUPERSCRIPT).replace("−","-"),s)
    # Only strip an explicitly matching suffix. Never guess a missing unit from a number.
    if unit and s.endswith(unit) and s[:-len(unit)].rstrip()[-1:].isdigit():
        s = s[:-len(unit)].strip()
    return s


def coded(s,cfg):
    def token(value):
        try:
            num = Decimal(str(value).replace("−","-"))
            return num if num.is_finite() else str(value)
        except InvalidOperation:
            return str(value).strip().upper()
    codes = {token(k) for k in cfg.get("frost_codes",cfg.get("missing_codes",[]))}
    value = token(s)
    if value==0 and cfg.get("zero_frost_logged") is not True:
        return False
    return bool(s and value in codes and s.upper() not in {"ND","<LOD","<LOQ",">ULOQ",">ULOD"})


def state(kind):
    if kind in ("number","interval"):
        return "有效观测"
    if kind=="empty":
        return "空白缺失"
    if kind=="ND":
        return "未检出"
    if kind in ("<LOD","<LOQ",">ULOQ",">ULOD","limit"):
        return "截尾限值"
    return "无效哨兵" if kind in ("NA","-999","frost") else "异常待查"


def calendar(row,cfg,n):
    flags = []
    for col in cfg.get("synoptic_dates",[k for k in row if k.casefold() in ("date","obs_date","日期","观测日期")]):
        raw = row[col]
        if not raw:
            continue
        hit = re.fullmatch(r"(\d{1,4})[/.\-年](\d{1,2})[/.\-月](\d{1,4})日?",raw)
        try:
            if re.fullmatch(r"\d{8}",raw):
                parts = int(raw[:4]),int(raw[4:6]),int(raw[6:])
            elif hit:
                a,b,c = map(int,hit.groups())
                if len(hit[1])==4:
                    parts = a,b,c
                elif len(hit[3])==4 and (max(a,b)>12 or a==b):
                    parts = c,min(a,b),max(a,b)
                else:
                    raise ValueError
            else:
                raise ValueError
            row[col] = date(*parts).isoformat()
        except ValueError:
            flags.append(f"第 {n} 行 {col} 日期歧义或无效，保留 {raw}")
    return flags


def choose(items,cfg,disputed):
    mode = cfg.get("air_merge","same_air")
    if mode not in POLICY:
        raise ValueError("air_merge 可选 "+", ".join(POLICY))
    # Manual review also keeps source differences hidden by unit or date normalization.
    if mode=="hold_front" and len({tuple(x["raw"]) for x in items})>1:
        return None
    if not disputed:
        return min(items,key=lambda x:x["raw"])
    if mode in ("same_air","hold_front"):
        return None
    valid = [x for x in items if x["kind"] in ("number","interval")]
    if not valid:
        return None
    if mode=="full_sounding":
        return min(valid,key=lambda x:(-sum(bool(v[3]) for v in x["cells"]),x["raw"]))
    rank = cfg.get("observer_order",[])
    field = cfg.get("observer_column")
    if not field or not rank or len(set(rank))!=len(rank):
        raise ValueError("station_rank 需要 observer_column 和无重复的 observer_order")
    known = [x for x in valid if x["normalized"][field] in rank]
    if not known:
        return None
    best = min(rank.index(x["normalized"][field]) for x in known)
    top = [x for x in known if x["normalized"][field]==rank[best]]
    return min(top,key=lambda x:x["raw"]) if len({tuple(x["raw"]) for x in top})==1 else None


def alerts(journal,cfg):
    notes = []
    if cfg.get("zero_frost_logged") is not True and coded("0",dict(cfg,zero_frost_logged=True)):
        notes.append("缺失码含零，未声明零作哨兵，已保护实测真零")
    for e in journal["ledger"]:
        n = e["index"]
        notes.extend(e["calendar_flags"])
        if e["route"]=="conflict":
            notes.append(f"第 {n} 行同键冲突，整组待核")
        if e["kind"]=="unit" or e.get("boundary_unit_conflict"):
            notes.append(f"第 {n} 行单位冲突，保留原始单位与原串")
        limits = cfg.get("weather_bounds")
        if isinstance(limits,dict):
            limits = limits.get((e["normalized"] or {}).get(cfg.get("analyte")))
        if limits and e["kind"] in ("number","interval"):
            low,high = map(lambda v:Decimal(str(v)),limits)
            if low>high:
                raise ValueError("物理范围下界超过上界")
            val = e["normalized"][cfg["value"]]
            values = val[1:-1].split(", ") if e["kind"]=="interval" else [val]
            if any(not low<=Decimal(t)<=high for t in values):
                notes.append(f"第 {n} 行观测越界，保留测值并标记复查")
    return notes


def audit_tables(journal):
    rows = [["观测行","状态","去向","代表行","限值符号","换算限值","限值单位","裁决"]]
    cells = [["观测行","列序","列名","原串","规范值","输出字段"]]
    for row in journal["ledger"]:
        rows.append([row["index"],state(row["kind"]),row["route"],row.get("canonical_row",""),
                     *row.get("threshold",["","",""]),row["ruling"]])
        for j,k,old,new,cols in row["cells"]:
            cells.append([row["index"],j,k,old,new," / ".join(cols)])
    def encode(lines):
        buf = io.StringIO(newline="")
        csv.writer(buf,lineterminator="\n",quoting=csv.QUOTE_ALL).writerows(lines)
        return buf.getvalue().encode("utf-8")
    return {"air_parcels.csv":encode(rows),"sensor_marks.csv":encode(cells)}
