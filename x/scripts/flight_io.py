import sys; sys.dont_write_bytecode = True
import atexit, argparse, codecs, functools, hashlib, inspect, json, os, shutil, tempfile
from pathlib import Path

REQUIRED = ("required", "required_fields", "required_keys", "required_root_fields", "required_root_keys")


def read_text(path, keep_bom=False):
    data = Path(path).read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        value = data.decode("utf-16")
        return ("\ufeff" if keep_bom else "") + value
    if b"\x00" in data:
        enc = "utf-16-le" if data[1::2].count(0) > data[::2].count(0) else "utf-16-be"
        value = data.decode(enc)
        if "\0" in value:
            raise ValueError("文本中含空字节")
        return value
    try:
        return data.decode("utf-8" if keep_bom else "utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030")


def load_json(path):
    return json.loads(read_text(path))


def workdir(plan, inbox, out):
    w = Path(plan).resolve().parent
    if any(w.is_relative_to(Path(base).resolve()) for base in (inbox, out)):
        w = Path(out).resolve().parent/"work"
    if w.is_relative_to(Path(inbox).resolve()) or w.is_relative_to(Path(out).resolve()):
        raise ValueError("工作目录必须独立")
    w.mkdir(parents=True, exist_ok=True)
    return w


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def _spec(case):
    spec = case.get("output_contract") or {}
    return {"required":spec} if isinstance(spec,list) else spec


def _items(entries, files=False):
    if entries is None:
        return []
    if isinstance(entries, str):
        entries = [entries]
    if isinstance(entries, dict):
        if any(isinstance(entries.get(k),str) for k in ("path","filename","file","name")):
            entries = [entries]
        else:
            entries = [(v if files and isinstance(v,str) and "." in v and "." not in k else
                        v if files and isinstance(v,dict) and ("path" in v or "filename" in v) else k)
                       for k,v in entries.items() if not isinstance(v,dict) or v.get("required",True)]
    result = []
    for item in entries:
        if isinstance(item,dict):
            item = item.get("path") or item.get("filename") or item.get("file") or item.get("name") or item.get("key")
        if not isinstance(item,str) or not item.strip():
            raise ValueError("合同的文件或字段缺少有效名称")
        result.append(_relative(item) if files else item)
    return list(dict.fromkeys(result))


def _relative(name):
    s = str(name).replace("\\","/").removeprefix("/app/output/")
    if not s or s.startswith("/") or ":" in s or "\0" in s or any(x in ("","..",".") for x in s.rstrip("/").split("/")):
        raise ValueError("交付路径必须位于输出目录内 "+s)
    return s


def contract(case):
    """Return required root keys and normalized required paths, preserving declaration order."""
    spec = _spec(case)
    keys = {k for name in REQUIRED for k in _items(spec.get(name))}
    if not keys:
        reserved = {*REQUIRED,"type","required_files","files","allowed_files","additionalProperties",
                    "$schema","description","report_format","format","report","rules","schemas","file_schemas",
                    "evidence_schema","evidence_format","stats_keys","report_keys","strict","instructions",
                    "required_stats_keys","stats_fields","stats","report_rules","output_format","constraints",
                    "viewBox","viewbox","view_box","svg","svg_contract","svg_rules","svg_constraints",
                    "geometry","layout","canvas","root_coordinates","coordinate_system","required_ids",
                    "node_ids","element_ids","ids","svg_ids","forbidden","forbidden_attributes",
                    "forbidden_elements","forbidden_features","prohibited","nodes","required_nodes",
                    "exact_ids","id_templates","coordinates","svg_geometry","svg_requirements","svg_layout",
                    "forbid","forbidden_tags","disallowed_attributes","root_coordinate_system","root_svg",
                    "plot_area","plot_box","plot_bounds","plot_rect","x_domain","y_domain","x_positions",
                    "baseline_y","width","height","id_column","no_transform","no_clip_path","no_mask","no_url"}
        fields = spec.get("properties",spec.get("fields"))
        if fields is None:
            fields = [k for k in spec if k not in reserved and "." not in k and not k.endswith(("_schema","_format"))]
        keys = set(fields) if isinstance(fields,dict) else set(_items(fields))
    files = spec.get("files",[])
    if isinstance(files,list):
        files = [f for f in files if not isinstance(f,dict) or f.get("required",True)]
    required = _items(spec.get("required_files"),True)
    return keys,list(dict.fromkeys(required+_items(files,True)))


