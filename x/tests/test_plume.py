import sys; sys.dont_write_bytecode = True
import csv
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing, redirect_stderr
from pathlib import Path

CODE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(CODE))
import contrast_lab as lab
import estimate_replay as replay


class Plume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.recipe, self.src, self.dst = base/"hypothesis.json", base/"input", base/"output"
        self.src.mkdir()
        self.case = {"case_id": "pm-stations", "output_contract": {"required_fields": ["signal", "unit"]}}
        self.cfg = dict(dataset="wind.csv", measure="pm", unit="ug/m3", id="site", route="welch",
                        bind={"signal": "estimates"})
        self.values = [[8, 9, 10, 11, 9, 10, 93], [10, 11, 13, 12, 12, 13, 11], [16, 16, 13, 15, 14, 17, 15]]
        self.station_rows = [(f"{j}{k:02d}", j, v) for j, grp in enumerate(self.values, 1) for k, v in enumerate(grp)]
        self.table(["site", "class", "pm"], [*self.station_rows, ("500", 1, "")])

    def table(self, head, rows):
        with (self.src / self.cfg["dataset"]).open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([head, *rows])

    def compute(self, code=0):
        self.recipe.write_bytes(json.dumps(self.cfg).encode())
        (self.src / "case.json").write_bytes(json.dumps(self.case).encode())
        with redirect_stderr(io.StringIO()):
            status = lab.execute(self.recipe, self.src, self.dst)
        result = lab.decode(self.dst / "result.json")
        self.assertEqual(status, code, result["uncertainty"])
        self.assertEqual(self.case["case_id"], result["case_id"])
        return result

    def corrupt(self, result, warning):
        result["signal"] = result["estimates"]
        lab.checkpoint(self.dst, result)
        with self.assertRaisesRegex(ValueError, warning):
            replay.reconcile(self.recipe, self.src, self.dst)

    def test_group_selection_holm_and_robustness(self):
        result = self.compute()
        self.assertTrue(result["raw_audit"]["inventory"]["class"]["integer_factor"])
        self.assertEqual(result["cohort"]["omitted"], ["500"])
        block = result["estimates"]
        self.assertEqual(block["beyond_iqr"], ["106"])
        self.assertEqual(block["refit"]["descriptive"]["1"]["n"], 6)
        self.assertEqual(block["full"]["diagnostics"]["welch_F"][1], 2)
        self.assertEqual(len(block["full"]["contrasts"]), 3)
        for row in block["full"]["contrasts"]:
            for track in ("welch", "rank"):
                self.assertLessEqual(row[track]["p"], row[track]["holm"])
        block["full"]["contrasts"][0]["hedges_g"] += .05
        self.corrupt(result, "Hedges")

    def test_trace_direct_reject_extra_numbers(self):
        stats, report = self.src/"stats.json", self.src/"report.md"
        stats.write_bytes(b'{"pm_mean": 12.5, "n": 4, "p_value": 0.001}')
        clean = "pm_mean = 12.5\nn = 4\np_value = 1e-3\n"
        report.write_bytes(clean.encode())
        self.assertTrue(replay.check_report_trace(report,stats))
        for bad in (clean+"共 4 条样本。\n", clean+"unlisted = 2\n", clean+"n = 4\n", clean.replace("12.5","12.50%"),
                    clean.replace("12.5","12.51"),clean.replace("n = 4\n",""),clean+"\n"):
            with self.subTest(text=bad):
                report.write_bytes(bad.encode())
                with self.assertRaises(ValueError):
                    lab.check_report_trace(report,stats)

    def test_contract_forces_exact_report_even_if_task_requests_table(self):
        self.case["output_contract"].update(required_files=["report.md","stats.json"],
             report_format="strict key = value",stats_keys=["n","mean","sd","n_missing"])
        (self.src/"task.md").write_bytes("制作自然语言统计总表和百分比。".encode())
        result = self.compute()
        stats = lab.decode(self.dst/"stats.json")
        self.assertEqual(list(stats),["n","mean","sd","n_missing"])
        self.assertEqual(stats["n"],21)
        self.assertEqual(stats["n_missing"],1)
        self.assertEqual((self.dst/"report.md").read_text(encoding="utf-8"),"".join(f"{k} = {v}\n" for k,v in stats.items()))
        self.assertFalse((self.dst/"findings.md").exists())
        self.assertEqual(result["report"],"report.md")
        replay.reconcile(self.recipe,self.src,self.dst)

    def test_auto_only_contract_files_and_no_plan(self):
        self.case["output_contract"] = dict(required_fields=["case_id","all_present"],stats_keys=["n","mean","median"],
            required_files=["stats.json","report.md"],allowed_files=["stats.json","report.md","result.json"])
        (self.src/"case.json").write_bytes(json.dumps(self.case).encode())
        (self.src/"task.md").write_bytes("从 wind.csv 统计 pm（ug/m3），按 class 分组，report.md 逐行 key = value，禁止未溯源数字。".encode())
        run = subprocess.run([sys.executable,"-B",CODE/"contrast_lab.py","--auto","--input",self.src,
                              "--work",self.recipe.parent/"work","--output",self.dst],capture_output=True)
        self.assertEqual(run.returncode,0,(run.stderr,lab.decode(self.dst/"result.json")))
        self.assertEqual({f.name for f in self.dst.iterdir()},{"report.md","stats.json","result.json"})
        self.assertTrue(lab.check_report_trace(self.dst/"report.md",self.dst/"stats.json"))
        self.assertEqual(lab.decode(self.dst/"stats.json")["n"],21)
        replay.reconcile(self.recipe.parent/"work"/"hypothesis.json",self.src,self.dst)

    def test_task_only_strict_keys_and_boolean_file_descriptor(self):
        (self.src/"task.md").write_bytes("report.md 严格使用 key = value。stats.json 键名为 n_total、n、mean、sd。".encode())
        self.case["output_contract"] = {"required":["signal"],"files":[{"path":"stats.json","required":True},
                                                                     {"path":"report.md","required":True}]}
        self.compute()
        actual = lab.decode(self.dst/"stats.json")
        self.assertEqual(list(actual),["n_total","n","mean","sd"])
        self.assertEqual(actual["n_total"],22)
        self.assertEqual(actual["n"],21)
        self.assertTrue(lab.check_report_trace(self.dst/"report.md",self.dst/"stats.json"))

    def test_prespecified_rank_sqlite_is_read_only(self):
        db = self.src / "boundary.db"
        with closing(sqlite3.connect(db)) as c:
            c.execute('create table station(site text, class int, pm real)')
            c.executemany('insert into station values(?,?,?)', self.station_rows)
            c.commit()
        before = lab.fingerprint(db)
        self.cfg.update(dataset=db.name, db_table="station", route="rank", sequence=[3, 2, 1])
        record = self.compute()
        self.assertEqual(record["route"], "rank")
        self.assertEqual(lab.fingerprint(db), before)
        self.assertEqual(record["raw_audit"]["hash_before"], before)
        contrast = record["estimates"]["full"]["contrasts"][0]
        self.assertEqual(contrast["order"], ["3", "2"])
        contrast["rank"]["holm"] = .991
        self.corrupt(record, "Holm")

    def test_fisher_and_sparse_table(self):
        self.cfg.update(route="fisher", factor="kind", event="high", measure="ozone", unit="event")
        for hits in (1, 0):
            self.table(["site", "kind", "ozone"],
                       [(f"{i:03d}", 1 if i < 10 else 2, "high" if i < hits or 10 <= i < 17 else "low")
                        for i in range(20)])
            result = self.compute()
            eff = result["estimates"]
            self.assertAlmostEqual(eff["RD"], (hits-7)/10)
            self.assertAlmostEqual(eff["OR"], hits*3/((10-hits)*7))
            self.assertEqual(eff["ci_offset"], 0 if hits else .5)
            self.assertLess(eff["fisher_p"], .05)
        eff["counts"][0][1] += 1
        self.corrupt(result, "列联表")

    def test_mixed_integer_forms_and_padded_groups(self):
        self.table(["site", "class", "pm"], [(f"{i:03d}", v, i+3) for i, v in enumerate(
            ["1", "1.0", 1, "1.00", "2.00", "2", "2.0", 2])])
        data = self.compute()
        self.assertEqual(data["cohort"]["sequence"], ["1", "2"])
        self.assertEqual(data["raw_audit"]["inventory"]["class"]["levels"], 2)
        self.assertEqual(len(data["estimates"]["full"]["contrasts"]), 1)
        self.table(["site", "class", "pm"], [(f"{i:03d}", v, i+3) for i, v in enumerate(
            ["001", "001.0", "001", "1.00", "1", "1.0"])])
        self.assertEqual(self.compute()["cohort"]["sequence"], ["001", "1"])

    def test_sqlite_real_factor_missing_and_id(self):
        db = self.src / "gas.sqlite"
        with closing(sqlite3.connect(db)) as c:
            c.execute("create table monitor(site text, class real, pm real)")
            c.executemany("insert into monitor values(?,?,?)",
                          [(f"{i:03d}", 1 if i < 3 else 2, i+1) for i in range(6)]+[("008", 2, -999)])
            c.commit()
        self.cfg.update(dataset=db.name, db_table="monitor", sequence=[1, 2], missing_codes=["-999", 8])
        rec = self.compute()
        self.assertEqual(rec["cohort"]["omitted"], ["008"])
        self.assertEqual(rec["cohort"]["n"], 6)
        self.assertEqual(rec["cohort"]["sequence"], ["1", "2"])
        self.assertAlmostEqual(rec["estimates"]["full"]["contrasts"][0]["gap"], -3)

    def test_fisher_real_event_encoding(self):
        self.cfg.update(route="fisher", factor="kind", event=1, measure="ozone", unit="event", sequence=[1,2])
        self.table(["site", "kind", "ozone"], [(i, 1.0 if i < 4 else 2.0, event)
                   for i, event in enumerate([1, "1.0", 0, "0.0", 0, 1, 0, 0])])
        data = self.compute()["estimates"]
        self.assertEqual(data["counts"], [[2, 2], [1, 3]])
        self.assertEqual(data["OR"], 3.0)

    def test_hc3_reset_and_deleted_influence(self):
        self.cfg.update(route="ols", predictors=["temp", "rh"], measure="flux", unit="nmol/m2/s")
        readings = [(str(i).zfill(3), 270+i, 50+(i*3)%11, 2*i+.1*(i%3) + (20 if i == 23 else 0))
                    for i in range(24)]
        self.table(["site", "temp", "rh", "flux"], readings)
        result = self.compute()
        fit = result["estimates"]
        self.assertIn("023", fit["high_cook"])
        self.assertLess(fit["refit"]["n"], fit["full"]["n"])
        self.assertAlmostEqual(fit["refit"]["beta"][1], 2, delta=.05)
        self.assertEqual(fit["full"]["reset2"][2], 20)
        self.assertTrue(all(s > 0 for s in fit["full"]["HC3"]))
        fit["full"]["HC3"][1] *= 1.1
        self.corrupt(result, "HC3")

    def test_two_groups_known_effect(self):
        self.table(["site", "class", "pm"], [(i, 1 if i < 3 else 2, i+1) for i in range(6)])
        result = self.compute()
        row = result["estimates"]["full"]["contrasts"][0]
        self.assertAlmostEqual(row["gap"], -3)
        self.assertAlmostEqual(row["hedges_g"], -2.4)
        self.assertAlmostEqual(row["welch"]["df"], 4)
        self.assertAlmostEqual(row["rank"]["superiority"], 0)
        self.assertEqual(result["estimates"]["refit"], {"same_cohort": True})

    def test_reject_duplicate_and_unknown_design(self):
        self.table(["site", "class", "pm"], [*self.station_rows, self.station_rows[0]])
        result = self.compute(2)
        self.assertEqual(result["status"], "partial")
        self.assertIn("signal", result)
        self.assertIn("重复", result["uncertainty"][0])
        self.cfg.update(route="pick_lowest")
        self.assertEqual(self.compute(2)["status"], "partial")

    def test_collinearity_and_nonfinite(self):
        self.cfg.update(route="ols", predictors=["height", "alt"])
        self.table(["site", "height", "alt", "pm"], [(i, i, i*2, i%3) for i in range(8)])
        self.assertIn("秩亏", self.compute(2)["uncertainty"][0])
        self.table(["site", "height", "alt", "pm"], [(i, i, i%2, "NaN") for i in range(8)])
        self.assertIn("非有限", self.compute(2)["uncertainty"][0])

    def test_help_under_minimal_python(self):
        for script in CODE.glob("*.py"):
            run = subprocess.run([sys.executable, "-S", "-B", str(script), "--help"], capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_utf16_route_ledgers_and_report(self):
        self.cfg.update(route="diagnose", measure="细颗粒物·质量", factor="站型 编码")
        data = (self.src/"wind.csv").read_text(encoding="utf-8")
        (self.src/"wind.csv").write_bytes(data.replace("class,pm", "站型 编码,细颗粒物·质量").encode("utf-16"))
        self.case["output_contract"]["required_files"] = [{"path": "/app/output/findings.md"}, "missing.json", "duplicates.json",
                                                         "outliers.json", "unmatched.json"]
        record = self.compute()
        self.assertTrue(record["all_present"])
        self.assertEqual(record["estimates"]["primary"], "rank")
        self.assertEqual(lab.decode(self.dst/"missing.json"), [[22, "500", ["细颗粒物·质量"]]])
        self.assertEqual(lab.decode(self.dst/"outliers.json")[0][1], "106")
        path = self.dst/"findings.md"
        report = path.read_text(encoding="utf-8")
        self.assertIn("均值差", report)
        self.assertNotIn("{'", report)
        path.write_bytes(report.replace("21 个观测", "210 个观测").encode())
        with self.assertRaises(ValueError):
            replay.reconcile(self.recipe, self.src, self.dst)

    def test_zero_variance_no_fake_ci(self):
        self.table(["site", "class", "pm"], [(i, 1 if i < 4 else 2, 0) for i in range(8)])
        data = self.compute(2)
        self.assertEqual(data["grouping"]["1"]["sd"], 0)
        self.assertIn("零方差", data["estimates"]["undefined"])
        self.assertNotIn("contrasts", data["estimates"])
        self.assertIn("零方差", (self.dst/"findings.md").read_text(encoding="utf-8"))
        replay.reconcile(self.recipe, self.src, self.dst)

    def test_duplicate_unmatched_evidence(self):
        self.cfg.update(factor="class", sequence=[1, 2])
        self.table(["site", "class", "pm"], [*self.station_rows, self.station_rows[0]])
        self.compute(2)
        self.assertEqual(lab.decode(self.dst/"duplicates.json"), [[22, "100", 1]])
        self.assertEqual(len(lab.decode(self.dst/"unmatched.json")), 7)

    def test_stdlib_fallback_and_wal(self):
        self.recipe.write_bytes(json.dumps(self.cfg).encode("utf-16"))
        (self.src/"case.json").write_bytes(json.dumps(self.case).encode("utf-16"))
        args = [sys.executable, "-B", "-S", CODE/"contrast_lab.py", self.recipe, self.src, self.dst]
        run = subprocess.run(args, capture_output=True)
        self.assertEqual(run.returncode, 2)
        data = lab.decode(self.dst/"result.json")
        self.assertEqual(data["grouping"]["1"]["n"], 7)
        self.assertIn("SciPy", data["estimates"]["undefined"])
        self.cfg.update(dataset="station.db", db_table="measurements")
        with closing(sqlite3.connect(self.src/"station.db")) as db:
            db.execute("create table measurements(site text, class real, pm real)")
        (self.src/"station.db-wal").write_bytes(b"pending")
        self.assertIn("WAL", self.compute(2)["uncertainty"][0])


if __name__ == "__main__":
    unittest.main()
