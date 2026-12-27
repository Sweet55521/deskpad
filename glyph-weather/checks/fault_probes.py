import sys; sys.dont_write_bytecode = True
import json, os, secrets, shutil, subprocess, tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(SCRIPTS))
from label_budget import locked, signature, write
try:
    from PIL import Image, ImageDraw
except ImportError as exc:
    raise SystemExit("离线像素探针需要 Pillow，请在已安装 Pillow 的环境中运行。") from exc


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run(script, *args, code=0):
    result = subprocess.run([sys.executable,"-B",SCRIPTS/script,*args],capture_output=True,timeout=60,
                            env=dict(os.environ,PATH="",PYTHONDONTWRITEBYTECODE="1"))
    check(result.returncode==code,(script,result.returncode,result.stderr.decode("utf-8","replace")))
    return result.stderr.decode("utf-8","replace")


def sample(root, translation=False, contract=None):
    src,work,out = [root/k for k in ("input","work","output")]
    (src/"environment").mkdir(parents=True)
    work.mkdir()
    (src/"environment/resources.yaml").write_bytes(b"EDIT: true\n")
    (src/"task.md").write_bytes(b"Translate to English." if translation else b"Correct spelling only.")
    pairs = [("Staub","Dust"),("Wolke","Cloud")] if translation else [("Aersol","Aerosol"),("Cluod","Cloud")]
    labels = [dict(key=k,text=a,target=b,region=[x,20,x+82,48])
              for k,x,(a,b) in zip(("dust","cloud"),(24,268),pairs)]
    case = dict(case_id="lidar",image="profile.png",labels=labels,target_language="en",
                scenario="glossary_translate" if translation else "correction",output_contract=contract or {})
    write(src/"case.json",case)
    for edited,path in enumerate((src/"profile.png",work/"candidate.png")):
        image = Image.new("RGB",(384,224),(224,232,240))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0,96,383,155),fill=(42,85,146))
        draw.line([(0,182),(75,162),(190,202),(260,170),(383,198)],fill=(20,34,52),width=3)
        for label in labels:
            draw.text((label["region"][0]+4,28),label["target" if edited else "text"],fill=(11,22,36))
        if edited:
            image = image.point(lambda v:v+3)
            image.putpixel((185,33),(237,232,240))  # 孤立差值 13，不能产生第三个回贴簇。
        image.save(path)
    return src,work,out


def publish(paths,code=0,extra=()):
    src,work,out = paths
    files = (src/"profile.png",work/"candidate.png")
    before = list(map(signature,files))
    run("reading_gate.py","--auto","--input",src,"--work",work,"--output",out,*extra,code=code)
    check(before==list(map(signature,files)),"原图或候选被覆盖")
    return json.loads((out/"result.json").read_bytes())


def local(root):
    src,work,out = paths = sample(root)
    packet = publish(paths,extra=("--composite",))
    check(packet["status"]=="completed" and not packet["visual_verified"],"无视觉环境误签或阻断")
    check(packet["outside_changed_pixels"]==0 and len(list((work/"crops").glob("*.png")))==2,"框外像素漂移或未生成三联切片")
    audit = json.loads((work/"audit_report.json").read_bytes())
    check("[WARN] UNVERIFIABLE_BITMAP_OCR" in str(audit["warnings"]) and
          "UNVERIFIABLE_BITMAP_OCR" not in str(packet),"实读缺口未隔离到工作区")
    check(json.loads((work/"budget.json").read_bytes())["text_only"],"EDIT 被误当成 VISION")
    report = json.loads((out/"labels_check.json").read_bytes())
    check(report["verified_count"]==report["total_labels"]==len(report["labels"])==2 and
          report["all_verified"] and not report["visual_verified"],"未区分语义核对与像素实读")
    check(all(r["status"]=="passed" and r["actual_text"]==r["expected_text"] and
              r["verification_basis"]=="edit_request" and "observed_text" not in r
              for r in report["labels"]),"误报实读或未逐条核对下发文本")
    with Image.open(src/"profile.png") as old, Image.open(work/"candidate.png") as new, Image.open(out/packet["figure"]) as final:
        for xy in [(185,33),(80,122),(203,177)]:
            check(final.getpixel(xy)==old.getpixel(xy),"两簇之间或非目标背景发生漂移")
        for x in (24,268):
            pixels = [(i,j) for i in range(x,x+82) for j in range(20,48)]
            changes = [p for p in pixels if abs(old.getpixel(p)[0]-new.getpixel(p)[0])>100]
            check(changes and all(abs(final.getpixel(p)[0]-new.getpixel(p)[0])<5 for p in changes),"标签被错误回退")


def translation(root):
    _,work,out = paths = sample(root,True)
    packet = publish(paths)
    with Image.open(out/packet["figure"]) as figure, Image.open(work/"candidate.png") as new:
        check(figure.convert("RGB").tobytes()==new.tobytes(),"词表全译被误走局部回贴")


def unrelated(root):
    src,work,out = sample(root)
    with Image.open(src/"profile.png") as old:
        old.point(lambda v:255-v).save(work/"candidate.png")
    error = run("reading_gate.py","--audit-only",src/"profile.png",work/"candidate.png","--work",work,code=2)
    check("grid_corr" in error and not out.exists(),"反相回波未被结构审计拦截")


def stretched(root):
    src,work,out = sample(root)
    with Image.open(src/"profile.png") as old:
        old.resize((408,224)).save(work/"candidate.png")
    error = run("reading_gate.py","--audit-only",src/"profile.png",work/"candidate.png","--work",work,code=2)
    check("5%" in error and not out.exists(),"超限画幅未被拦截")


def formula(_):
    row = dict(key="co2",text="CO₂ at 298 K",width=30,swap=[["CO₂","CO2"]])
    try:
        locked(row,"keep",{"CO₂":"CO2"},"")
    except ValueError as exc:
        check("上下标" in str(exc),"未定位到化学式错误")
    else:
        raise AssertionError("二氧化碳的化学下标被改为普通数字")


def nested(root):
    names = {"figure":"plates/lidar.png","labels_check":"review/labels.json"}
    spec = {k:dict(type="path",required=True,value=v) for k,v in names.items()}
    spec["required_fields"] = ["station_summary"]
    src,work,out = paths = sample(root,contract=spec)
    check(publish(paths,2)["status"]=="partial","自定义必填值缺失仍签收")
    check({p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}==
          {*names.values(),"result.json"},"未按嵌套合同交付")
    report = json.loads((out/names["labels_check"]).read_bytes())
    summary = {"labels":len(report["labels"]),"verified":report["verified_count"]}
    values = work/"values.json"
    write(values,dict(station_summary=summary))
    run("flight_io.py","--input",src,"--work",work,"--output",out,"--finalize-values",values)
    packet = json.loads((out/"result.json").read_bytes())
    check(packet["status"]=="completed" and packet["station_summary"]==summary and
          all(packet.get(k)==v for k,v in names.items()),"补值或文件映射错误")
    (out/names["labels_check"]).write_bytes(b"{}")
    run("flight_io.py","--input",src,"--work",work,"--output",out,"--finalize-values",values,code=2)


def main():
    root = Path(tempfile.gettempdir()) / f"air_{secrets.token_hex(6)}"
    root.mkdir(parents=True,exist_ok=True)
    try:
        for probe in (local,translation,unrelated,stretched,formula,nested):
            probe(root/probe.__name__)
    finally:
        shutil.rmtree(root,ignore_errors=True)
    print("FAULT PROBES: 6/6 passed")


if __name__=="__main__":
    main()
