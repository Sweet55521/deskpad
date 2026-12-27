import sys; sys.dont_write_bytecode = True
import secrets, shutil, tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import flight_io
import subprocess
from motif_guard import review, settings
from vector_dye import recolor


def check(ok, why):
    if not ok:
        raise AssertionError(why)


def transport(root):
    scene = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 180">
    <defs><symbol id="site"><circle cx="8" cy="8" r="6" fill="#246813"/></symbol>
    <marker id="flow"><path d="M0 0L6 3L0 6Z" fill="red"/></marker></defs>
    <rect x="18" y="45" width="116" height="52"/>
    <text x="24" y="76" id="dust">PM<tspan>2.5</tspan></text>
    <path d="M134,71 h100" stroke="red" fill="none" marker-end="url(#flow)"/>
    <rect x="234" y="45" width="135" height="52"/>
    <text x="246" y="76" id="station">S-018</text>
    <use href="#site" x="240" y="122" width="20" height="20"/></svg>"""
    src, dst = root/"coast.svg",root/"output"/"coast.svg"
    job = root/"series.json"
    src.write_bytes(scene.encode())
    (root/"case.json").write_bytes(b'{"case_id":"coastal-flow"}')
    (root/"terms.csv").write_bytes(b"from,to\nPM2.5,Fine\nFine,Coarse\n")
    job.write_bytes(b'{"panels":["coast.svg"]}')
    cfg, terms = settings(SimpleNamespace(job=job,inbox=root,out=dst.parent))
    log = recolor(src,dst,cfg,terms)
    check(not review(src,dst,cfg,terms,log), "未改动图件未通过")
    original = dst.read_bytes()
    for name,before,after,reason in (
        ("海风输送方向反转",b"marker-end",b"marker-start","箭头语义"),
        ("跨片段术语二次替换",b"Fine",b"Coarse","词条不符"),
        ("复用站标被重涂",b"#246813",b"#000000","符号改变"),
        ("观测站位置漂移",b'x="246"',b'x="334"',"几何")):
        check(original.count(before)==1, name+" 没有唯一注入点")
        dst.write_bytes(original.replace(before,after))
        # 即使同步改写文件摘要，仍须从原稿复核图元、词条和有向连接。
        try:
            review(src,dst,cfg,terms,dict(log,sha256=flight_io.sha(dst)))
        except ValueError as error:
            check(reason in str(error), f"{name} 触发了无关异常 {error}")
        else:
            raise AssertionError(name+" 未被拦截")
        finally:
            dst.write_bytes(original)
        print("通过",name)
    check(not review(src,dst,cfg,terms,log), "还原原稿后仍有漂移")


def cli(script,*args,code=0):
    path = Path(flight_io.__file__).parent/script
    result = subprocess.run([sys.executable,"-B",path,*args],capture_output=True,timeout=60)
    if result.returncode!=code:
        raise AssertionError((script,result.returncode,result.stderr.decode("utf-8","replace")))


def probe_discovery():
    with flight_io.air_space() as root:
        src,work,out = root/"empty",root/"work",root/"output"
        src.mkdir()
        for missing in (True,False):
            if not missing:
                (src/"case.json").write_bytes(b'{"case_id":"missing-observations"}')
            before = flight_io.sources(src)
            cli(flight_io.ENTRY+".py","digest","--input",src,"--work",work,"--output",out)
            if (out.exists() or before!=flight_io.sources(src) or not (work/"digest.md").stat().st_size
                    or not isinstance(flight_io.load_json(work/"plan.starter.json"),dict)):
                raise AssertionError("缺原件时触碰交付区、改写原件或漏写草稿")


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
        (src/"case.json").write_bytes(json.dumps(case, allow_nan=False).encode())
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
        values.write_bytes(json.dumps(extra, allow_nan=False).encode())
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
    root.mkdir(parents=True, exist_ok=True)
    try:
        transport(root)
        check(probe_discovery() is not False, "空目录探底失败")
        check(probe_contract() is not False, "合同缺键、补值或覆写检查失败")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("FAULT PROBES: 6/6 passed")


if __name__=="__main__":
    main()