def allowed_files(case):
    spec = _spec(case)
    if spec.get("allowed_files") is None:
        return None
    names = _items(spec["allowed_files"],True)
    if "result.json" in _items(spec.get("required_files"),True) and "result.json" not in names:
        names.append("result.json")
    return names


def permitted(case, name):
    allowed = allowed_files(case)
    return allowed is None or name in allowed or any(name.startswith(s) for s in allowed if s.endswith("/"))


def resolve_output_targets(case, out, defaults):
    """Map roles to relative filenames. Unmatched auxiliary files stay private when restricted."""
    choices = list(dict.fromkeys(contract(case)[1]+(allowed_files(case) or [])))
    choices = [p for p in choices if p != "result.json" and not p.endswith("/") and permitted(case,p)]
    mapping = isinstance(defaults,dict)
    names = {k:_relative(v) for k,v in (defaults.items() if mapping else ((v,v) for v in defaults))}
    available = dict(names)
    declared = _spec(case).get("files",{})
    if isinstance(declared,dict):
        for key,value in declared.items():
            if key in available and isinstance(value,(str,dict)):
                explicit = value if isinstance(value,str) else value.get("path") or value.get("filename")
                if explicit and _relative(explicit) in choices:
                    names[key] = _relative(explicit)
                    choices.remove(names[key])
                    del available[key]
    aliases = ("clean cleaned tidy", "stats estimates statistics analysis", "report findings tracks",
               "members joined merged", "ledger exclusions", "chart profile plot figure",
               "presentation talk fitted slides deck", "readings evidence audit verification")
    def related(key, name, candidate):
        a,b = Path(name),Path(candidate)
        words = {str(key).lower(),a.stem.lower()}
        return a.suffix.lower()==b.suffix.lower() and (b.stem.lower() in words or
            any(words.intersection(group.split()) and b.stem.lower() in group.split() for group in aliases))
    def fallback(key,value,candidate):
        ext = Path(candidate).suffix.lower()
        if ext != Path(value).suffix.lower():
            return False
        # An unknown JSON file cannot be satisfied by renaming a diagnostic ledger.
        if ext==".json" and key not in ("stats","evidence"):
            return False
        return key not in ("conflicts","ledger") or sum(Path(v).suffix==ext for v in available.values())==1
    for match in (lambda k,v,f: v==f, lambda k,v,f: Path(v).name==Path(f).name, related, fallback):
        for key,value in list(available.items()):
            if value=="result.json":
                continue
            options = [f for f in choices if match(key,value,f)]
            if not options:
                continue
            if len(options)>1 and len({Path(v).suffix for v in available.values()})>1:
                continue
            name = options[0]
            names[key] = name
            choices.remove(name)
            del available[key]
    return names if mapping else list(names.values())


def receipt_path(case, out, work):
    return artifact_path(case,out,work,"result.json")


def artifact_path(case, out, work, name):
    name = _relative(name)
    root = Path(out if permitted(case,name) else work).resolve()
    dst = root/name
    if (root not in dst.resolve().parents or dst.is_symlink() or
            (not permitted(case,name) and dst.resolve().is_relative_to(Path(out).resolve())) or
            (dst.is_file() and dst.stat().st_nlink>1)):
        raise ValueError("不允许覆盖链接 "+name)
    return dst


def unexpected_files(case, out):
    if allowed_files(case) is None or out.resolve() in _internal:
        return []
    return sorted(name for f in out.rglob("*") if f.is_file()
                  for name in [f.relative_to(out).as_posix()] if not permitted(case,name))


def evidence(case, out, packet):
    keys, requested = contract(case)
    absent = sorted(k for k in keys-{"all_present","delivery_audit"} if packet.get(k) is None)
    found, missing = {}, []
    if permitted(case,"result.json"):
        requested.append("result.json")
    for name in sorted(set(requested)):
        if not permitted(case,name):
            missing.append(name)
            continue
        target = (out/name).resolve()
        if out.resolve() not in target.parents or not target.is_file() or not target.stat().st_size:
            missing.append(name)
        elif name != "result.json":
            found[name] = sha(target)
    extras = unexpected_files(case,out)
    ok = not absent and not missing and not extras and case["case_id"] == packet.get("case_id")
    return ok, {"files":found,"missing_files":missing,"missing_fields":absent,"unexpected_files":extras}


