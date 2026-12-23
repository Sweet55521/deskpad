import sys; sys.dont_write_bytecode = True
import hashlib, json, re
from xml.etree import ElementTree as X
from types import SimpleNamespace
if __package__:
    from .motif_guard import LOCK, cli, demand, kind, drawing, apply_style, tint_markers, resolve, review, settings
    from .motif_guard import infer_plan, normalize_palette, collision_issues
    from .flight_io import auto_requested, auto_run, load_json, read_text, publish_guard, run_cli, contract, workdir
    from .pigment_math import preview
else:
    from motif_guard import LOCK, cli, demand, kind, drawing, apply_style, tint_markers, resolve, review, settings
    from motif_guard import infer_plan, normalize_palette, collision_issues
    from flight_io import auto_requested, auto_run, load_json, read_text, publish_guard, run_cli, contract, workdir
    from pigment_math import preview


def reword(text, pattern, glossary, tally):
    # Keep the tspan boundaries, including tails, even when a term crosses them.
    fields = []
    def scan(part):
        if part.text:
            fields.append((part,"text"))
        for child in part:
            scan(child)
            if child.tail:
                fields.append((child,"tail"))
    scan(text)
    line = "".join(getattr(node, attr) for node, attr in fields)
    spans = list(pattern.finditer(line))
    offset = 0
    for node, attr in fields:
        old = getattr(node,attr)
        end, pos, fragments = offset+len(old), offset, []
        for m in spans:
            if m.end() <= offset or m.start() >= end:
                continue
            if m.start() >= offset:
                fragments.extend((line[pos:m.start()], glossary[m[0]]))
                tally[m[0]] = tally.get(m[0],0)+1
            pos = max(pos,m.end())
        setattr(node, attr, "".join(fragments)+line[pos:end])
        offset = end


def recolor(src, dst, cfg, glossary):
    tree = X.ElementTree(X.fromstring(read_text(src)))
    targets, markers, alpha = drawing(tree.getroot(),cfg)
    changes = {}
    expr = re.compile("|".join(map(re.escape, sorted(glossary,key=len,reverse=True)))) if glossary else None
    def walk(n):
        if kind(n) in LOCK:
            return
        target = targets.get(n)
        if kind(n) == "text" and expr:
            reword(n,expr,glossary,changes)
        if target:
            apply_style(n,target)
        for item in n:
            walk(item)
    walk(tree.getroot())
    tint_markers(tree.getroot(),cfg,markers)
    dst.parent.mkdir(parents=True,exist_ok=True)
    tree.write(dst, encoding="utf-8",xml_declaration=True)
    return dict(terms=changes, effective_opacity=alpha, markers=markers,
                sha256=hashlib.sha256(dst.read_bytes()).hexdigest())


@publish_guard
def deliver(job, inbox, out):
    p = SimpleNamespace(job=job,inbox=inbox,out=out)
    case = load_json(p.inbox/"case.json")
    keys, files = contract(case)
    keys -= {"all_present","delivery_audit"}
    files = [v.removeprefix("/app/output/") for v in files]
    temp = workdir(job,inbox,out)/"vector-review"
    record = dict.fromkeys(keys)
    record.update(case_id=case["case_id"],status="partial",uncertainty=["尚未完成系列核验"])
    p.out.mkdir(parents=True, exist_ok=True)
    def save():
        (p.out/"result.json").write_bytes((json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode())
    save()
    try:
        cfg, glossary = settings(p)
        facts = dict(panels={}, palette=cfg["palette"], face=cfg["face"], sizes=cfg["sizes"], stroke=cfg["stroke"])
        issues = []
        for item in cfg["panels"]:
            name = cfg["targets"][item]
            src, dst = resolve(p.inbox,item), resolve(p.out,name)
            demand(src.suffix.lower()==".svg", "只接受 SVG 图稿")
            if not src.is_file():
                issues.append("缺图，未生成替代品 " + item)
                continue
            try:
                details = recolor(src,dst,cfg,glossary)
                risks = review(src,dst,cfg,glossary,details)
                rendered = preview(dst,resolve(temp,item+".png"))
                details["render"] = rendered
                if rendered["engine"]=="geometry":
                    details["limitations"] = [rendered["warning"]]
                if risks:
                    issues.extend(item+" "+risk for risk in risks)
                    dst.write_bytes(src.read_bytes())
                    details = dict(restored_source=True,sha256=hashlib.sha256(dst.read_bytes()).hexdigest(),
                                   rejected=risks)
                facts["panels"][name] = details
            except Exception as exc:
                issues.append(item+" "+str(exc))
                if dst.is_file():
                    dst.write_bytes(src.read_bytes())
                    facts["panels"][name] = dict(restored_source=True,sha256=hashlib.sha256(src.read_bytes()).hexdigest())
        facts["source_files"] = {v:k for k,v in cfg["targets"].items()}
        absent = (set(files) | set(cfg.get("wanted",[]))) - {"result.json"} - facts["panels"].keys()
        facts["pending"] = sorted(absent)
        issues.extend("待补交 "+s for s in sorted(absent))
        record.update(facts)
        for k,v in cfg.get("bind",{}).items():
            demand(k not in ("case_id","status","uncertainty"), "固定键不可重绑")
            record[k] = facts[v]
        issues.extend("未填 "+k for k in keys if record[k] is None)
        record.update(uncertainty=issues,status="partial" if issues else "completed")
    except Exception as exc:
        record["uncertainty"] = [f"{type(exc).__name__}: {exc}"]
    save()
    return 2 if record["status"] == "partial" else 0


if __name__ == "__main__":
    if auto_requested():
        sys.exit(auto_run(deliver,"isobars.json",infer_plan))
    sys.exit(run_cli(deliver,**vars(cli())))
