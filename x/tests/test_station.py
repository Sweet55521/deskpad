import sys; sys.dont_write_bytecode = True
import json, sqlite3, subprocess, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sample_weaver as engine
from ledger_echo import check_report_trace, reconcile


class StationTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        self.src, self.dest, self.path = root / "observations", root / "result", root / "weave.json"
        self.src.mkdir()
        self.args = (self.path, self.src, self.dest)
        self.case = {"case_id": "气溶胶-014", "output_contract": {
            "required": ["case_id", "status", "overall", "figure", "report"],
            "required_files": ["tracks.md", "tracks.svg", "result.json"]}}
        engine.save(self.src / "case.json", self.case)
        (self.src / "task.md").write_bytes("比较各站 PM2.5 浓度。".encode())
        self.values = self.src / "air.csv"
        self.values.write_bytes(b"\xef\xbb\xbfsite,pm,flag\n001,0,A\n002,1,A\n002,1,A\n003,2,A\n"
                                b"004,3,A\n005,50,A\n006,12,B\n007,17,A\n008,ND,A\n,10,B\n")
        self.db = self.src / "sites.sqlite"
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('CREATE TABLE "station data"(id TEXT,zone TEXT,checked TEXT)')
            db.executemany('INSERT INTO "station data" VALUES (?,?,?)',
                           [(f"{k:03}", "coast", "Y" if k != 9 else "N") for k in range(1, 10) if k != 7])
            db.commit()
        self.recipe = {"metric": "PM2.5", "unit": "ug/m3", "layers": [
            {"file": "air.csv", "key": "site", "read": "pm", "qc": {"flag": ["A"]}},
            {"file": "sites.sqlite", "table": "station data", "key": "id", "group": "zone",
             "qc": {"checked": ["Y"]}}], "bind": {"overall": "comparisons.0.full.avg"}}
        engine.save(self.path, self.recipe)

    def test_strict_contract_report_and_private_evidence(self):
        self.case["output_contract"] = {
            "allowed_files":["metrics.json","report.md"],
            "required_files":["metrics.json","report.md"],
            "report_format":"逐行 key = value，禁止未溯源数字",
            "metric_keys":["n_total","n","mean","screened_mean","overall"]}
        engine.save(self.src/"case.json",self.case)
        self.assertTrue(engine.weave(*self.args))
        self.assertEqual({p.name for p in self.dest.iterdir()},{"metrics.json","report.md"})
        report, metrics = self.dest/"report.md",self.dest/"metrics.json"
        self.assertEqual(report.read_bytes(),b"n_total = 10\nn = 5\nmean = 11.2\nscreened_mean = 1.5\noverall = 11.2\n")
        self.assertTrue(engine.check_report_trace(report,metrics))
        self.assertTrue(check_report_trace(report,metrics))
        self.assertTrue(reconcile(*self.args))

    def test_strict_task_cli_and_source_recomputation(self):
        self.case["output_contract"] = {"required_files":["stats.json","report.md","result.json"]}
        engine.save(self.src/"case.json",self.case)
        task = "PM2.5 按站点 QC 联接。report.md 逐行 key = value，禁止未溯源数字。stats.json 键为 n, mean, sd。"
        (self.src/"task.md").write_bytes(task.encode("utf-16"))
        work = self.src.parent/"work"
        run = subprocess.run([sys.executable,"-B","-S",engine.__file__,"--auto","--input",self.src,
                              "--work",work,"--output",self.dest],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        report, stats = self.dest/"report.md",self.dest/"stats.json"
        self.assertTrue(check_report_trace(report,stats))
        values = engine.load(stats)
        self.assertEqual(list(values),["n","mean","sd"])
        self.assertEqual(values["n"],5)
        self.assertEqual(values["mean"],11.2)
        report.write_bytes(report.read_bytes().replace(b"11.2",b"17.2"))
        engine.save(stats,dict(values,mean=17.2))
        self.assertTrue(check_report_trace(report,stats))
        with self.assertRaisesRegex(ValueError,"原表复算"):
            reconcile(work/"weave.json",self.src,self.dest)

    def test_trace_rejects_extras_duplicates_missing_and_drift(self):
        report, stats = self.src.parent/"report.md",self.src.parent/"stats.json"
        engine.save(stats,{"n":5,"mean":11.2})
        valid = "n = 5\nmean = 11.2\n"
        for invalid in (valid+"样本量为 5\n",valid+"95%\n",valid+"| 列 | 5 |\n",
                        valid+"n = 5\n",valid+"\n","n = 5\n",valid.replace("11.2","11.3"),
                        valid.replace("11.2","11.2%"),valid.replace(" = ","=")):
            with self.subTest(report=invalid),self.assertRaises(ValueError):
                report.write_bytes(invalid.encode())
                check_report_trace(report,stats)

    def test_contract_schema_and_unavailable_metric_fail_closed(self):
        spec = {"report_format":"key_value","files":{"stats.json":{"required":["n","unknown"]},"report.md":{}}}
        self.case["output_contract"] = spec
        engine.save(self.src/"case.json",self.case)
        with self.assertRaisesRegex(ValueError,"unknown"):
            engine.weave(*self.args)
        self.assertFalse((self.dest/"report.md").exists())
        self.assertEqual(engine.load(self.dest/"result.json")["status"],"partial")

    def test_sql_join_and_both_tails(self):
        original = self.db.read_bytes()
        self.assertTrue(engine.weave(*self.args))
        self.assertTrue(reconcile(*self.args))
        self.assertEqual(original, self.db.read_bytes())
        result = engine.load(self.dest / "result.json")
        self.assertEqual(result["case_id"], self.case["case_id"])
        self.assertEqual(result["overall"], 11.2)
        self.assertIn("主分析",(self.dest/"tracks.md").read_text(encoding="utf-8"))
        row = result["comparisons"][0]
        self.assertEqual(row["full"]["n"], 5)
        self.assertEqual(row["outside"], ["005"])
        self.assertEqual(row["screened"]["avg"], 1.5)
        self.assertAlmostEqual(row["screened"]["sd"], (5/3)**.5)
        skipped = engine.load(self.dest / "exclusions.json")
        self.assertEqual(skipped, {"rejected": {"006": ["qc:1:flag"], "007": ["absent:2"],
                         "008": ["invalid:1"], "009": ["absent:1", "qc:2:checked"]},
                         "keyless": [[1, 10, ["flag"]]]})

    def test_echo_is_never_stacked(self):
        second = self.src / "second.csv"
        second.write_bytes(self.values.read_bytes())
        self.recipe["layers"].append({"file": second.name, "key": "site", "read": "pm"})
        engine.save(self.path, self.recipe)
        self.assertTrue(engine.weave(*self.args))
        self.assertEqual(engine.load(self.dest / "result.json")["comparisons"][0]["full"]["n"], 5)
        second.write_bytes(second.read_bytes().replace(b"005,50", b"005,60"))
        self.assertFalse(engine.weave(*self.args))
        self.assertIn("mirror", engine.load(self.dest / "exclusions.json")["rejected"]["005"])
        self.assertEqual(engine.load(self.dest / "result.json")["status"], "partial")

    def test_disputed_id_and_nonfinite(self):
        self.values.write_bytes(self.values.read_bytes().replace(b"004,3", b"004,NaN") + b"003,9,A\n")
        self.assertTrue(engine.weave(*self.args))
        excluded = engine.load(self.dest / "exclusions.json")["rejected"]
        self.assertEqual(excluded["003"], ["duplicate:1"])
        self.assertEqual(excluded["004"], ["invalid:1"])
        self.assertEqual(engine.load(self.dest / "result.json")["comparisons"][0]["outside"], [])

    def test_contract_checkpoint_and_input_protection(self):
        self.case["output_contract"]["required"].append("weather_log")
        engine.save(self.src / "case.json", self.case)
        with patch.object(engine, "assemble", side_effect=RuntimeError("传感器文件缺失")):
            with self.assertRaises(RuntimeError):
                engine.weave(*self.args)
        stage = engine.load(self.dest / "result.json")
        self.assertEqual(stage["case_id"], self.case["case_id"])
        self.assertEqual(stage["status"], "partial")
        self.assertIn("weather_log", stage)
        self.assertFalse(engine.weave(*self.args))
        with self.assertRaises(ValueError):
            engine.weave(self.path, self.src, self.src / "bad")

    def test_disk_tampering(self):
        engine.weave(*self.args)
        for file, old, new in [
                ("members.csv", "001,", "1,"), ("tracks.md", "11.2", "11.3"),
                ("result.json", "11.2", "11.3"), ("tracks.svg", "11.2", "11.3"),
                ("tracks.svg", 'cx="300', 'cx="210'), ("exclusions.json", "007", "123")]:
            with self.subTest(file=file, old=old):
                path = self.dest / file
                raw = path.read_bytes()
                self.assertIn(old.encode(), raw)
                path.write_bytes(raw.replace(old.encode(), new.encode()))
                with self.assertRaises(ValueError):
                    reconcile(*self.args)
                path.write_bytes(raw)

    def test_ozone_singleton_strata(self):
        self.values.write_bytes(b"site,flux,zone\n001,-3.50,low\n002,2.12,high\n")
        engine.save(self.path, {"metric": "O3 flux", "unit": "nmol/m2/s",
                    "layers": [{"file": "air.csv", "key": "site", "read": "flux", "group": "zone"}],
                    "bind": {"overall": "comparisons"}})
        self.assertTrue(engine.weave(*self.args))
        stats = engine.load(self.dest / "result.json")["comparisons"]
        self.assertEqual([item["full"]["avg"] for item in stats], [2.12, -3.5])
        self.assertTrue(all(not item["outside"] and item["full"]["sd"] is None for item in stats))

    def test_no_valid_samples(self):
        self.values.write_bytes(b"site,pm,flag\n001,ND,B\n")
        self.assertFalse(engine.weave(*self.args))
        self.assertFalse(reconcile(*self.args))
        result = engine.load(self.dest / "result.json")
        self.assertIsNone(result["overall"])
        self.assertEqual(result["comparisons"], [])

    def test_auto_joined_ledger_and_private_receipt(self):
        case = dict(case_id="pm-auto",output_contract={"files":["joined.csv","ledger.csv"],
                    "allowed_files":["joined.csv","ledger.csv"],"required":["readings","ledger","all_present"]})
        engine.save(self.src/"case.json",case)
        task = "按站号联接两个原表，比较 PM2.5 浓度 ug/m3，仅纳入 QC 合格站。"
        (self.src/"task.md").write_bytes(task.encode("utf-16"))
        work = self.src.parent/"work"
        inferred = engine.infer_plan(case,task,self.src)
        self.assertEqual(inferred["layers"][0]["read"],"pm")
        self.assertEqual(inferred["layers"][1]["group"],"zone")
        cmd = [sys.executable,"-S","-B",engine.__file__,"--auto","--input",self.src,"--work",work,"--output",self.dest]
        run = subprocess.run(cmd,capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual({p.name for p in self.dest.iterdir()},{"joined.csv","ledger.csv"})
        self.assertIn("001,coast,0", (self.dest/"joined.csv").read_text(encoding="utf8"))
        self.assertIn("qc:1:flag", (self.dest/"ledger.csv").read_text(encoding="utf8"))
        self.assertTrue((work/"tracks.svg").exists())
        self.assertTrue(engine.load(work/"result.json")["all_present"])
        checked = subprocess.run([sys.executable,"-S","-B",Path(engine.__file__).with_name("ledger_echo.py"),
                                  work/"weave.json",self.src,self.dest],capture_output=True)
        self.assertEqual(checked.returncode,0,checked.stderr)

    def test_auto_does_not_guess_binary_qc(self):
        self.values.write_bytes(b"site,pm,qc\n001,5,0\n002,3,1\n")
        with self.assertRaisesRegex(ValueError,"QC=1"):
            engine.infer_plan(self.case,"按站点观察 PM2.5",self.src)
        inferred = engine.infer_plan(self.case,"QC=0 表示合格",self.src)
        self.assertEqual(inferred["layers"][0]["qc"],{"qc":["0"]})

    def test_immutable_replay_and_raster_probe(self):
        self.assertTrue(engine.weave(*self.args))
        folder, _ = engine.stamp_run(*self.args, self.recipe)
        stages = sorted(folder.glob("*.json"))
        self.assertEqual(len(stages), 5)
        original = [(s.stat().st_mtime_ns, s.read_bytes()) for s in stages]
        self.assertTrue(engine.weave(*self.args))
        self.assertEqual(original, [(s.stat().st_mtime_ns, s.read_bytes()) for s in stages])
        from ledger_echo import check_render
        img = self.dest / "tracks.svg"
        audit = engine.load(self.dest / "result.json")
        self.assertTrue(audit["rendering"].startswith(("PyMuPDF", "geometry-only")))
        self.assertEqual(sum("sample" in row[-1] for row in audit["row_flow"]), 5)
        self.assertIn([1, 3, "002", ["repeat"]], audit["row_flow"])
        raw = img.read_bytes()
        img.write_bytes(raw.replace(b'y="85"', b'y="47"'))
        with self.assertRaisesRegex(ValueError, "重叠"):
            check_render(img, audit["comparisons"])
        img.write_bytes(raw)
        stages[2].write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "不可变"):
            reconcile(*self.args)
        with self.assertRaisesRegex(ValueError, "不可变"):
            engine.weave(*self.args)
        self.assertEqual(stages[2].read_bytes(), b"{}")
        self.assertTrue(engine.load(self.dest / "result.json")["delivery_audit"]["restored"])

    def test_csv_sql_row_sets_and_many_to_many(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE sensors(site TEXT, pm REAL)")
            db.executemany("INSERT INTO sensors VALUES (?,?)",
                           [("001", 0), ("001", 0), ("002", 5), ("002", 5), ("004", 3)])
            db.commit()
        self.values.write_bytes("站号,读取 值\n001,0\n001,0\n002,4\n003,1\n".encode("utf-16"))
        self.recipe["layers"] = [{"file": self.values.name, "key": "站号", "read": "读取 值"},
                                 {"file": self.db.name, "table": "sensors", "key": "site", "read": "pm"}]
        engine.save(self.path, self.recipe)
        self.assertFalse(engine.weave(*self.args))
        self.assertFalse(reconcile(*self.args))
        data = engine.load(self.dest / "result.json")
        self.assertEqual(data["mirrors"], [{"layer": 2, "absent": ["003"], "extra": ["004"], "different": ["002"]}])
        self.assertEqual(data["comparisons"][0]["full"], {"n": 1, "avg": 0.0, "sd": None})
        self.assertEqual([row[2] for row in data["row_flow"] if "sample" in row[3]], ["001"])

    def test_no_optional_libs_utf16_zero_variance(self):
        self.values.write_bytes("站 号,臭氧/通量\n001,-3\n002,-3\n003,-3\n004,-3\n".encode("utf-16"))
        self.case["output_contract"]["required"].append("all_present")
        engine.save(self.src/"case.json", self.case)
        self.recipe.update(metric="臭氧通量", unit="nmol/m²/s", layers=[
            {"file": self.values.name, "key": "站 号", "read": "臭氧/通量"}])
        self.path.write_bytes(json.dumps(self.recipe, ensure_ascii=False).encode("utf-16"))
        for name in ("sample_weaver.py", "ledger_echo.py"):
            run = subprocess.run([sys.executable, "-S", "-B", Path(engine.__file__).with_name(name), *self.args],
                                 capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
        data = engine.load(self.dest / "result.json")
        self.assertTrue(data["all_present"])
        self.assertIn("geometry-only", data["rendering"])
        self.assertEqual(data["comparisons"][0]["full"]["sd"], 0.0)

    def test_real_sql_sentinel_never_changes_keys(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE plume(site TEXT, pm REAL)")
            db.executemany("INSERT INTO plume VALUES (?, ?)",
                           [("000", 10), ("001", 12), ("002", -999), ("003", 0), ("-999", 11)])
            db.commit()
        self.recipe.update(missing=["-999", "ND", 0], layers=[
            {"file": "sites.sqlite", "table": "plume", "key": "site", "read": "pm"}])
        engine.save(self.path, self.recipe)
        self.assertTrue(engine.weave(*self.args))
        self.assertTrue(reconcile(*self.args))
        result = engine.load(self.dest / "result.json")
        self.assertEqual(result["overall"], 11)
        self.assertEqual(result["comparisons"][0]["full"]["n"], 3)
        self.assertEqual(engine.load(self.dest / "exclusions.json")["rejected"],
                         {"002": ["invalid:1"], "003": ["invalid:1"]})
        self.assertIn("000,", (self.dest / "members.csv").read_text(encoding="utf-8"))
        self.values.write_bytes(b"site,pm\n001,-9.990E2\n002,ND\n003,12\n")
        self.recipe["layers"] = [{"file": self.values.name, "key": "site", "read": "pm"}]
        engine.save(self.path, self.recipe)
        self.assertTrue(engine.weave(*self.args))
        self.assertEqual(engine.load(self.dest / "result.json")["overall"], 12)

    def test_contract_names_before_and_after_analysis(self):
        names = [{"name": "overall"}, "report", {"name": "pending_reading"}]
        for schema in (names, {"required_root_keys": names}, {"required_root_fields": names},
                       {"required_fields": names}, {"required": names}, {"required_keys": names},
                       {"fields": names}, {"overall": "number", "pending_reading": "string"}):
            self.case["output_contract"] = schema
            first = engine.envelope(self.case, {}, {}, self.dest, ["等待核算"])
            self.assertTrue({"overall", "pending_reading"} <= first.keys())
            self.assertNotIn("required_root_keys", first)
        self.case["output_contract"] = {"required_root_keys": names[:2]}
        engine.save(self.src / "case.json", self.case)
        self.assertTrue(engine.weave(*self.args))
        self.assertEqual(engine.load(self.dest / "result.json")["overall"], 11.2)


if __name__ == "__main__":
    unittest.main()