def check_receipt(case, out, packet):
    ok, audit = evidence(case, out, packet)
    actual = packet.get("delivery_audit", {})
    if (packet.get("all_present") is not ok or any(actual.get(k) != v for k,v in audit.items())
            or packet.get("case_id") != case["case_id"] or (not ok and packet.get("status")=="completed")):
        raise ValueError("交付清单、产物哈希或必填字段改变")
    return ok


def stamp(out, value, work=None):
    buf = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)+"\n").encode()
    with tempfile.NamedTemporaryFile(dir=work or out, delete=False) as f:
        f.write(buf)
    try:
        try:
            os.replace(f.name, out/"result.json")
        except OSError as exc:
            if exc.errno != 18 and getattr(exc,"winerror",None) != 17:
                raise
            shutil.copyfile(f.name,out/"result.json")
    finally:
        Path(f.name).unlink(missing_ok=True)


def sources(inbox, exclude=None):
    return {p.relative_to(inbox).as_posix():sha(p) for p in sorted(inbox.rglob("*"))
            if p != exclude and p.is_file() and not p.is_symlink() and inbox.resolve() in p.resolve().parents}


def check_output_tree(out):
    root = out.resolve()
    for entry in out.rglob("*"):
        if (entry.is_symlink() or root not in entry.resolve().parents or
                (entry.is_file() and entry.stat().st_nlink > 1)):
            raise ValueError("交付目录内含链接，请使用独立目录")


def artifacts(out):
    check_output_tree(out)
    return sources(out, out/"result.json")


def close_case(case, out, packet, plan, inbox, rolled=False, work=None, private=None):
    work = work or workdir(plan,inbox,out)
    dest = receipt_path(case,out,work)
    if not dest.is_file():
        stamp(dest.parent,packet,work)
    ok, audit = evidence(case, out, packet)
    audit["source"] = sources(inbox)
    if private:
        audit["work_files"] = private
    audit["artifacts"] = artifacts(out)
    if rolled:
        prior = packet["delivery_audit"]
        audit["restored_plan_sha256"] = prior.get("restored_plan_sha256") or prior.get("plan_sha256")
    if plan.is_file():
        audit["plan_sha256"] = sha(plan)
    audit["restored"] = rolled
    packet.update(all_present=ok, delivery_audit=audit)
    if not ok:
        packet["status"] = "partial"
        packet["uncertainty"].extend("已有未许可文件 "+f for f in audit["unexpected_files"])
        for k in audit["missing_fields"]+audit["missing_files"]:
            if not any(k in str(msg) for msg in packet["uncertainty"]):
                packet["uncertainty"].append("缺交 "+k)
    stamp(dest.parent,packet,work)
    check_receipt(case,out,load_json(dest))


def verify_delivery(case,inbox,out,work):
    if unexpected_files(case,out):
        raise ValueError("交付目录含合同未许可的文件")
    packet = load_json(receipt_path(case,out,work))
    audit = packet["delivery_audit"]
    if audit["source"] != sources(inbox):
        raise ValueError("原始来源已变化")
    if audit["artifacts"] != artifacts(out):
        raise ValueError("交付目录的文件或内容已变化")
    for name,digest in audit.get("work_files",{}).items():
        if permitted(case,name) or sha(artifact_path(case,out,work,name)) != digest:
            raise ValueError("工作区核验附件已变化 "+name)
    check_receipt(case,out,packet)
    return packet


