import sys; sys.dont_write_bytecode = True
import json
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flight_io
import trace_palette as tp
from print_probe import scrutinize


def check(ok, why):
    if not ok:
        raise AssertionError(why)


def cli(script, *args, code=0):
    path = Path(flight_io.__file__).parent / script
    result = subprocess.run([sys.executable, "-B", path, *args], capture_output=True, timeout=60)
    if result.returncode != code:
        raise AssertionError((script, result.returncode, result.stderr.decode("utf-8", "replace")))


def probe_discovery():
    with flight_io.air_space() as root:
        src, work, out = root / "empty", root / "work", root / "output"
        src.mkdir()
        for missing in (True, False):
            if not missing:
                (src / "case.json").write_bytes(b'{"case_id":"empty-spectra"}')
            before = flight_io.sources(src)
            cli("trace_palette.py", "digest", "--input", src, "--work", work, "--output", out)
            check(
                not out.exists()
                and before == flight_io.sources(src)
                and (work / "digest.md").stat().st_size > 0
                and isinstance(flight_io.load_json(work / "plan.starter.json"), dict),
                "缺原件时触碰交付区、改写原件或漏写草稿",
            )


def probe_figure_tamper():
    with flight_io.air_space() as root:
        src, work, out = root / "input", root / "work", root / "output"
        src.mkdir()
        work.mkdir()
        (src / "case.json").write_bytes(json.dumps({"case_id": "SP-01"}, allow_nan=False).encode())
        (src / "obs.csv").write_bytes(b"site,pm25\nA,10\nA,12\nA,14\nB,20\nB,22\nB,24\n")
        plan = work / "ink.json"
        plan.write_bytes(json.dumps({
            "dataset": "obs.csv", "abscissa": "site", "ordinate": "pm25",
            "xunit": "station", "yunit": "ug/m3", "view": "compare", "whisker": "SD",
        }, allow_nan=False).encode())
        check(tp.publish(plan, src, out) == 0, "基线科研图未通过发布")
        cap = out / "legend.txt"
        orig_cap = cap.read_bytes()
        cap.write_bytes(orig_cap.replace(b"N=6 total", b"N=9 total"))
        try:
            scrutinize(plan, src, out)
        except ValueError:
            pass
        else:
            raise AssertionError("图注样本量篡改未被拦截")
        finally:
            cap.write_bytes(orig_cap)
        csv_path = out / "radiance_rows.csv"
        orig_csv = csv_path.read_bytes()
        csv_path.write_bytes(orig_csv + b"\nFAKE,0,0\n")
        try:
            scrutinize(plan, src, out)
        except ValueError:
            pass
        else:
            raise AssertionError("明细数据表篡改未被拦截")
        finally:
            csv_path.write_bytes(orig_csv)
        svg_path = out / "profile.svg"
        orig_svg = svg_path.read_bytes()
        svg_path.write_bytes(orig_svg.replace(b"A (N=3)", b"A (N=9)"))
        try:
            scrutinize(plan, src, out)
        except ValueError:
            pass
        else:
            raise AssertionError("SVG 分组标签篡改未被拦截")
        finally:
            svg_path.write_bytes(orig_svg)
        scrutinize(plan, src, out)


def probe_contract():
    with flight_io.air_space() as root:
        src, work, out = root / "input", root / "work", root / "output"
        src.mkdir()
        work.mkdir()
        contract = {
            "allowed_files": [],
            "required": ["figure_png", "station_note"],
            "properties": {
                "figure_png": {"type": "path", "value": "chart.png"},
                "station_note": {"type": "string", "minLength": 2},
            },
        }
        (src / "case.json").write_bytes(json.dumps({"case_id": "SP-02", "output_contract": contract}, allow_nan=False).encode())
        (src / "task.md").write_bytes(b"Plot pm25 (ug/m3) by site.\n")
        (src / "obs.csv").write_bytes(b"site,pm25\nNorth,10\nNorth,12\nNorth,14\nSouth,20\nSouth,22\nSouth,24\n")
        cli("trace_palette.py", "--auto", "--input", src, "--work", work, "--output", out, code=2)
        first = flight_io.verify_delivery(flight_io.load_json(src / "case.json"), src, out, work)
        check(
            not first["contract_valid"]
            and first["output_contract_check"]["needs_agent_mapping"] == ["station_note"],
            f"未准确定位待补字段: {first.get('output_contract_check')}",
        )
        vals = work / "contract_values.json"
        vals.write_bytes(json.dumps({"station_note": "verified"}, allow_nan=False).encode())
        cli("trace_palette.py", "--input", src, "--work", work, "--output", out, "--finalize-values", vals, code=0)
        done = flight_io.verify_delivery(flight_io.load_json(src / "case.json"), src, out, work)
        check(
            done["status"] == "completed"
            and done["contract_valid"]
            and done["figure_png"] == "chart.png"
            and not done["output_contract_check"]["needs_agent_mapping"],
            "补值后未收口为 completed/contract_valid",
        )
        (out / "chart.png").write_bytes(b"corrupted")
        cli("flight_io.py", "--input", src, "--work", work, "--output", out, code=2)


def main():
    probe_discovery()
    probe_figure_tamper()
    probe_contract()
    print("FAULT PROBES: 6/6 passed")


if __name__ == "__main__":
    main()
