import sys; sys.dont_write_bytecode = True
import argparse, csv, hashlib, io, json, re, sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal, Inexact, localcontext
from pathlib import Path
if __package__:
    from .flight_io import (auto_requested, auto_run, contract, load_json, publish_guard, read_text,
                            resolve_output_targets, run_cli)
else:
    from flight_io import (auto_requested, auto_run, contract, load_json, publish_guard, read_text,
                           resolve_output_targets, run_cli)

NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
PAIR = re.compile(fr"({NUMBER})(?:\s*±\s*({NUMBER}))?")
EDGES = re.compile(fr"([\[(])\s*({NUMBER})\s*[,，;]\s*({NUMBER})\s*([\])])")
RANGE = re.compile(fr"({NUMBER})\s*(?:~|～|至|–|—|\.\.|to|(?<=\s)-(?=\s))\s*({NUMBER})")
WIDTH = str.maketrans({**{i: i-65248 for i in range(65281, 65375)}, 12288: 32})
HIDDEN = "\u200b\u200c\u200d\u2060"
MASS = {"g/m3": 6, "mg/m3": 3, "ug/m3": 0, "ng/m3": -3}
POWER = {"uW": -6, "mW": -3, "W": 0, "kW": 3, "MW": 6}


def paths():
    parser = argparse.ArgumentParser(description="按键清理观测表。用 --auto 或 --input、--work、--output 自动读取原件。")
    parser.add_argument("rules", type=Path, help="工作区 JSON 规则")
    parser.add_argument("inbox", type=Path, nargs="?", default=Path("/input"))
    parser.add_argument("out", type=Path, nargs="?", default=Path("/app/output"))
    return parser.parse_args()


def unpack(path):
    return load_json(path)


