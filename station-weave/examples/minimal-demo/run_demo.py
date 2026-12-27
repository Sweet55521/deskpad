import sys; sys.dont_write_bytecode = True
import csv, json, shutil, sqlite3, subprocess
from contextlib import closing
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from flight_io import air_space

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def run(script, *args):
    subprocess.run([sys.executable,"-B",script,*args],check=True,cwd=script.parent,stdout=subprocess.PIPE)


def main():
    with air_space() as tmp:
        base = Path(tmp)
        inbox,work,out = [base/n for n in ("input","work","output")]
        inbox.mkdir()
        for name in ("case.json","demo_stations.csv"):
            shutil.copyfile(HERE/name,inbox/name)
        with (inbox/"demo_stations.csv").open(encoding="utf-8",newline="") as source:
            rows = list(csv.DictReader(source))
        with closing(sqlite3.connect(inbox/"mirror.sqlite")) as db:
            db.execute("CREATE TABLE readings(site TEXT, pm REAL)")
            db.executemany("INSERT INTO readings VALUES (?,?)",[(r["site"],r["pm"]) for r in reversed(rows)])
            db.commit()
        run(ROOT/"scripts/sample_weaver.py","--auto","--input",inbox,"--work",work,"--output",out)
        run(ROOT/"scripts/ledger_echo.py",work/"weave.json",inbox,out)
        receipt = json.loads((out/"result.json").read_bytes())
        audit = receipt["station_census"]
        assert receipt["status"]=="completed" and audit["many_to_many"]==["002"]
        assert (audit["raw_join_rows"],audit["eligible_keys"])==(14,9)
        assert receipt["metrics"]["screened_n"]==8 and not receipt["mirrors"][0]["different"]
        estimate = receipt["soundings"][0]["wind_estimate"]
        assert abs(estimate["gap"]-5.7)<1e-9 and 0<estimate["probability"]<1
        print("Welch gap",estimate["gap"],"p",estimate["probability"],"CI",*estimate["interval"])
        second = base/"again"
        run(out/"reflight_stations.py","--skill-dir",ROOT,"--input",inbox,"--work",base/"replay","--output",second)
        for name in ("members.csv","ledger.csv","exclusions.json","stats.json","report.md","tracks.svg","network_climatology.svg","airmass_soundings.json","station_passage.csv",
                     "missing.csv","invalid_numeric.csv","duplicates.csv","outliers.csv"):
            assert (out/name).read_bytes()==(second/name).read_bytes(),name
        print("PASS | completed | 14 raw join rows | 9 eligible keys | 8 screened | 13 artifacts reproduced")


if __name__=="__main__":
    main()
