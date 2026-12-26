import sys; sys.dont_write_bytecode = True
import csv, json, sqlite3, subprocess, unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from contextlib import ExitStack
from flight_io import air_space
import decimal_sieve as sieve
from row_balance import balance, read_matrix


class AerosolRecords(unittest.TestCase):
    def setUp(self):
        scratch = ExitStack()
        self.addCleanup(scratch.close)
        root = scratch.enter_context(air_space())
        self.src, self.dest, self.rulefile = root / "input", root / "delivered", root / "units.json"
        self.src.mkdir()
        self.csv = self.src / "aerosol.csv"
        self.args = (self.rulefile, self.src, self.dest)
        self.case = {"case_id": "站点-010", "output_contract": {
            "required_fields": ["case_id", "status", "n_valid", "collisions"],
            "required_files": ["cleaned.csv", "decisions.json", "result.json"]}}
        sieve.store(self.src / "case.json", self.case)
        (self.src / "task.md").write_bytes("核对站点汇总表。".encode())
        (self.src / "environment").mkdir()
        (self.src / "environment" / "resources.yaml").write_bytes(b"offline: true\n")
        self.cfg = {"file": self.csv.name, "keys": ["site", "measure"], "value": "raw",
                    "unit": "u", "to": {"PM2.5": "ug/m3", "T": "°C", "dew": "K"},
                    "analyte": "measure", "assign": {"n_valid": "counts.kept"}}
        sieve.store(self.rulefile, self.cfg)

    def observations(self, raw):
        with self.csv.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows(
                [["ｓite", "meas\u200bure", "raw", "u"], *raw])

    def test_units_and_fault_log(self):
        self.observations([[" ００\u200b１", "PM2.5", "０．０２３０±０．００１", "mg/m3"],
                           ["001", "T", "298.15 ± 0.2", "K"], ["002", "dew", "−1.5±.03", "℃"],
                           ["00\ufeff3", "PM2.5", "3e-2", "ng/m³"]])
        before = sieve.fingerprints(self.src)
        self.assertTrue(sieve.process(*self.args))
        self.assertTrue(balance(*self.args))
        self.assertEqual(sieve.fingerprints(self.src), before)
        cleaned = read_matrix(self.dest / "cleaned.csv")
        self.assertEqual(cleaned[1], ["1", "001", "PM2.5", "23.0000", "ug/m3", "1.000"])
        self.assertEqual(cleaned[2], ["2", "001", "T", "25.00", "°C", "0.2"])
        self.assertEqual(cleaned[3][3:], ["271.65", "K", "0.03"])
        self.assertEqual(Decimal(cleaned[4][3]), Decimal("0.00003"))
        log = sieve.unpack(self.dest / "decisions.json")
        self.assertEqual({edit[2] for edit in log["repairs"]}, {"BOM", "full-width", "zero-width", "trim"})
        self.assertEqual(log["ledger"][0]["raw"][0], " ００\u200b１")
        result = sieve.unpack(self.dest / "result.json")
        self.assertEqual(result["case_id"], self.case["case_id"])
        self.assertEqual(result["n_valid"], 4)

    def test_real_zero_only(self):
        tokens = ["0", "ND", "<LOD", "<LOQ", "NA", "-999", "", "<0.03", "−９９９．０"]
        self.observations([[f"{i:03}", "PM2.5", t, "μg/m³"] for i, t in enumerate(tokens)])
        self.assertTrue(sieve.process(*self.args))
        self.assertEqual(read_matrix(self.dest / "cleaned.csv")[1:], [["1", "000", "PM2.5", "0", "ug/m3", ""]])
        data = sieve.unpack(self.dest / "decisions.json")["ledger"]
        self.assertEqual([r["kind"] for r in data], ["number", *tokens[1:6], "empty", "limit", "-999"])
        self.assertTrue(all(row["normalized"] is None for row in data[1:]))

    def test_equivalent_duplicates_and_all_conflict_members(self):
        self.observations([["001", "PM2.5", ".01±.001", "mg/m3"], ["００１", "PM2.5", "10±1", "ug/m3"],
                           ["002", "PM2.5", "11", "µg/m³"], ["002", "PM2.5", "11", "µg/m³"],
                           ["002", "PM2.5", "13", "µg/m³"], ["003", "T", "ND", "K"],
                           ["003", "T", "0", "K"], ["004", "T", "290±1", "K"], ["004", "T", "290±2", "K"]])
        self.assertTrue(sieve.process(*self.args))
        self.assertEqual([r[0] for r in read_matrix(self.dest / "conflicts.csv")[1:]], list("3456789"))
        result = sieve.unpack(self.dest / "result.json")
        self.assertEqual(result["counts"], {"kept": 1, "duplicate": 1, "held": 0, "conflict": 7})

    def test_no_imputation_or_unapproved_conversion(self):
        self.observations([["", "PM2.5", "22", "ug/m3"], ["007", "T", "310±-2", "K"],
                           ["008", "PM2.5", "NaN", "ug/m3"], ["009", "T", "298", "ug/m3"]])
        self.assertFalse(sieve.process(*self.args))
        self.assertFalse(balance(*self.args))
        result = sieve.unpack(self.dest / "result.json")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["n_valid"], 0)
        self.assertEqual(set(result["uncertainty"]), {"unit", "spread", "syntax", "缺业务键"})

    def test_input_snapshot_includes_attachments(self):
        self.observations([["019", "PM2.5", "22.50", "ug/m3"]])
        sieve.process(*self.args)
        (self.src / "environment" / "resources.yaml").write_bytes(b"offline: false\n")
        with self.assertRaisesRegex(ValueError, "输入"):
            balance(*self.args)
        with self.assertRaises(ValueError):
            sieve.process(self.rulefile, self.src, self.src / "overwritten")

    def test_embedded_newlines_in_notes_remain_verbatim(self):
        notes = ['湿度,"高"\r\n激光雷达', '薄雾\n降水', '站台\r偏北', '风速\r\n气温']
        with self.csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
            w.writerow(["site", "measure", "raw", "u", "note"])
            for i, text in enumerate(notes):
                w.writerow([f"{min(i, 2):03}", "T", str(298 + i), "K", text])
        original = self.csv.read_bytes()
        self.assertTrue(sieve.process(*self.args))
        self.assertTrue(balance(*self.args))
        self.assertEqual(self.csv.read_bytes(), original)
        ledger = sieve.unpack(self.dest / "decisions.json")["ledger"]
        self.assertEqual([e["raw"][-1] for e in ledger], notes)
        self.assertEqual([r[-2] for r in read_matrix(self.dest / "cleaned.csv")[1:]], notes[:2])
        self.assertEqual([r[-1] for r in read_matrix(self.dest / "conflicts.csv")[1:]], notes[2:])

    def test_partial_before_reading_data(self):
        self.observations([["021", "T", "306", "K"]])
        def interrupted(*args):
            partial = sieve.unpack(self.dest / "result.json")
            self.assertEqual(partial["status"], "partial")
            self.assertTrue(all(k in partial for k in self.case["output_contract"]["required_fields"]))
            raise RuntimeError("测量记录中断")
        with patch.object(sieve, "separate", side_effect=interrupted):
            with self.assertRaises(RuntimeError):
                sieve.process(*self.args)
        self.assertEqual(sieve.unpack(self.dest / "result.json")["status"], "partial")

    def test_disk_mutations_and_computed_forgery(self):
        self.observations([["005", "T", "298.15±.10", "K"], ["006", "T", "290", "K"], ["006", "T", "291", "K"]])
        sieve.process(*self.args)
        for file, old, new in [("cleaned.csv", b"005", b"5"), ("conflicts.csv", b"291", b"290"),
                               ("decisions.json", b"BOM", b"clean"), ("result.json", b'"n_valid": 1', b'"n_valid": 2')]:
            with self.subTest(file=file):
                path = self.dest / file
                data = path.read_bytes()
                self.assertIn(old, data)
                path.write_bytes(data.replace(old, new))
                with self.assertRaises(ValueError):
                    balance(*self.args)
                path.write_bytes(data)
        for file in ("cleaned.csv", "decisions.json"):
            path = self.dest / file
            path.write_bytes(path.read_bytes().replace(b"25.00", b"25.10"))
        with self.assertRaisesRegex(ValueError, "数值"):
            balance(*self.args)

    def test_nonunique_normalized_headers(self):
        self.csv.write_bytes("site,measure,raw,u,ｕ\n001,T,299,K,K\n".encode())
        with self.assertRaises(ValueError):
            sieve.process(*self.args)
        self.assertEqual(sieve.unpack(self.dest / "result.json")["status"], "partial")

    def test_intervals_power_and_cell_coordinates(self):
        self.cfg["to"].update(lidar="W", signal="mW")
        sieve.store(self.rulefile, self.cfg)
        self.observations([["001", "T", "[273.15, 300.15)", "K"],
                           ["002", "dew", "−5.00 至 1.50", "°C"],
                           ["003", "lidar", "4±0.1", "mW"],
                           ["004", "lidar", "4±0.1", "MW"],
                           ["005", "signal", "[0.002,0.01]", "MW"]])
        self.assertTrue(sieve.process(*self.args))
        data = read_matrix(self.dest / "cleaned.csv")
        self.assertEqual([row[3] for row in data[1:3]], ["[0.00, 27.00)", "[268.15, 274.65]"])
        self.assertEqual([Decimal(row[3]) for row in data[3:5]], [Decimal(".004"), Decimal("4000000")])
        self.assertEqual([Decimal(row[-1]) for row in data[3:5]], [Decimal(".0001"), Decimal("100000")])
        self.assertEqual(data[5][3], "[2000000.000, 10000000.00]")
        path = self.dest / "decisions.json"
        evidence = sieve.unpack(path)
        self.assertEqual(evidence["ledger"][2]["cells"][2], [3, "raw", "4±0.1", "0.004", ["raw", "__spread"]])
        evidence["ledger"][2]["cells"][2][0] = 2
        sieve.store(path, evidence)
        with self.assertRaisesRegex(ValueError, "单元格"):
            balance(*self.args)

    def test_canonical_choice_is_order_independent(self):
        same = [["001", "PM2.5", "012.0", "ug/m3"], ["００１", "PM2.5", ".01200", "mg/m3"]]
        conflict = [["002", "T", "273±1", "K"], ["002", "T", "273±2", "K"]]
        samples = []
        for rows in (same+conflict, list(reversed(same+conflict))):
            self.observations(rows)
            self.assertTrue(sieve.process(*self.args))
            samples.append(read_matrix(self.dest / "cleaned.csv")[1][1:])
            entries = sieve.unpack(self.dest / "decisions.json")["ledger"]
            self.assertEqual(next(r["raw"] for r in entries if r["route"] == "kept"), same[0])
            self.assertEqual(sum(r["route"] == "conflict" for r in entries), 2)
        self.assertEqual(samples[0], samples[1])

    def test_sqlite_ro_and_invalid_interval(self):
        path = self.src / "激光雷达.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute('CREATE TABLE "站点 观测"("站 号" TEXT, "PM2.5" TEXT, "单位?" TEXT)')
            db.executemany('INSERT INTO "站点 观测" VALUES (?,?,?)',
                           [("001", "[1, 2]", "mg/m3"), ("002", "12 ~ 3", "ug/m3"), ("003", None, "ug/m3")])
            db.commit()
        sieve.store(self.rulefile, dict(file=path.name, table="站点 观测", keys=["站 号"], value="PM2.5",
                                       unit="单位?", to="ug/m3", assign={"n_valid": "counts.kept"}))
        before = sieve.fingerprints(self.src)
        self.assertFalse(sieve.process(*self.args))
        self.assertFalse(balance(*self.args))
        self.assertEqual(sieve.fingerprints(self.src), before)
        self.assertEqual(read_matrix(self.dest / "cleaned.csv")[1], ["1", "001", "[1000, 2000]", "ug/m3", ""])
        self.assertEqual(sieve.unpack(self.dest / "result.json")["classes"], {"interval": 1, "reversed": 1, "empty": 1})

    def test_utf16_minimal_cli_and_receipt(self):
        self.csv.write_bytes("site,measure,raw,u\r\n００６,T,298.15,K\r\n".encode("utf-16"))
        self.case["output_contract"]["required_fields"].append("all_present")
        (self.src/"case.json").write_bytes(json.dumps(self.case, ensure_ascii=False).encode("utf-16"))
        for name in ("decimal_sieve.py", "row_balance.py"):
            result = subprocess.run([sys.executable, "-B", "-S", Path(sieve.__file__).with_name(name), *self.args],
                                    capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(sieve.unpack(self.dest / "result.json")["all_present"])
        self.assertEqual(sieve.unpack(self.dest / "decisions.json")["repairs"][0][2], "BOM")
        self.assertEqual(read_matrix(self.dest / "cleaned.csv")[1][1], "006")

    def test_recover_previous_data_after_bad_rules(self):
        self.observations([["001", "T", "298", "K"]])
        self.assertTrue(sieve.process(*self.args))
        good = (self.dest / "cleaned.csv").read_bytes()
        audit = sieve.unpack(self.dest / "result.json")["delivery_audit"]
        self.cfg["to"]["T"] = "mg/m3"
        sieve.store(self.rulefile, self.cfg)
        for _ in range(2):
            self.assertFalse(sieve.process(*self.args))
            restored = sieve.unpack(self.dest / "result.json")["delivery_audit"]
            self.assertTrue(restored["restored"])
            self.assertEqual(restored["restored_plan_sha256"], audit["plan_sha256"])
            self.assertEqual(restored["artifacts"], audit["artifacts"])
            self.assertEqual((self.dest / "cleaned.csv").read_bytes(), good)
        (self.dest / "cleaned.csv").write_bytes(b"altered")
        self.assertFalse(sieve.process(*self.args))
        self.assertFalse(sieve.unpack(self.dest / "result.json")["delivery_audit"]["restored"])

    def test_named_contract_variants(self):
        for name in ("air_parcels.csv","sensor_marks.csv"):
            targets = sieve.output_names({"output_contract":{"allowed_files":[name]}},self.dest)
            self.assertEqual((targets["table"],targets[name]),("cleaned.csv",name))
        fields = [{"name": "n_valid"}, "table", {"name": "operator"}]
        for schema in (fields, {"required_root_keys": fields}, {"required_root_fields": fields},
                       {"required_fields": fields}, {"required": fields}, {"required_keys": fields},
                       {"fields": fields}, {"n_valid": "integer", "operator": "string"}):
            self.case["output_contract"] = schema
            first = sieve.delivery(self.case, self.dest, {}, {}, ["等待读取"])
            self.assertTrue({"n_valid", "operator"} <= first.keys())
            self.assertNotIn("required_root_fields", first)
        self.case["output_contract"] = {"required_root_fields": fields[:2]}
        sieve.store(self.src / "case.json", self.case)
        self.observations([["001", "T", "298", "K"]])
        self.assertTrue(sieve.process(*self.args))
        self.assertEqual(sieve.unpack(self.dest / "result.json")["n_valid"], 1)

    def test_auto_clean_without_config_public_only(self):
        self.observations([["005", "PM2.5", "0.012±0.001", "mg/m3"], ["006","PM2.5","ND","ug/m3"]])
        task = "请清理站点汇总的 PM2.5，统一为 ug/m3。"
        (self.src/"task.md").write_bytes(task.encode("utf-16"))
        case = {"case_id":"aer-17","output_contract":{"required_files":["clean.csv"],
                "allowed_files":["clean.csv"],"required":["all_present","table"]}}
        sieve.store(self.src/"case.json", case)
        plan = sieve.infer_plan(case,task,self.src)
        self.assertEqual(plan["to"],"ug/m3")
        work = self.src.parent/"work"
        command = [sys.executable,"-B","-S",sieve.__file__,"--auto","--input",self.src,"--work",work,"--output",self.dest]
        result = subprocess.run(command,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual({p.name for p in self.dest.iterdir()},{"clean.csv"})
        self.assertEqual(read_matrix(self.dest/"clean.csv")[1][1:4],["005","PM2.5","12.000"])
        self.assertEqual(sieve.unpack(work/"result.json")["table"],"clean.csv")
        self.assertTrue(balance(work/"units.json",self.src,self.dest))
        (self.dest/"clean.csv").write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            balance(work/"units.json",self.src,self.dest)

    def test_complete_quality_report_and_reproduction(self):
        self.observations([["001","T","298.15±0.2","K"],["001","T","25±.2","°C"],
                           ["002","T","ND","°C"],["003","T","0","°C"]])
        self.assertTrue(sieve.process(*self.args))
        self.assertEqual({p.name for p in self.dest.iterdir()},
                         {"result.json","decisions.json","cleaned.csv","conflicts.csv","dew_log.md","dew_return.py","air_parcels.csv","sensor_marks.csv",
                          "missing.csv","invalid_numeric.csv","duplicates.csv","outliers.csv"})
        report = (self.dest/"dew_log.md").read_text("utf-8")
        self.assertIn("|重复未取用|1|",report)
        self.assertIn("|有效保留|2|",report)
        self.assertNotRegex(report,r"""[\[{]['"]""")
        out = self.src.parent/"replay"
        cmd = [sys.executable,"-B",self.dest/"dew_return.py","--skill-dir",Path(sieve.__file__).parents[1],
               "--input",self.src,"--work",self.src.parent/"again","--output",out]
        run = subprocess.run(cmd,capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        for filename in ("cleaned.csv","conflicts.csv","decisions.json","dew_log.md"):
            self.assertEqual((self.dest/filename).read_bytes(),(out/filename).read_bytes())
        self.csv.write_bytes(self.csv.read_bytes()+b"\n")
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)

    def test_four_quality_tables_soft_warnings_and_replay(self):
        self.csv.write_bytes(("site,measure,raw,u,date\n001,T,0,°C,03/04/2025\n002,T,1,°C,2025/5/1\n"
                              "003,T,2,°C,20250501\n004,T,3,°C,20250501\n005,T,80,°C,20250501\n"
                              "006,T,ND,°C,20250501\n007,T,12,°C,20250501\n007,T,15,°C,20250501\n"
                              "008,T,2,ppb,20250501\n").encode())
        sieve.store(self.rulefile,dict(self.cfg,missing_codes=[0],weather_bounds={"T":[-50,50]}))
        run = subprocess.run([sys.executable,"-B",sieve.__file__,*self.args],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        data = sieve.unpack(self.dest/"result.json")
        self.assertEqual(data["status"],"completed")
        for flag in ("冲突","越界","日期歧义","真零"):
            self.assertIn(flag,str(data["warnings"]))
        for name,ids in (("missing",["6"]),("invalid_numeric",["9"]),("duplicates",["7","8"]),("outliers",["5"])):
            self.assertEqual([r[0] for r in read_matrix(self.dest/(name+".csv"))[1:]],ids)
        path = self.dest/"outliers.csv"
        self.assertIn("Tukey|Modified-Z",path.read_text("utf-8"))
        path.write_bytes(path.read_bytes().replace(b"80",b"18"))
        with self.assertRaisesRegex(ValueError,"outliers.csv"):
            balance(*self.args)

    def test_gb18030_and_report_drift(self):
        self.csv.write_bytes("site,measure,raw,u\n００７,T,０,℃\n".encode("gb18030"))
        self.assertTrue(sieve.process(*self.args))
        self.assertEqual(read_matrix(self.dest/"cleaned.csv")[1][1:5],["007","T","0","°C"])
        (self.dest/"dew_log.md").write_text("无效统计","utf-8")
        with self.assertRaisesRegex(ValueError,"质量报告"):
            balance(*self.args)

    def test_restricted_quality_evidence_goes_to_work(self):
        case = dict(case_id="only",output_contract={"allowed_files":["clean.csv"],"required_files":["clean.csv"]})
        sieve.store(self.src/"case.json",case)
        self.observations([["01","T","298","K"]])
        work = self.src.parent/"private"
        work.mkdir()
        rules = work/"units.json"
        sieve.store(rules,self.cfg)
        self.assertTrue(sieve.process(rules,self.src,self.dest))
        self.assertEqual({p.name for p in self.dest.iterdir()},{"clean.csv"})
        self.assertTrue(all((work/n).is_file() for n in ("dew_log.md","decisions.json","dew_return.py","result.json")))
        self.assertTrue(balance(rules,self.src,self.dest))

    def test_five_states_bounds_and_documented_zero(self):
        tokens = ["0.0","","-999","ND","<LOD",">ULOQ","<0.003"]
        self.observations([[str(i),"PM2.5",v,"mg/m3"] for i,v in enumerate(tokens)])
        self.cfg["missing_codes"] = [0,-999]
        sieve.store(self.rulefile,self.cfg)
        self.assertTrue(sieve.process(*self.args))
        log = sieve.unpack(self.dest/"decisions.json")["ledger"]
        self.assertEqual(len({e["phase"] for e in log}),5)
        self.assertEqual(log[-1]["threshold"],["<","3.000","ug/m3"])
        self.assertEqual(log[0]["route"],"kept")
        self.assertIn("保护",str(sieve.unpack(self.dest/"result.json")["warnings"]))
        self.cfg["zero_frost_logged"] = True
        sieve.store(self.rulefile,self.cfg)
        self.assertTrue(sieve.process(*self.args))
        self.assertEqual(read_matrix(self.dest/"cleaned.csv")[1:],[])

    def test_power_typography_calendar_and_soft_alerts(self):
        self.csv.write_bytes(("site,measure,raw,u,date\n001,beam,1.20×10⁻³ mW,mW,2025/2/1\n"
                              "002,area,2.00,m²,03/04/2025\n003,column,3.0,cm⁻²,15/02/2025\n"
                              "004,T,20,ppb,20250107\n").encode())
        self.cfg["to"].update(beam="W",area="cm²",column="m⁻²")
        self.cfg.update(weather_bounds={"area":[0,1]})
        sieve.store(self.rulefile,self.cfg)
        self.assertTrue(sieve.process(*self.args))
        self.assertTrue(balance(*self.args))
        data = read_matrix(self.dest/"cleaned.csv")
        self.assertEqual([r[5] for r in data[1:]],["2025-02-01","03/04/2025","2025-02-15"])
        self.assertEqual([r[3] for r in data[1:]],["0.00000120","20000.00","30000.0"])
        packet = sieve.unpack(self.dest/"result.json")
        self.assertEqual(len(packet["warnings"]),3)
        self.assertEqual(packet["status"],"completed")

    def test_four_whole_row_decisions_and_permutation(self):
        rows = ["01,T,2,K,north,\n","01,T,3,K,south,checked\n"]
        for mode,winner in (("same_air",None),("full_sounding","south"),("station_rank","north"),("hold_front",None)):
            self.cfg.update(air_merge=mode,observer_column="station",observer_order=["north","south"])
            sieve.store(self.rulefile,self.cfg)
            for sequence in (rows,list(reversed(rows))):
                self.csv.write_bytes(("site,measure,raw,u,station,comment\n"+"".join(sequence)).encode())
                self.assertTrue(sieve.process(*self.args))
                data = read_matrix(self.dest/"cleaned.csv")[1:]
                self.assertEqual(data[0][5] if data else None,winner)
                if winner=="north":
                    self.assertEqual(data[0][6],"")
                if not winner:
                    self.assertEqual(len(read_matrix(self.dest/"conflicts.csv")),3)
        self.observations([["01","PM2.5","1","mg/m3"],["01","PM2.5","1000","ug/m3"]])
        for mode,kept in (("same_air",1),("hold_front",0)):
            sieve.store(self.rulefile,dict(self.cfg,air_merge=mode))
            self.assertTrue(sieve.process(*self.args))
            self.assertEqual(len(read_matrix(self.dest/"cleaned.csv"))-1,kept)
            self.assertEqual(len(read_matrix(self.dest/"conflicts.csv"))-1,0 if kept else 2)

    def test_sounding_does_not_publish_or_mutate(self):
        self.observations([["01","T","298","K"]])
        work = self.src.parent/"sounding"
        before = sieve.fingerprints(self.src)
        run = subprocess.run([sys.executable,"-B",sieve.__file__,"sounding","--input",self.src,"--work",work],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(sieve.fingerprints(self.src),before)
        self.assertEqual(sieve.unpack(work/"surface_scan.json")["fields"][0]["field"],"site")
        self.assertTrue((work/"dew_draft.json").is_file())
        self.assertFalse(self.dest.exists())

    def test_boundary_and_cell_ledger_tamper(self):
        self.observations([["01","PM2.5","<0.3","mg/m3"]])
        self.assertTrue(sieve.process(*self.args))
        p = self.dest/"decisions.json"
        record = sieve.unpack(p)
        record["ledger"][0]["threshold"][1] = "301"
        sieve.store(p,record)
        with self.assertRaisesRegex(ValueError,"截尾边界"):
            balance(*self.args)

    def test_auto_override_and_optional_mapping(self):
        self.observations([["001","T","300","K"],["002","T","301","K"]])
        self.case.update(to="K")
        self.case["output_contract"]["required_fields"] += ["sources","artifacts","change_record","contract_valid"]
        sieve.store(self.src/"case.json",self.case)
        work = self.src.parent/"work"
        cmd = [sys.executable,"-B",sieve.__file__,"--auto","--input",self.src,"--work",work,
               "--output",self.dest,"--plan",self.rulefile]
        before = self.rulefile.read_bytes()
        run = subprocess.run(cmd,capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual((work/"units.json").read_bytes(),before)
        self.assertEqual(self.rulefile.read_bytes(),before)
        self.assertEqual(read_matrix(self.dest/"cleaned.csv")[1][3:5],["26.85","°C"])
        result = sieve.unpack(self.dest/"result.json")
        self.assertEqual(result["status"],"completed")
        self.assertNotIn(b"--finalize-values",run.stderr)
        self.assertEqual(result["output_contract_check"]["needs_agent_mapping"],[])
        self.assertTrue(balance(work/"units.json",self.src,self.dest))
        self.case["output_contract"]["required_fields"].append("site_count")
        sieve.store(self.src/"case.json",self.case)
        verify = [sys.executable,"-B",Path(sieve.__file__).with_name("row_balance.py"),work/"units.json",self.src,self.dest]
        for argv in (cmd,verify):
            run = subprocess.run(argv,capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertIn(b"site_count",run.stderr)
        result = sieve.unpack(self.dest/"result.json")
        self.assertEqual(result["status"],"partial")
        self.assertFalse(result["contract_valid"])
        self.assertEqual(result["output_contract_check"]["needs_agent_mapping"],["site_count"])
        sieve.store(work/"values.json",{"site_count":2})
        finish = [sys.executable,"-B",Path(sieve.__file__).with_name("flight_io.py"),self.src,self.dest,
                  "--work",work,"--finalize-values",work/"values.json"]
        self.assertEqual(subprocess.run(finish,capture_output=True).returncode,0)
        self.assertEqual(subprocess.run(verify,capture_output=True).returncode,0)
        (self.dest/"cleaned.csv").write_bytes(b"altered")
        self.assertNotEqual(subprocess.run(verify,capture_output=True).returncode,0)

    def test_auto_and_digest_select_declared_sql_table_and_time_key(self):
        dbfile = self.src/"network.sqlite"
        with closing(sqlite3.connect(dbfile)) as db:
            for table in ("archive","new_data"):
                db.execute(f"CREATE TABLE {table}(station_id TEXT,visit_date TEXT,raw TEXT,unit TEXT)")
                db.executemany(f"INSERT INTO {table} VALUES (?,?,?,?)",[("001","05","3","mW"),("001","06","2","mW")])
            db.commit()
        sieve.store(self.src/"case.json",dict(case_id="time",table="new_data",file=dbfile.name,target_unit="W",
                    output_contract={"required":["n_kept"]}))
        work = self.src.parent/"work"
        for mode in ("digest","--auto"):
            run = subprocess.run([sys.executable,"-B",sieve.__file__,mode,"--input",self.src,
                                  "--work",work,"--output",self.dest],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
            if mode=="digest":
                starter = sieve.unpack(work/"plan.starter.json")
                self.assertFalse(self.dest.exists())
                self.assertEqual(starter["keys"],["station_id","visit_date"])
                self.assertEqual(starter["table"],"new_data")
        self.assertEqual(starter,sieve.unpack(work/"units.json"))
        self.assertTrue(balance(work/"units.json",self.src,self.dest))
        self.assertEqual(sieve.unpack(self.dest/"result.json")["n_kept"],2)
        self.assertEqual(read_matrix(self.dest/"cleaned.csv")[1][3:5],["0.003","W"])

    def test_auto_uncertain_unit_is_not_guessed(self):
        self.observations([["005","PM2.5","10","ug/m3"],["006","PM2.5","0.01","mg/m3"]])
        with self.assertRaisesRegex(ValueError,"目标单位"):
            sieve.infer_plan(self.case,"清理观测汇总",self.src)


if __name__ == "__main__":
    unittest.main()
