import sys; sys.dont_write_bytecode = True
import json, shutil, subprocess
from pathlib import Path

SOURCE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 440 210" width="440" height="210">
  <defs>
    <marker id="tip" orient="auto" refX="5" refY="3" markerWidth="6" markerHeight="6">
      <path d="M0 0L6 3L0 6Z" fill="#223344"/>
    </marker>
  </defs>
  <rect width="440" height="210" fill="white"/>
  <path d="M40 40V170H400" fill="none" stroke="#223344" marker-end="url(#tip)"/>
  <path d="M48 158 Q130 90 205 128 T380 62" fill="none" stroke="#057d9b" stroke-width="3"/>
  <g font-size="16" fill="#172d40" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif">
    <text id="gas" x="52" y="36">O<tspan font-weight="bold">zone</tspan></text>
    <text id="temp" x="260" y="34">298 K</text>
    <text id="axis" x="220" y="190" text-anchor="middle">Time</text>
  </g>
</svg>
"""

here = Path(__file__).resolve().parent
scripts = here.parents[1]/"scripts"
sys.path.insert(0,str(scripts))
from flight_io import air_space
with air_space() as root:
    inbox,work,out = [Path(root)/n for n in ("input","work","output")]
    inbox.mkdir()
    (inbox/"source.svg").write_bytes(SOURCE_SVG.encode("utf-8"))
    for name in ("terms.csv","case.json"):
        shutil.copyfile(here/name,inbox/name)
    options = ["--input",inbox,"--work",work,"--output",out]
    for script,args in (("label_budget.py",["inspect"]),("reading_gate.py",["--auto"]),("flight_io.py",[])):
        subprocess.run([sys.executable,"-B",scripts/script,*args,*options],check=True,stdout=subprocess.PIPE)
    report = json.loads((work/"inspect_report.json").read_bytes())
    receipt = json.loads((work/"result.json").read_bytes())
    assert report["recommended_channel"]=="V" and receipt["status"]=="completed"
    assert {f.name for f in out.iterdir()}=={"field.svg","checks.json"}
    svg = (out/"field.svg").read_bytes()
    assert ("臭氧".encode() in svg and "时间".encode() in svg and svg.count(b'dy="1.2em"')==2)
    assert all(line in svg for line in (inbox/"source.svg").read_bytes().splitlines() if b"<path" in line)
    assert len(json.loads((out/"checks.json").read_bytes())["label_checks"])==2
    print("V completed | field.svg + checks.json | 2 bilingual labels | verified paths")
