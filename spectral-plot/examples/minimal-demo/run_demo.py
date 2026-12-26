import sys; sys.dont_write_bytecode = True
import json, secrets, shutil, subprocess, tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
skill = here.parents[1]
base = Path(tempfile.gettempdir()) / f"ridge_{secrets.token_hex(6)}"
base.mkdir(parents=True, exist_ok=True)
try:
    inp,work,out = [base/v for v in ("input","work","output")]
    inp.mkdir()
    for filename in ("case.json","ridge_flux.csv"):
        shutil.copyfile(here/filename,inp/filename)
    def run(script,*args):
        result = subprocess.run([sys.executable,"-B",script,*args],capture_output=True)
        if result.returncode or b"Warning:" in result.stderr:
            raise RuntimeError(result.stderr.decode("utf-8","replace"))
    cmd = skill/"scripts"/"trace_palette.py"
    run(cmd,"wind-rose","--input",inp,"--work",work)
    run(cmd,"--auto","--input",inp,"--work",work,"--output",out)
    run(out/"sky_return.py","--skill-dir",skill,"--input",inp,"--work",base/"again","--output",base/"replay")
    packet = json.loads((out/"result.json").read_bytes())
    assert packet["status"]=="completed" and packet["N"]==10
    test = packet["soundings"][0]["front"]
    assert test["p"]<.05 and b'A-front0' in (out/packet["svg"]).read_bytes()
    for name in ("sky_proof.md","radiance_rows.csv",packet["caption"]):
        assert (base/"replay"/name).read_bytes()==(out/name).read_bytes()
    print(f"2 panels | n={test['n']} | {test['method']} p={test['p']:.6g} | replay verified")
finally:
    shutil.rmtree(base, ignore_errors=True)
