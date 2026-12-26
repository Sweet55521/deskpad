import sys; sys.dont_write_bytecode = True
import csv, re
from collections import Counter, defaultdict
from fractions import Fraction
if __package__:
    from . import surface_watch as qc
    from .decimal_sieve import delivery, fingerprints, input_matrix, output_names, paths, unpack, quality_report
    from .flight_io import scientific_record, review_root, run_cli, verify_delivery, verify_status, workdir
else:
    import surface_watch as qc
    from decimal_sieve import delivery, fingerprints, input_matrix, output_names, paths, unpack, quality_report
    from flight_io import scientific_record, review_root, run_cli, verify_delivery, verify_status, workdir


def insist(ok, detail):
    if not ok:
        raise ValueError(f"磁盘复核失败，{detail}")


def normal(text, n, column, log):
    for reason, new in (
            ("BOM", lambda s: s.replace("\ufeff", "")),
            ("zero-width", lambda s: re.sub("[\u200b-\u200d\u2060]", "", s)),
            ("full-width", lambda s: "".join(chr(ord(c)-0xfee0) if "！" <= c <= "～" else c
                                              for c in s.replace("　", " "))),
            ("trim", str.strip)):
        updated = new(text)
        if updated != text:
            log.append([n, column, reason, text, updated])
            text = updated
    return text


def independently(raw, source, goal):
    s = qc.notation(raw,source).replace("−", "-")
    if s.upper() in ("ND", "<LOD", "<LOQ", ">ULOQ", ">ULOD", "NA", ""):
        return s.upper() or "empty", None, None
    num = r"[+-]?(?=[0-9.]*[0-9])(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
    if s[0] in "<>≤≥" and re.fullmatch(num, s[1:].lstrip()):
        return "limit", None, None
    enclosed = s[0] in "([" and s[-1] in ")]"
    edges = (s[0], s[-1]) if enclosed else ("[", "]")
    halves = re.split(r"[,，;]" if enclosed else r"~|～|至|–|—|to|\.\.|(?<=\s)-(?=\s)",
                      s[1:-1] if enclosed else s)
    if len(halves) == 2 and all(re.fullmatch(num, h.strip()) for h in halves):
        low, high = map(Fraction, halves)
        if low > high or (low == high and edges != ("[", "]")):
            return "reversed", None, None
        if -999 in (low, high):
            return "-999", None, None
        converted = [independently(t.strip(), source, goal) for t in halves]
        if any(t[0] == "unit" for t in converted):
            return "unit", None, None
        return "interval", (edges[0], converted[0][1], converted[1][1], edges[1]), None
    parts = [p.strip() for p in s.split("±")]
    if len(parts) > 2 or not all(re.fullmatch(num, p) for p in parts):
        return "syntax", None, None
    value = Fraction(parts[0])
    width = Fraction(parts[1]) if len(parts) == 2 else None
    if value == -999:
        return "-999", None, None
    if width is not None and width < 0:
        return "spread", None, None
    if not goal or not source:
        return "unit", None, None
    symbols = str.maketrans({"³": "3", "μ": "u", "µ": "u", "℃": "°C"})
    a, b = source.translate(symbols), goal.translate(symbols)
    scale = {"g/m3": 10**9, "mg/m3": 10**6, "ug/m3": 1000, "ng/m3": 1}
    if a in {"uW", "mW", "W", "kW", "MW"}:
        scale = {"uW": 1, "mW": 1000, "W": 10**6, "kW": 10**9, "MW": 10**12}
    if a in {"m²","cm²","mm²","km²"}:
        scale = {"m²":10**6,"cm²":100,"mm²":1,"km²":10**12}
    if a in {"m⁻²","cm⁻²","mm⁻²","km⁻²"}:
        scale = {"m⁻²":10**6,"cm⁻²":10**10,"mm⁻²":10**12,"km⁻²":1}
    if a != b:
        if a in scale and b in scale:
            ratio = Fraction(scale[a], scale[b])
            value *= ratio
            if width is not None:
                width *= ratio
        elif (a, b) == ("K", "°C"):
            value -= Fraction(27315, 100)
        elif (a, b) == ("°C", "K"):
            value += Fraction(27315, 100)
        else:
            return "unit", None, None
    return "number", value, width


def read_matrix(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f, delimiter="\t" if path.suffix.lower() == ".tsv" else ",", strict=True))


