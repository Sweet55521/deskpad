import sys; sys.dont_write_bytecode = True
import json
import shutil
import subprocess
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from flight_io import air_space

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "scripts"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def demo(root, strict):
    source, work, output = (root / name for name in ("input", "work", "output"))
    source.mkdir(parents=True)
    shutil.copyfile(HERE / "demo_flux.csv", source / "demo_flux.csv")
    case = read(HERE / "case.json")
    contract = case["output_contract"]
    if strict:
        contract.update(report_format="key = value", stats_keys=["n_total", "n", "mean", "sd"])
    (source / "case.json").write_bytes(json.dumps(case).encode())
    original = {p.name: p.read_bytes() for p in source.iterdir()}

    def run(script, *args):
        subprocess.run([sys.executable, "-B", SCRIPTS / script, *args], cwd=root,
                       check=True, stdout=subprocess.DEVNULL)

    paths = ("--input", source, "--work", work, "--output", output)
    run("contrast_lab.py", "--auto", *paths)
    run("estimate_replay.py", work / "hypothesis.json", source, output)
    run("flight_io.py", *paths)
    check(original == {p.name: p.read_bytes() for p in source.iterdir()}, "input changed")
    check(set(contract["allowed_files"]) == {p.name for p in output.iterdir()}, "unexpected files")
    receipt = read(work / "result.json")
    check(receipt["status"] == "completed", receipt["uncertainty"])
    check(read(work / "hypothesis.json")["factor"] == "class", "integer grouping")
    check(receipt["raw_audit"]["inventory"]["class"]["integer_factor"], "group type")
    counts = [receipt["duplicate_sensitivity"][k]["n"] for k in ("retain", "drop_exact")]
    check(counts == [19, 18], "duplicate sensitivity")
    groups = receipt["grouping"]
    check([groups[k]["n"] for k in ("1", "2", "3")] == [7, 6, 6], "group sizes")
    books = {k: read(work / name) for k, name in receipt["ledgers"].items()}
    check(books["missing"] == [[20, "20", ["ozone_flux"]]], "missing value")
    check(books["invalid_numeric"] == [[21, "21", "ozone_flux", "fault"]], "invalid text")
    check(books["duplicates"] == [[7, "7", 2]], "exact duplicate")
    check(len(books["outliers"]) == 1 and books["outliers"][0][:4] == [19, "19", "ozone_flux", 65.0]
          and set(books["outliers"][0][-1]) == {"tukey", "modified_z"}, "outlier tests")
    stats = read(output / "stats.json")
    report = (output / "report.md").read_text(encoding="utf-8")
    check((stats["n_total"], stats["n"]) == (21, 19), "sample flow")
    if strict:
        check(list(stats) == contract["stats_keys"], "strict keys")
        check(report == "".join(f"{k} = {v}\n" for k, v in stats.items()), "strict report")
    else:
        check("|" in report and "95%" in report and "{" not in report, "scientific report")
    print(f"PASS | {root.name}: completed, retain={counts[0]}, drop_exact={counts[1]}, "
          f"groups={len(groups)}, primary={receipt['estimates']['primary']}")


if __name__ == "__main__":
    with air_space() as tmp:
        for mode in ("science", "strict"):
            demo(Path(tmp) / mode, mode == "strict")