def review_root(plan,inbox,out,work=None):
    """Verified read view for legacy independent checkers, including private sidecars."""
    plan,inbox,out = map(Path,(plan,inbox,out))
    case = load_json(inbox/"case.json")
    if allowed_files(case) is None or out.resolve() in _internal:
        return out
    work = Path(work) if work else workdir(plan,inbox,out)
    packet = verify_delivery(case,inbox,out,work)
    audit = packet["delivery_audit"]
    if audit.get("plan_sha256") != sha(plan):
        raise ValueError("工作方案已变化")
    tmp = tempfile.TemporaryDirectory(dir=work)
    atexit.register(tmp.cleanup)
    view = Path(tmp.name)
    _internal.add(view.resolve())
    for name in {**audit["artifacts"],**audit.get("work_files",{})}:
        target = view/_relative(name)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(artifact_path(case,out,work,name),target)
    stamp(view,packet)
    return view


_internal = set()


def _restricted(fn, call, plan, inbox, work, out, case, initial):
    """Build in work first. No scratch path is ever opened under the allowlisted output."""
    dest = receipt_path(case,out,work)
    if unexpected_files(case,out):
        close_case(case,out,dict(initial,uncertainty=[]),plan,inbox,work=work)
        return 2
    previous = None
    if dest.is_file():
        try:
            old = verify_delivery(case,inbox,out,work)
            if old["status"]=="completed" or old["delivery_audit"].get("restored"):
                previous = old
        except (ValueError, OSError, AttributeError, TypeError, KeyError):
            pass
    stamp(dest.parent,initial,work)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        stage = Path(tmp)
        _internal.add(stage.resolve())
        call.arguments[list(call.arguments)[3 if "work" in call.arguments else 2]] = stage
        stamp(stage,initial)
        try:
            code = fn(*call.args,**call.kwargs)
            packet = load_json(stage/"result.json")
            if packet.get("case_id") != case["case_id"]:
                raise ValueError("案例编号不一致")
            built = artifacts(stage)
            complete = packet.get("status")=="completed" and evidence(case,stage,packet)[0]
        except Exception as exc:
            code,built,complete = 2,{},False
            packet = dict(initial,uncertainty=[f"{type(exc).__name__}: {exc}"])
        finally:
            _internal.discard(stage.resolve())
        if previous and not complete:
            packet = dict(previous,status="partial",uncertainty=[*packet.get("uncertainty",[]),"已恢复上次核验的文件"])
            close_case(case,out,packet,plan,inbox,True,work,previous["delivery_audit"].get("work_files",{}))
        else:
            private = {}
            targets = {name:artifact_path(case,out,work,name) for name in built}
            for name,target in targets.items():
                if target.resolve() in (plan.resolve(),dest.resolve()) or target.resolve().is_relative_to(inbox.resolve()):
                    raise ValueError("产物与工作方案或原件重名 "+name)
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(stage/name,target)
                if sha(target)!=built[name]:
                    raise ValueError("交付文件读回不符 "+name)
                if not permitted(case,name):
                    private[name] = built[name]
            close_case(case,out,packet,plan,inbox,False,work,private)
        return code if packet["status"]=="completed" else (False if type(code) is bool else 2)