def store(path, obj):
    temp = path.with_suffix(".part")
    temp.write_bytes((json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    temp.replace(path)


def fingerprints(inbox):
    files = {}
    for path in sorted(inbox.rglob("*")):
        if path.is_file():
            h = hashlib.sha256()
            with path.open("rb") as f:
                for block in iter(lambda: f.read(1048576), b""):
                    h.update(block)
            files[path.relative_to(inbox).as_posix()] = h.hexdigest()
    return files


def delivery(case, out, cfg, fields, doubts):
    keys, requested = contract(case)
    keys = keys - {"all_present", "delivery_audit"}
    body = dict.fromkeys(keys)
    body.update(fields, case_id=case["case_id"], status="partial", uncertainty=list(doubts))
    for key, source in cfg.get("assign", {}).items():
        if key in keys and body[key] is None:
            item = fields
            for segment in source.split("."):
                item = item.get(segment) if isinstance(item, dict) else None
            body[key] = item
    body["uncertainty"].extend(f"未绑定 {key}" for key in sorted(keys) if body[key] is None)
    for name in requested:
        name = name.removeprefix("/app/output/")
        path = (out / name).resolve()
        if name != "result.json" and (out.resolve() not in path.parents or not path.is_file() or not path.stat().st_size):
            body["uncertainty"].append(f"缺件 {name}")
    if not body["uncertainty"]:
        body["status"] = "completed"
    return body


def mend(raw, n, col, edits):
    changed = raw
    for label, op in (("BOM", lambda s: s.replace("\ufeff", "")),
                      ("zero-width", lambda s: s.translate(dict.fromkeys(map(ord, HIDDEN)))),
                      ("full-width", lambda s: s.translate(WIDTH)), ("trim", str.strip)):
        fixed = op(changed)
        if fixed != changed:
            edits.append([n, col, label, changed, fixed])
            changed = fixed
    return changed


def lift(text, unit, dest):
    val = text.replace("−", "-")
    if not val or val.upper() in {"ND", "<LOD", "<LOQ", "NA"}:
        return val.upper() or "empty", None, None
    if re.fullmatch(fr"[<>≤≥]\s*{NUMBER}", val):
        return "limit", None, None
    pair, sides, span = PAIR.fullmatch(val), EDGES.fullmatch(val), RANGE.fullmatch(val)
    brackets, sd = None, None
    if sides or span:
        x, upper = map(Decimal, (sides[2], sides[3]) if sides else span.groups())
        brackets = (sides[1], sides[4]) if sides else ("[", "]")
        if x > upper or (x == upper and brackets != ("[", "]")):
            return "reversed", None, None
    elif pair:
        x, sd = Decimal(pair[1]), Decimal(pair[2]) if pair[2] else None
    else:
        return "syntax", None, None
    if x == -999 or (brackets and upper == -999):
        return "-999", None, None
    if sd is not None and sd < 0:
        return "spread", None, None
    if not unit or not dest:
        return "unit", None, None
    def alias(s):
        return s.replace("μ", "u").replace("µ", "u").replace("³", "3").replace("℃", "°C")
    a, b = alias(unit), alias(dest)
    with localcontext() as ctx:
        ctx.prec = max(48, len(text) + 16)
        ctx.traps[Inexact] = True
        factor, offset = Decimal(1), Decimal(0)
        if any(a in units and b in units for units in (MASS, POWER)):
            units = MASS if a in MASS else POWER
            factor = Decimal(10) ** (units[a] - units[b])
        elif {a, b} == {"K", "°C"}:
            offset = Decimal("273.15" if b == "K" else "-273.15")
        elif a != b:
            return "unit", None, None
        scale = lambda v: v*factor+offset if offset else v*factor
        x = scale(x)
        if brackets:
            return "interval", (brackets[0], x, scale(upper), brackets[1]), None
        sd = None if sd is None else sd * factor
    return "number", x, sd


def input_matrix(src, cfg):
    if "table" in cfg or src.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
        if not cfg.get("table") or Path(str(src) + "-wal").exists():
            raise ValueError("请指定表名并提供无 WAL 的一致快照")
        sql = 'SELECT * FROM "' + cfg["table"].replace('"', '""') + '"'
        with closing(sqlite3.connect(src.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            cursor = db.execute(sql)
            head = [c[0] for c in cursor.description]
            rows = [["" if cell is None else str(cell) for cell in row] for row in cursor]
        return head, rows, False, sql
    text = read_text(src, keep_bom=True)
    bom = text.startswith("\ufeff")
    rows = csv.reader(io.StringIO(text[int(bom):], newline=""),
                      delimiter="\t" if src.suffix.lower() == ".tsv" else ",", strict=True)
    return next(rows, []), list(rows), bom, None


def infer_plan(case, task, inbox):
    """按指定列或常用语义列名读取一张长表。禁止凭空推断 ID 或折叠重复。"""
    if all(k in case for k in ("keys", "value", "unit", "to", "file")):
        return {k: case[k] for k in ("keys","value","unit","to","file","analyte","table","assign") if k in case}
    candidates = []
    for src in sorted(inbox.rglob("*")):
        if not src.is_file() or src.is_symlink():
            continue
        suffix = src.suffix.lower()
        if suffix in (".csv", ".tsv"):
            tables = [None]
        elif suffix in (".db", ".sqlite", ".sqlite3"):
            if Path(str(src)+"-wal").exists():
                raise ValueError("请提供已合并 WAL 的数据库快照")
            with closing(sqlite3.connect(src.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        else:
            continue
        for table in tables:
            cfg = dict(file=src.relative_to(inbox).as_posix())
            if table:
                cfg["table"] = table
            head, rows, _, _ = input_matrix(src, cfg)
            columns = [mend(v, 0, j, []) for j, v in enumerate(head, 1)]
            def pick(*tags):
                return next((x for tag in tags for x in columns if re.sub(r"[\W_]+","",x.casefold()) == tag), None)
            key = pick("sampleid","recordid","observationid","siteid","stationid","site","station","id",
                       "样本编号","样本id","观测编号","站点编号","站号","站点","编号")
            val = case.get("value") or pick("raw","value","rawvalue","reading","measurement","result","pm25","concentration",
                        "原始值","原始读数","测量值","观测值","读数","数值","浓度","值")
            unit = case.get("unit_column") or pick("unit","units","u","rawunit","原单位","测量单位","单位")
            if not (key or case.get("keys")) or val not in columns or unit not in columns:
                continue
            analyte = pick("measure","metric","analyte","parameter","pollutant","variable","指标","物质","污染物","参数")
            time = pick("time","timestamp","date","datetime","时间","日期","采样时间","观测时次")
            group = pick("group","class","type","stationtype","category","组别","分组","站点类型")
            cfg.update(keys=case.get("keys") or list(dict.fromkeys(k for k in (key,analyte,time,group) if k)),
                       value=val, unit=unit)
            if analyte:
                cfg["analyte"] = analyte
            goals = {}
            for row in rows:
                if len(row) != len(columns):
                    raise ValueError(f"{src.name} 存在列数不符的记录")
                group_key = mend(row[columns.index(analyte)], 0, 0, []) if analyte else ""
                raw_unit = mend(row[columns.index(unit)], 0, 0, [])
                if raw_unit:
                    goals.setdefault(group_key, set()).add(raw_unit)
            dest = case.get("to") or case.get("target_unit") or case.get("target_units")
            if not dest:
                units = re.findall(r"(?:(?:统一|转换|换算)(?:换算|单位)?(?:为|到|至|成)?|转(?:换|化)?(?:为|至|成)|目标单位\s*(?:是|为|[:：])?|(?i:\bconvert\s+to|\bin\b))\s*[\x60‘“'\x22]*([µμunm]?g/m[³3]|[µμumkM]?W|°C|℃|K\b)", task)
                if len(set(units)) > 1 and analyte:
                    dest = {}
                    for name in goals:
                        for clause in re.split(r"[,，；;。\n]",task):
                            choices = [u for u in units if u in clause]
                            if name in clause and len(set(choices))==1:
                                dest[name] = choices[0]
                    if set(dest) != set(goals):
                        raise ValueError("多指标目标单位对应不唯一，请按指标声明 target_units")
                elif len(set(units)) == 1:
                    dest = units[0]
                elif goals and all(len(values) == 1 for values in goals.values()):
                    dest = {k: next(iter(values)) for k, values in goals.items()} if analyte else next(iter(goals[""]))
            cfg["to"] = dest
            assign = dict(case.get("assign",{}))
            for field in contract(case)[0]:
                if field in ("clean","clean_csv","clean_path","cleaned_csv","cleaned_file"):
                    assign.setdefault(field,"table")
                elif field in ("n_valid","valid_count"):
                    assign.setdefault(field,"counts.kept")
            if assign:
                cfg["assign"] = assign
            candidates.append(cfg)
    explicit = [p for p in candidates if p["file"] == case.get("file") or Path(p["file"]).name in task]
    if len(explicit) == 1:
        candidates = explicit
    if len(candidates) != 1:
        raise ValueError("需唯一长表，列名示例 site,measure,value,unit；多表时请明确 file")
    cfg = candidates[0]
    if not cfg["to"]:
        raise ValueError('缺目标单位，例如在任务中写“统一为 ug/m3”，或给出 target_units 分指标映射')
    return cfg


def output_names(case, out):
    paths = resolve_output_targets(case, out, {"table":"cleaned.csv", "conflicts":"conflicts.csv", "trail":"decisions.json"})
    if len(set(paths.values())) != len(paths):
        raise ValueError("清洗表、冲突表和审计账本必须使用不同文件名")
    for name in paths.values():
        (out/name).parent.mkdir(parents=True, exist_ok=True)
    return paths


def separate(src, cfg):
    edits, ledger, groups = [], [], defaultdict(list)
    header, rows, bom, sql = input_matrix(src, cfg)
    if bom:
        edits.append([0, 0, "BOM", "\ufeff", ""])
    head = [mend(v, 0, j, edits) for j, v in enumerate(header, 1)]
    keys, val, unit, target = cfg["keys"], cfg["value"], cfg["unit"], cfg["to"]
    wanted = keys + [val, unit]
    if isinstance(target, dict):
        wanted.append(cfg["analyte"])
    if (not keys or len(set(keys+[val, unit])) != len(keys)+2 or not set(wanted) <= set(head)
            or not all(head) or len(set(head)) != len(head) or {"__source", "__spread"} & set(head)):
        raise ValueError("检查业务键、重名、缺列与保留列")
    for i, raw in enumerate(rows, 1):
        if len(raw) != len(head):
            raise ValueError(f"第 {i} 条列数不符")
        row = dict(zip(head, (mend(v, i, j, edits) for j, v in enumerate(raw, 1))))
        key = tuple(row[k] for k in keys)
        dest = target.get(row[cfg["analyte"]]) if isinstance(target, dict) else target
        kind, x, sd = lift(row[val], row[unit], dest)
        item = dict(index=i, raw=raw, key=list(key), kind=kind, route="held", normalized=None)
        if x is not None:
            row[val] = f"{x[0]}{x[1]}, {x[2]}{x[3]}" if kind == "interval" else str(x)
            row[unit] = dest
            item["normalized"] = dict(row, __source=str(i), __spread="" if sd is None else str(sd))
        item["cells"] = [[j, col, source, row[col], [col, "__spread"] if col == val and sd is not None else [col]]
                         for j, (col, source) in enumerate(zip(head, raw), 1)]
        ledger.append(item)
        if all(key):
            identity = tuple((k, v) for k, v in row.items() if x is None or k != val)
            groups[key].append((item, (kind, identity, x, sd)))
    for bucket in groups.values():
        disputed = len({sig for _, sig in bucket}) > 1
        winner = min((item for item, _ in bucket), key=lambda record: record["raw"])
        for item, _ in bucket:
            if disputed:
                item["route"] = "conflict"
            elif item["kind"] in ("number", "interval"):
                item["route"] = "kept" if item is winner else "duplicate"
                item["canonical_row"] = winner["index"]
    return {"columns": head, "repairs": edits, "ledger": ledger,
            "source": {"file": cfg["file"], "sql": sql, "header": header}}


def tables(out, journal, names):
    head = journal["columns"]
    tally = Counter()
    with (out / names["table"]).open("w", encoding="utf-8", newline="") as f, (
            out / names["conflicts"]).open("w", encoding="utf-8", newline="") as g:
        valid = csv.DictWriter(f, ["__source", *head, "__spread"], quoting=csv.QUOTE_ALL, lineterminator="\n")
        clashes = csv.writer(g, quoting=csv.QUOTE_ALL, lineterminator="\n")
        valid.writeheader()
        clashes.writerow(["__source", *head])
        for row in sorted(journal["ledger"], key=lambda entry: entry["key"]):
            tally[row["route"]] += 1
            if row["route"] == "kept":
                valid.writerow(row["normalized"])
            elif row["route"] == "conflict":
                clashes.writerow([row["index"], *row["raw"]])
    return {k: tally[k] for k in ("kept", "duplicate", "held", "conflict")}


@publish_guard
def process(rules, inbox, out):
    if out.resolve().is_relative_to(inbox.resolve()):
        raise ValueError("输出根不可位于输入目录")
    out.mkdir(parents=True, exist_ok=True)
    case, dest = unpack(inbox / "case.json"), out / "result.json"
    store(dest, delivery(case, out, {}, {}, ["尚未清理和复核"]))
    try:
        before = fingerprints(inbox)
        cfg = unpack(rules)
        src = (inbox / cfg["file"]).resolve()
        if inbox.resolve() not in src.parents:
            raise ValueError("原表必须位于输入目录内")
        journal = separate(src, cfg)
        names = output_names(case, out)
        store(out / names["trail"], journal)
        counts = tables(out, journal, names)
        entries = journal["ledger"]
        issues = sorted({e["kind"] for e in entries if e["kind"] in ("syntax", "unit", "spread", "reversed")})
        if any(not all(e["key"]) for e in entries):
            issues.append("缺业务键")
        payload = dict(counts=counts, classes=dict(Counter(e["kind"] for e in entries)),
                       records=len(entries), changes=len(journal["repairs"]), snapshots=before,
                       ruleset=cfg, table=names["table"], collisions=names["conflicts"], trail=names["trail"])
        packet = delivery(case, out, cfg, payload, issues)
        store(dest, dict(packet, status="partial", uncertainty=packet["uncertainty"] + ["待复算"]))
        if __package__:
            from .row_balance import balance
        else:
            from row_balance import balance
        balance(rules, inbox, out, pending=True)
        store(dest, packet)
        return packet["status"] == "completed"
    except Exception as exc:
        store(dest, delivery(case, out, {}, {}, [str(exc)]))
        raise


if __name__ == "__main__":
    if auto_requested():
        sys.exit(auto_run(process, "units.json", infer_plan))
    sys.exit(run_cli(process, **vars(paths())))
