import sys; sys.dont_write_bytecode = True
import json, shutil, subprocess
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from flight_io import air_space

here = Path(__file__).resolve().parent
skill = here.parents[1]
with air_space() as folder:
    base = Path(folder)
    inbox,work,out = [base/n for n in ("input","work","output")]
    inbox.mkdir()
    for name in ("station_dew.csv","case.json"):
        shutil.copyfile(here/name,inbox/name)
    def run(entry,*args):
        subprocess.run([sys.executable,"-B",entry,*args],check=True,stdout=subprocess.PIPE)
    cmd = skill/"scripts/decimal_sieve.py"
    run(cmd,"sounding","--input",inbox,"--work",work)
    run(cmd,"--auto","--input",inbox,"--work",work,"--output",out)
    run(out/"dew_return.py","--skill-dir",skill,"--input",inbox,"--work",base/"new-w","--output",base/"new-o")
    packet = json.loads((out/"result.json").read_bytes())
    assert packet["status"]=="completed" and packet["counts"]==dict(kept=3,held=4,duplicate=1,conflict=2)
    for name in ("cleaned.csv","decisions.json","air_parcels.csv","sensor_marks.csv","conflicts.csv","dew_log.md",
                 "missing.csv","invalid_numeric.csv","duplicates.csv","outliers.csv"):
        assert (out/name).read_bytes()==(base/"new-o"/name).read_bytes()
    print("PASS | Dewpoint verified | 10 rows = 3 kept + 4 held + 1 duplicate + 2 conflicting | replay matched")