def publish_guard(fn):
    signature = inspect.signature(fn)
    @functools.wraps(fn)
    def guarded(*args, **kwargs):
        call = signature.bind(*args, **kwargs)
        call.apply_defaults()
        values = list(call.arguments.values())
        plan, inbox = map(Path,values[:2])
        explicit = "work" in call.arguments
        out = Path(values[3 if explicit else 2]).resolve()
        if out.is_relative_to(inbox.resolve()) or inbox.resolve().is_relative_to(out):
            raise ValueError("交付目录不可与原件重叠")
        work = Path(values[2]).resolve() if explicit else workdir(plan,inbox,out)
        if work.is_relative_to(inbox.resolve()) or work.is_relative_to(out):
            raise ValueError("工作目录不可写入原件或交付区")
        case = load_json(inbox/"case.json")
        out.mkdir(parents=True, exist_ok=True)
        check_output_tree(out)
        work.mkdir(parents=True, exist_ok=True)
        result = out/"result.json"
        initial = dict.fromkeys(contract(case)[0])
        initial.update(case_id=case["case_id"], status="partial", all_present=False, uncertainty=["正在核验"])
        if allowed_files(case) is not None:
            return _restricted(fn,call,plan,inbox,work,out,case,initial)
        with tempfile.TemporaryDirectory(dir=work) as temp:
            backup = Path(temp)
            previous = None
            if result.is_file():
                try:
                    candidate = load_json(result)
                    audit = candidate.get("delivery_audit",{})
                    verified = candidate.get("status")=="completed" or (
                        candidate.get("status")=="partial" and audit.get("restored") is True)
                    if (verified and candidate.get("case_id")==case["case_id"]
                            and audit.get("source")==sources(inbox) and audit.get("artifacts")==artifacts(out)
                            and check_receipt(case,out,candidate)):
                        previous = candidate
                except (ValueError, OSError, AttributeError, TypeError, KeyError):
                    pass
            if previous:
                for f in out.rglob("*"):
                    if f.is_file() and not f.is_symlink() and f != result and out in f.resolve().parents:
                        target = backup/f.relative_to(out)
                        target.parent.mkdir(parents=True,exist_ok=True)
                        shutil.copyfile(f,target)
            stamp(out,initial)
            failure = None
            try:
                code = fn(*args, **kwargs)
                packet = load_json(result)
                if packet.get("case_id") != case["case_id"]:
                    raise ValueError("案例编号不一致")
            except Exception as exc:
                failure = exc
                try:
                    packet = load_json(result)
                    if packet.get("case_id") != case["case_id"]:
                        packet = dict(initial)
                except (ValueError, AttributeError, OSError):
                    packet = dict(initial)
                packet.update(status="partial", uncertainty=[f"{type(exc).__name__}: {exc}"])
                code = 2
            complete = packet.get("status")=="completed" and evidence(case,out,packet)[0]
            restored = bool(previous and not complete)
            if restored:
                rejected = None
                for f in list(out.rglob("*")):
                    rel = f.relative_to(out)
                    if f != result and f.is_file() and not (backup/rel).exists():
                        if rejected is None:
                            rejected = Path(tempfile.mkdtemp(prefix="rejected-", dir=work))
                        (rejected/rel).parent.mkdir(parents=True,exist_ok=True)
                        shutil.move(str(f),str(rejected/rel))
                for f in backup.rglob("*"):
                    if f.is_file():
                        dst = out/f.relative_to(backup)
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(f,dst)
                reason = packet.get("uncertainty") or ["新版本未通过核验"]
                packet = dict(previous,status="partial",uncertainty=[*reason,"已恢复上次核验的文件"])
            close_case(case,out,packet,plan,inbox,restored)
            if failure:
                raise failure
            return code if complete else (False if type(code) is bool else 2)
    return guarded


def write_reproduction(dest, entry, plan, inbox, work_arg=False, verifier=None, filename="synoptic_return.py"):
    """Freeze the resolved plan and input fingerprints, never the source files."""
    script = '''import sys; sys.dont_write_bytecode = True
import argparse, hashlib, os, subprocess
from pathlib import Path

'''
    script += "ENTRY, VERIFY, WITH_WORK = " + repr((entry, verifier, work_arg)) + "\n"
    script += "PLAN = " + repr(Path(plan).read_bytes()) + "\n"
    script += "PLAN_NAME = " + repr(Path(plan).name) + "\n"
    script += "SOURCE = " + repr(sources(Path(inbox))) + "\n"
    script += '''
def main():
    parser = argparse.ArgumentParser(description="按冻结方案重放，保留原交付目录")
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--work", type=Path, default=Path("/app/work/replay"))
    parser.add_argument("--output", type=Path, default=Path("/app/work/replay-output"))
    parser.add_argument("--skill-dir", type=Path, default=os.environ.get("SKILL_DIR"))
    opt = parser.parse_args()
    roots = [opt.skill_dir] if opt.skill_dir else [Path("/skills/weekly-skill"), Path("/app/submission"), Path.cwd()]
    scripts = next((p/"scripts" for p in roots if (p/"scripts"/ENTRY).is_file()), None)
    if scripts is None:
        parser.error("请用 --skill-dir 指定本技能根目录")
    inbox, work, out = (p.resolve() for p in (opt.input,opt.work,opt.output))
    for a,b in ((inbox,work),(inbox,out),(work,out)):
        if a.is_relative_to(b) or b.is_relative_to(a):
            parser.error("输入、工作与交付目录须相互独立")
    actual = {}
    for p in sorted(inbox.rglob("*")):
        if p.is_file() and not p.is_symlink() and inbox in p.resolve().parents:
            h = hashlib.sha256()
            with p.open("rb") as stream:
                for block in iter(lambda: stream.read(1048576), b""):
                    h.update(block)
            actual[p.relative_to(inbox).as_posix()] = h.hexdigest()
    if actual != SOURCE:
        parser.error("原始输入清单或字节已变化，请使用原始只读快照")
    work.mkdir(exist_ok=True,parents=True)
    plan = work/PLAN_NAME
    if plan.is_symlink() or (plan.exists() and plan.stat().st_nlink>1):
        parser.error("复跑方案不可为链接")
    plan.write_bytes(PLAN)
    argv = [plan,inbox,work,out] if WITH_WORK else [plan,inbox,out]
    for program in (ENTRY, VERIFY):
        if program:
            subprocess.run([sys.executable,"-B",scripts/program,*argv],check=True)
    subprocess.run([sys.executable,"-B",scripts/"flight_io.py",inbox,out,"--work",work],check=True)


if __name__ == "__main__":
    main()
'''
    filename = _relative(filename)
    path = Path(dest)/filename
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(script.encode("utf-8"))
    return filename


