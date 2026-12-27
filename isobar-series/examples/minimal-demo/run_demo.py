import sys; sys.dont_write_bytecode = True
import json, shutil, subprocess
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from flight_io import air_space
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCENE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 205">
  <style>:root {--ocean:hsl(207,50%,45%)} .deck {stroke:var(--ocean);stroke-width:5}</style>
  <defs><marker id="flow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
    <path d="M0 0 L7 4 L0 8 Z" fill="#233"/>
  </marker></defs>
  <text x="22" y="35" font-size="26">Basin wind</text>
  <g><rect class="deck" x="20" y="70" width="174" height="65" rx="3"/>
     <text x="58" y="109">West tower</text></g>
  <path d="M194 102 H267" stroke="navy" fill="none" marker-end="url(#flow)"/>
  <g><rect x="267" y="70" width="174" height="65" rx="12"/>
     <text x="287" y="109">Fo<tspan font-size="12">g</tspan> station</text></g>
</svg>"""
VANE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
  <path d="M12 2V22 M3 7H21" stroke="navy" stroke-width="3"/>
  <circle cx="5" cy="7" r="4" fill="orange"/>
</svg>"""


def main():
    with air_space() as folder:
        base = Path(folder)
        raw,work,out = (base/name for name in ("input","work","output"))
        raw.mkdir()
        for name in ("case.json","terms.csv","assets_map.json"):
            shutil.copyfile(HERE/name,raw/name)
        for name,title in (("basin.svg","Basin wind"),("ridge.svg","Hill wind")):
            (raw/name).write_bytes(SCENE.replace("Basin wind",title).encode())
        (raw/"vane.svg").write_bytes(VANE.encode())
        def run(script,*args):
            result = subprocess.run([sys.executable,"-B",script,*args],capture_output=True)
            if result.returncode:
                raise RuntimeError(str(result.stderr or result.stdout or (out/"result.json").read_bytes()))
        for program in ("vector_dye.py","motif_guard.py"):
            run(ROOT/"scripts"/program,"--auto","--input",raw,"--work",work,"--output",out)
        data = json.loads((out/"result.json").read_bytes())
        assert data["status"]=="completed" and data["beacon_totals"][0]["observed"]==3
        assert set(data["panels"])=={"basin.svg","ridge.svg","shore.svg"}
        assert not list(out.rglob("*.png"))
        for name in data["panels"]:
            chart = ET.parse(out/name)
            assert "Mist station" in "".join(chart.getroot().itertext())
            assert len(chart.findall(".//{*}use"))==1
        run(out/"rewind_isobars.py","--skill-dir",ROOT,"--input",raw,
            "--work",base/"rewind-work","--output",base/"rewind-output")
        for name in data["panels"]:
            assert (out/name).read_bytes()==(base/"rewind-output"/name).read_bytes()
        print("PASS | completed | 2 existing + 1 new | 3 vane instances | byte-identical replay |",
              data["panels"]["shore.svg"]["render"]["engine"])


if __name__=="__main__":
    main()
