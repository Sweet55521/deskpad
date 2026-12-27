import sys; sys.dont_write_bytecode = True
import secrets, shutil, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import flight_io
import subprocess
import sample_weaver as stations
import ledger_echo as echo


def duplicated_keys(root):
    # 西站的读数与分区表均重复，直接联接会变成四行。
    (root/"pm.csv").write_bytes(b"id,pm\n001,0\n001,0\n002,7\n")
    (root/"zones.csv").write_bytes(b"id,zone\n001,W\n001,W\n002,E\n")
    plan = dict(metric="PM2.5",unit="ug/m3",layers=[
        dict(file="pm.csv",key="id",read="pm"),dict(file="zones.csv",key="id",group="zone")])
    kept,dropped,src = stations.assemble(root,plan)
    trace,_ = stations.row_ledger(root,plan,kept,dropped["rejected"])
    info = stations.station_census(trace,src,kept)
    if (info["raw_join_rows"],info["many_to_many"],info["eligible_keys"])!=(5,["001"],2) or kept["001"][1]!=0:
        raise AssertionError(info)


def conflicting_copy(root):
    # 镜像缺站、额外站和读数冲突必须分别核对。
    (root/"first.csv").write_bytes(b"id,pm\n001,0\n002,7\n003,4\n")
    (root/"mirror.csv").write_bytes(b"id,pm\n004,4\n002,70\n001,0\n")
    plan = dict(metric="PM2.5",unit="ug/m3",layers=[
        dict(file=name,key="id",read="pm") for name in ("first.csv","mirror.csv")])
    kept,dropped,_ = stations.assemble(root,plan)
    _,mirrors = stations.row_ledger(root,plan,kept,dropped["rejected"])
    if list(kept)!=["001"] or mirrors!=[dict(layer=2,absent=["003"],extra=["004"],different=["002"])]:
        raise AssertionError(mirrors)


def paired(root):
    src,out,plan = root/"input",root/"output",root/"weave.json"
    src.mkdir(parents=True)
    stations.save(src/"case.json",dict(case_id="ozone-pairs"))
    (src/"early.csv").write_bytes(b"id,o3\na,10\nb,12\nc,14\nd,100\n")
    (src/"late.csv").write_bytes(b"id,o3\nz,70\nc,19\na,11\nb,15\n")
    stations.save(plan,dict(metric="Ozone",unit="ppb",layers=[dict(file="early.csv",key="id",read="o3")],
                            soundings=[dict(wind_test="twin_t",airmatch=dict(file="late.csv",key="id",read="o3"))]))
    if not stations.weave(plan,src,out) or not echo.check_science(plan,src,out):
        raise AssertionError("正常配对无法回读")
    packet = stations.load(out/"result.json")
    match = packet["soundings"][0]
    if (match["profile_n"],match["wind_estimate"]["gap"],match["margin_gap"])!=(3,3,-5.25):
        raise AssertionError("误用行号或边缘均值")
    return (plan,src,out),packet


def tamper(root,chart):
    args,packet = paired(root)
    out = args[2]
    profile = packet["soundings"][0]
    if chart:
        target = out/profile["chart"]
        target.write_bytes(target.read_bytes().replace(b'data-station="b"',b'data-station="d"'))
        reason = "推断图的观测键"
    else:
        # 同时改回执与分析附件，不能只比较两个文件是否相等。
        profile["wind_estimate"]["probability"] = .999
        stations.save(out/"result.json",packet)
        stations.save(out/"airmass_soundings.json",packet["soundings"])
        reason = "probability"
    try:
        echo.check_science(*args)
    except ValueError as exc:
        if reason not in str(exc):
            raise
        return
    raise AssertionError("未拦截 "+reason)


def cli(script,*args,code=0):
    path = Path(flight_io.__file__).parent/script
    result = subprocess.run([sys.executable,"-B",path,*args],capture_output=True,timeout=60)
    if result.returncode!=code:
        raise AssertionError((script,result.returncode,result.stderr.decode("utf-8","replace")))