def auto_requested(argv=None):
    return any(s.split("=")[0] in ("--auto","--input","--output","--work") for s in
               (sys.argv[1:] if argv is None else argv))


def auto_options(argv=None):
    p = argparse.ArgumentParser(description="从 case.json、task.md 和原件推导方案，按交付合同运行")
    p.add_argument("--auto",action="store_true")
    for key,default in (("input","/input"),("work","/app/work"),("output","/app/output")):
        p.add_argument("--"+key,type=Path,default=Path(default))
    args = p.parse_args(argv)
    inbox,work,out = (getattr(args,k).resolve() for k in ("input","work","output"))
    if (inbox.is_relative_to(out) or out.is_relative_to(inbox) or work.is_relative_to(inbox)
            or work.is_relative_to(out) or out.is_relative_to(work) or inbox.is_relative_to(work)):
        p.error("输入、工作和交付目录须分开")
    work.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=True)
    check_output_tree(out)
    return inbox,work,out


def auto_run(fn, filename, infer_plan, argv=None):
    try:
        inbox,work,out = auto_options(argv)
        case = load_json(inbox/"case.json")
        task = read_text(inbox/"task.md") if (inbox/"task.md").is_file() else ""
        plan = work/_relative(filename)
        if plan.is_symlink() or (plan.is_file() and plan.stat().st_nlink>1):
            raise ValueError("工作方案不可为链接")
        spec = infer_plan(case,task,inbox)
        plan.write_bytes((json.dumps(spec,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode())
        params = (plan,inbox,work,out) if "work" in inspect.signature(fn).parameters else (plan,inbox,out)
        return run_cli(fn,*params)
    except Exception as exc:
        if "case" in locals() and "case_id" in case:
            try:
                failed = dict.fromkeys(contract(case)[0])
            except (KeyError,TypeError,ValueError):
                print(str(exc),file=sys.stderr)
                return 2
            failed.update(case_id=case["case_id"],status="partial",uncertainty=[str(exc)])
            close_case(case,out,failed,work/filename,inbox,work=work)
        print(str(exc),file=sys.stderr)
        return 2


def run_cli(fn, *args, **kwargs):
    try:
        code = fn(*args,**kwargs)
        return (0 if code else 2) if type(code) is bool else code
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="独立核实合同回执、原件和交付文件指纹")
    parser.add_argument("inbox",type=Path,nargs="?",default=Path("/input"))
    parser.add_argument("out",type=Path,nargs="?",default=Path("/app/output"))
    parser.add_argument("--work",type=Path)
    parser.add_argument("--input",type=Path)
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    try:
        inbox,out = args.input or args.inbox,args.output or args.out
        work = args.work or out.parent/"work"
        receipt = verify_delivery(load_json(inbox/"case.json"),inbox,out,work)
        print(json.dumps(receipt["delivery_audit"],ensure_ascii=False))
        sys.exit(0 if receipt["all_present"] and receipt["status"]=="completed" else 2)
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(2)
