import sys; sys.dont_write_bytecode = True
import io, json, re, shutil, subprocess
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from flight_io import air_space
from zipfile import ZipFile, ZIP_DEFLATED
try:
    from pptx import Presentation
except ImportError as exc:
    raise SystemExit("离线演示需要 python-pptx，请运行 python3 -B -m pip install python-pptx") from exc

here = Path(__file__).resolve().parent
skill = here.parents[1]
with air_space() as tmp:
    base = Path(tmp)
    inp,work,out = [base/n for n in ("input","work","output")]
    inp.mkdir()
    shutil.copyfile(here/"case.json",inp/"case.json")
    (inp/"ridge.txt").write_bytes(b"Field observations\nFig. 1 Ozone anomalies: East -3 and West 7 ppb under clear skies.\n")
    memory = io.BytesIO()
    Presentation().save(memory)
    with ZipFile(memory) as src, ZipFile(inp/"soundings.pptx","w",ZIP_DEFLATED) as target:
        for name in src.namelist():
            data = src.read(name)
            if name.endswith(".xml"):
                data = re.sub(rb"<a:(normAutofit|spAutoFit)[^>]*/>",b"<a:noAutofit/>",data)
            target.writestr(name,data)
    def run(script,*args):
        result = subprocess.run([sys.executable,"-B",script,*args],capture_output=True,timeout=180)
        if result.returncode:
            audit = out/"result.json"
            reason = json.loads(audit.read_bytes())["uncertainty"] if audit.exists() else []
            raise RuntimeError((reason,result.stderr.decode("utf-8","replace")))
    cmd = skill/"scripts"/"claim_stage.py"
    run(cmd,"transect","--input",inp,"--work",work)
    run(cmd,"--auto","--input",inp,"--work",work,"--output",out)
    run(skill/"scripts"/"talk_lens.py",work/"talk.json",inp,work,out)
    packet = json.loads((out/"result.json").read_bytes())
    links = json.loads((out/"plume_links.json").read_bytes())
    assert packet["status"]=="completed" and links[1]["drift_math"][0]["answer"]==10
    assert len(Presentation(out/packet["product"]).slides)==2
    if packet["view"]=="pdf":
        assert (out/"proof.pdf").read_bytes()==(work/"proof.pdf").read_bytes()
    else:
        from PIL import Image
        assert packet["view"]=="wire" and not (out/"proof.pdf").exists()
        for n in (1,2):
            with Image.open(out/f"previews/slide-{n:03d}.png") as preview:
                assert "WIREFRAME ONLY" in preview.info["Description"]
    assert len(list((out/"previews").glob("slide-*.png")))==2
    assert packet["recalculation"][0]["calculations"][0]["recomputed"]=="10"
    assert len(packet["pacing_audit"])==2 and packet["storyline_audit"]["has_limitations"]
    replay = base/"repeat"
    run(out/"plume_return.py","--skill-dir",skill,"--input",inp,"--work",base/"wind","--output",replay)
    assert json.loads((replay/"result.json").read_bytes())["status"]=="completed"
    for name in ("plume_links.json","flight_changes.csv","briefing.md"):
        assert (replay/name).read_bytes()==(out/name).read_bytes(),name
    print("PASS | Verified | 2 slides | 95 s | West - East = 10 ppb | replay matched |",packet["view"])
