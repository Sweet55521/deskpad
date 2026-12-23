import sys; sys.dont_write_bytecode = True
import csv, re
from collections import Counter, defaultdict
from fractions import Fraction
if __package__:
    from .decimal_sieve import delivery, fingerprints, input_matrix, output_names, paths, unpack
    from .flight_io import check_receipt, review_root, run_cli
else:
    from decimal_sieve import delivery, fingerprints, input_matrix, output_names, paths, unpack
    from flight_io import check_receipt, review_root, run_cli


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
    s = raw.replace("−", "-")
    if s.upper() in ("ND", "<LOD", "<LOQ", "NA", ""):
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
        key = tuple(row[k] for k in cfg["keys"])
        target = cfg["to"]
        if isinstance(target, dict):
            target = target.get(row[cfg["analyte"]])
        v, u = fields
        kind, point, error = independently(row[v], row[u], target)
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
        for idx, _, kind in members:
            if split:
                routes[idx] = "conflict"
            elif kind in ("number", "interval"):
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
    doubts = sorted(set(kinds) & {"unit", "spread", "syntax", "reversed"})
    if missing_key:
        doubts.append("缺业务键")
    expected = delivery(case, out, cfg, fields, doubts)
    if pending:
        expected.update(status="partial", uncertainty=expected["uncertainty"] + ["待复算"])
    else:
        check_receipt(case, out, result)
        for key in ("all_present", "delivery_audit"):
            result.pop(key, None)
            expected.pop(key, None)
    insist(result == expected, "总数、合同或配置")
    return result["status"] == "completed"


if __name__ == "__main__":
    sys.exit(run_cli(balance, **vars(paths())))