def probe_discovery():
    with flight_io.air_space() as root:
        src,work,out = root/"empty",root/"work",root/"output"
        src.mkdir()
        work.mkdir()
        approved = work/"weave.json"
        approved.write_bytes(b'{"review":"keep"}')
        for missing in (True,False):
            if not missing:
                (src/"case.json").write_bytes(b'{"case_id":"missing-observations"}')
            before = flight_io.sources(src)
            cli(flight_io.ENTRY+".py","digest","--input",src,"--work",work,"--output",out)
            if (out.exists() or before!=flight_io.sources(src) or not (work/"digest.md").stat().st_size
                    or (work/"weave.starter.json").read_bytes()!=(work/"plan.starter.json").read_bytes()
                    or approved.read_bytes()!=b'{"review":"keep"}'
                    or not isinstance(flight_io.load_json(work/"plan.starter.json"),dict)):
                raise AssertionError("盘点触碰交付区、改写原件或精修稿，或两份草稿不一致")


def probe_contract():
    with flight_io.air_space() as root:
        src,work,out = root/"input",root/"work",root/"output"
        src.mkdir()
        work.mkdir()
        plan,values = work/"plan.json",work/"contract_values.json"
        plan.write_bytes(b"{}")
        contract = {"allowed_files":[],"required":["station_count","evidence_table","fields","report","artifacts"],
                    "properties":{"station_count":{"type":"integer","minimum":1},
                    "fields":{"type":"object","required":["pm"],"properties":{"pm":{"type":"string"}}},
                    "artifacts":{"type":"array","items":{"type":"object","required":["path","sha256"]}},
                    "report":{"type":"path","value":"report.md"}} ,
                    "evidence_table":{"type":"path","required":True,"value":"observations.csv"}}
        case = {"case_id":"PM-07","output_contract":contract}
        import json
        (src/"case.json").write_bytes(json.dumps(case).encode())
        (src/"readings.csv").write_bytes(b"site,pm\nA,0\nB,16\nA,12\n")

        @flight_io.publish_guard
        def build(job,inbox,dest):
            (dest/"observations.csv").write_bytes((inbox/"readings.csv").read_bytes())
            (dest/"report.md").write_bytes(b"PM2.5 | ug/m3")
            if not (out/"observations.csv").exists():
                (dest/"obsolete.csv").write_bytes(b"old")
            flight_io.stamp(dest,dict(case_id=case["case_id"],status="completed",fields={"pm":"ug/m3"},uncertainty=[]))
            return 0

        if build(plan,src,out)!=2:
            raise AssertionError("漏填实测站数时仍然签收")
        initial = flight_io.verify_delivery(case,src,out,work)
        if initial["contract_valid"] or initial["output_contract_check"]["needs_agent_mapping"]!=["station_count"]:
            raise AssertionError("未准确定位待补字段")
        args = ["--input",src,"--work",work,"--output",out,"--finalize-values",values]
        values.write_bytes(b'{"station_count":true}')
        cli("flight_io.py",*args,code=2)
        sites = sorted({line.split(",")[0] for line in (src/"readings.csv").read_text("utf-8").splitlines()[1:]})
        extra = {"station_count":len(sites),"sites":sites,"unit":"ug/m3","qc":{"zero":0},"reviewed":True}
        values.write_bytes(json.dumps(extra).encode())
        cli(flight_io.ENTRY+".py",*args)
        first = (out/"result.json").read_bytes()
        cli("flight_io.py",*args)
        if (out/"result.json").read_bytes()!=first or build(plan,src,out)!=0:
            raise AssertionError("同目录复跑未保留已核定的补值")
        packet = flight_io.verify_delivery(case,src,out,work)
        if ((out/"obsolete.csv").exists() or packet.get("report")!="report.md" or
                packet.get("fields")!={"pm":"ug/m3"} or not isinstance(packet["artifacts"],list) or
                not packet["contract_valid"] or packet["status"]!="completed" or
                packet["output_contract_check"]["needs_agent_mapping"] or
                any(packet.get(k)!=v for k,v in extra.items())):
            raise AssertionError("合法零值、布尔值或嵌套对象丢失")
        (out/"observations.csv").write_bytes(b"site,pm\nA,99\n")
        cli("flight_io.py",*args,code=2)


def main():
    root = Path(tempfile.gettempdir()) / f"air_{secrets.token_hex(6)}"
    root.mkdir(parents=True,exist_ok=True)
    try:
        probes = (lambda:duplicated_keys(root),lambda:conflicting_copy(root),
                  lambda:tamper(root/"plot",True),lambda:tamper(root/"pvalue",False),
                  probe_discovery,probe_contract)
        passed = 0
        for probe in probes:
            if probe() is False:
                raise AssertionError(probe.__name__)
            passed += 1
        print(f"FAULT PROBES: {passed}/6 passed")
    finally:
        shutil.rmtree(root,ignore_errors=True)


if __name__=="__main__":
    main()