def balance(rules, inbox, out, pending=False):
    cfg, case = unpack(rules), unpack(inbox / "case.json")
    if not pending:
        out = review_root(rules, inbox, out)
    names = output_names(case, out)
    result = unpack(out / "result.json")
    src = (inbox / cfg["file"]).resolve()
    insist(inbox.resolve() in src.parents, "原表路径")
    hashes = fingerprints(inbox)
    insist(hashes == result["snapshots"], "输入增加、删除或被改动")
    journal = unpack(out / names["trail"])
    head, raw_rows, bom, sql = input_matrix(src, cfg)
    insist(journal["source"] == {"file": cfg["file"], "sql": sql, "header": head}, "文件与列来源")
    log, groups = [], defaultdict(list)
    if bom:
        log.append([0, 0, "BOM", "\ufeff", ""])
    cols = [normal(s, 0, j, log) for j, s in enumerate(head, 1)]
    entries = journal["ledger"]
    insist(cols == journal["columns"] and len(raw_rows) == len(entries), "源记录覆盖")
    fields, kinds = (cfg["value"], cfg["unit"]), Counter()
    missing_key = False
    routes = ["held"] * len(entries)
    for i, (raw, rec) in enumerate(zip(raw_rows, entries), 1):
        row = dict(zip(cols, (normal(s, i, j, log) for j, s in enumerate(raw, 1))))
        insist(qc.calendar(row,cfg,i)==rec["calendar_flags"],f"日期复查 {i}")
        key = tuple(row[k] for k in cfg["keys"])
        target = cfg["to"]
        if isinstance(target, dict):
            target = target.get(row[cfg["analyte"]])
        v, u = fields
        token = qc.notation(row[v],row[u])
        kind,point,error = ("frost",None,None) if qc.coded(token,cfg) else independently(token,row[u],target)
        insist(rec["phase"]==qc.state(kind) and rec["ruling"]==cfg.get("air_merge","same_air"),"观测状态")
        boundary = independently(token[1:].strip(),row[u],target)[1] if kind=="limit" else None
        if boundary is not None:
            mark,raw_value,unit = rec["threshold"]
            insist(mark==token[0] and Fraction(raw_value)==boundary and unit==target,"截尾边界")
        else:
            insist("threshold" not in rec,"非截尾行不应填数值界限")
        insist(bool(rec.get("boundary_unit_conflict"))==(kind=="limit" and boundary is None),"限值换算状态")
        kinds[kind] += 1
        insist((rec["index"], rec["raw"], rec["key"], rec["kind"]) == (i, raw, list(key), kind), f"原文 {i}")
        normalized = rec["normalized"]
        if point is None:
            insist(normalized is None, f"缺失值遭插补 {i}")
            fingerprint = tuple(row.values())
        else:
            insist(isinstance(normalized, dict), f"数值 {i}")
            if kind == "interval":
                written = normalized[v]
                a, b = written[1:-1].split(", ")
                insist((written[0], Fraction(a), Fraction(b), written[-1]) == point, f"区间 {i}")
            else:
                insist(Fraction(normalized[v]) == point, f"数值 {i}")
            spread = normalized["__spread"]
            insist((Fraction(spread) if spread else None) == error, f"离散量 {i}")
            row[v], row[u] = normalized[v], target
            insist(normalized == dict(row, __spread=spread, __source=str(i)), f"保留列 {i}")
            fingerprint = (tuple(value for k, value in row.items() if k != v), point, error)
        for j, name in enumerate(cols, 1):
            outputs = [name]
            if name == v and error is not None:
                outputs.append("__spread")
            insist(rec["cells"][j-1] == [j, name, raw[j-1], row[name], outputs], f"单元格 {i}/{j}")
        insist(len(rec["cells"]) == len(cols), "单元格总数")
        if all(key):
            groups[key].append((i-1, fingerprint, kind))
        else:
            missing_key = True
    insist(log == journal["repairs"], "文字修复轨迹")
    for members in groups.values():
        first, sample, _ = min(members, key=lambda member: raw_rows[member[0]])
        split = any(mark != sample for _, mark, _ in members)
        winner = qc.choose([entries[idx] for idx,_,_ in members],cfg,split)
        if winner is not None:
            first = winner["index"]-1
        for idx, _, kind in members:
            if winner is None:
                routes[idx] = "conflict"
            elif kind in ("number", "interval") or split:
                routes[idx] = "kept" if first == idx else "duplicate"
                insist(entries[idx].get("canonical_row") == first+1, "保留行指针")
    insist(routes == [e["route"] for e in entries], "成员去向")
    cleaned, conflicts = [["__source", *cols, "__spread"]], [["__source", *cols]]
    for route, entry in sorted(zip(routes, entries), key=lambda item: item[1]["key"]):
        if route == "kept":
            cleaned.append([entry["normalized"][k] for k in cleaned[0]])
        elif route == "conflict":
            conflicts.append([str(entry["index"]), *entry["raw"]])
    insist(read_matrix(out / names["table"]) == cleaned, "清理表")
    insist(read_matrix(out / names["conflicts"]) == conflicts, "冲突表")
    counts = {k: routes.count(k) for k in ("kept", "duplicate", "held", "conflict")}
    fields = dict(counts=counts, classes=dict(kinds), records=len(entries), changes=len(log),
                  snapshots=hashes, ruleset=cfg, table=names["table"], collisions=names["conflicts"],
                  trail=names["trail"])
    for name,body in qc.audit_tables(journal,cfg).items():
        insist((out/names[name]).read_bytes()==body,"观测行与单元格明细 "+name)
    fields.update(warnings=qc.alerts(journal,cfg),report=names["report"],quality_report=names["report"],reproduce="dew_return.py")
    report = quality_report(cfg,counts,kinds,len(log),names,fields["warnings"])
    insist((out/names["report"]).read_bytes()==report.encode("utf-8"),"质量报告与独立复算不一致")
    insist((out/"dew_return.py").is_file(),"缺复跑脚本")
    doubts = sorted(set(kinds) & {"spread", "syntax", "reversed"})
    if doubts and "unit" in kinds:
        doubts.insert(0,"unit")
    if missing_key:
        doubts.append("缺业务键")
    expected = delivery(case, out, cfg, fields, doubts)
    if pending:
        expected.update(status="partial", uncertainty=expected["uncertainty"] + ["待复算"])
    else:
        scientific_record(case,out,result,expected)
    insist(result == expected, "总数、合同或配置")
    return result["status"] == "completed"


def verify(rules,inbox,out):
    balance(rules,inbox,out)
    case = unpack(inbox/"case.json")
    receipt = verify_delivery(case,inbox,out,workdir(rules,inbox,out))
    return verify_status(case,receipt)


if __name__ == "__main__":
    sys.exit(run_cli(verify, **vars(paths())))
