import sys; sys.dont_write_bytecode = True
import csv
import io
import json
import sqlite3
import subprocess
import unittest
from contextlib import closing, redirect_stderr
from pathlib import Path

CODE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(CODE))
from contextlib import ExitStack
from flight_io import air_space
import contrast_lab as lab
import estimate_replay as replay


class Plume(unittest.TestCase):
    def setUp(self):
        scratch = ExitStack()
        self.addCleanup(scratch.close)
        base = scratch.enter_context(air_space())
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

    def test_auto_and_digest_use_declared_roles_and_observed_unit(self):
        self.table(["reading_id","class","pm","unit","height"],
                   [(k,group,value,"ug/m3",100+i) for i,(k,group,value) in enumerate(self.station_rows)])
        case = dict(case_id="auto-roles",analysis={"route":"auto"},
                    column_roles={"reading_id":"id","class":"categorical","pm":"outcome"})
        (self.src/"case.json").write_bytes(json.dumps(case).encode())
        (self.src/"task.md").write_bytes(b"Compare groups.")
        work = self.recipe.parent/"work"
        for mode in ("digest","--auto"):
            run = subprocess.run([sys.executable,"-B",CODE/"contrast_lab.py",mode,"--input",self.src,
                                  "--work",work,"--output",self.dst],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
            if mode=="digest":
                starter = lab.decode(work/"plan.starter.json")
                self.assertFalse(self.dst.exists())
                self.assertEqual([starter[k] for k in ("route","measure","unit","factor","id")],
                                 ["diagnose","pm","ug/m3","class","reading_id"])
        self.assertEqual(starter,lab.decode(work/"hypothesis.json"))
        self.assertEqual(lab.decode(self.dst/"result.json")["status"],"completed")
        replay.reconcile(work/"hypothesis.json",self.src,self.dst)
        self.table(["id","pm"],[("001",17),("002",3)])
        self.assertEqual(lab.infer_plan({"measure":"pm"},"报告 95% 区间",self.src)["unit"],"未注明")
        self.table(["site","pm","unit"],[("001",17,"mg/m3"),("002",3,"ug/m3")])
        with self.assertRaisesRegex(ValueError,"多种单位"):
            lab.infer_plan({"measure":"pm"},"",self.src)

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

    def test_integer_group_warn_unless_explicitly_categorical(self):
        self.table(["code", "pm"], [(g, 4*g+i) for g in (1,2,3) for i in range(7)])
        plan = lab.infer_plan(dict(self.case,measure="pm",unit="u"),"",self.src)
        self.assertEqual((plan["factor"],plan["route"]),("code","diagnose"))
        for route in ("pearson","ols"):
            with self.subTest(route=route):
                candidate = lab.infer_plan(dict(measure="pm",route=route),"",self.src)
                self.assertTrue(any("code" in w for w in candidate["warnings"]))
                with self.assertRaisesRegex(ValueError,"低基数整数"):
                    lab.infer_plan(dict(measure="pm",route=route,column_roles={"code":"categorical"}),"",self.src)
        self.cfg = plan
        self.assertEqual(self.compute()["cohort"]["sequence"],["1","2","3"])

    def test_four_ledgers_retain_and_exact_drop(self):
        self.cfg.pop("id")
        self.cfg.update(missing_codes=[-999],auto_export=True)
        rows = [(1,x) for x in (1,2,3,4,5,99,1,"","text",-999)] + [(2,x) for x in (2,4,6,8,10)]
        self.table(["class","pm"],rows)
        result = self.compute()
        self.assertEqual(result["outlier_policy"],"flag_and_retain")
        self.assertEqual(result["ledger_counts"],dict(missing=2,invalid_numeric=1,duplicates=1,outliers=1,unmatched=0))
        self.assertEqual(lab.decode(self.dst/"duplicates.json"),[[7,"7",1]])
        self.assertEqual(lab.decode(self.dst/"invalid_numeric.json"),[[9,"9","pm","text"]])
        self.assertEqual(lab.decode(self.dst/"outliers.json")[0][-1],["tukey","modified_z"])
        sensitivity = result["duplicate_sensitivity"]
        self.assertEqual(sensitivity["retain"]["n"],12)
        alt = sensitivity["drop_exact"]
        self.assertEqual(alt["n"],11)
        self.assertAlmostEqual(alt["grouping"]["1"]["mean"],19)
        self.assertAlmostEqual(alt["estimates"]["full"]["contrasts"][0]["gap"],13)
        self.assertEqual(lab.decode(self.dst/"stats.json")["n_missing"],2)
        alt["estimates"]["full"]["contrasts"][0]["cliffs_delta"] += .1
        self.corrupt(result,"Cliff")

    def test_modified_z_separate_from_tukey(self):
        # Median 0, MAD 1. The upper quartile makes the wide Tukey fence uninformative.
        check = lab.outlier_rules([-1,-1,-1,0,0,1,6,7,8])
        self.assertEqual(check(6),["modified_z"])
        self.assertEqual(lab.outlier_rules([0,0,0,0,9])(9),["tukey"])
        self.assertEqual(lab.outlier_rules([1,1,1,1])(1),[])

    def test_hc3_interval_reset_and_cook_refit_replayed(self):
        self.cfg.update(route="ols",predictors=["x"],auto_export=True)
        self.table(["site","x","pm"],[(i,i,2+.5*i+.08*i*i+(i%3)*.4+(20 if i==29 else 0)) for i in range(30)])
        result = self.compute()
        fit = result["estimates"]
        full = fit["full"]
        self.assertEqual(full["reset2"][1:3],[1,27])
        self.assertLess(full["reset2"][3],.01)
        self.assertAlmostEqual(full["cutoff"],4/30)
        self.assertIn("29",fit["high_cook"])
        self.assertEqual(fit["refit"]["n"],30-len(fit["high_cook"]))
        # t(.975,28) independently tabulated critical value.
        for b,se,(lo,hi) in zip(full["beta"],full["HC3"],full["beta95"]):
            self.assertAlmostEqual((hi-b)/se,2.04840714)
            self.assertAlmostEqual((b-lo)/se,2.04840714)
        self.assertIn("Ramsey RESET-2",(self.dst/"report.md").read_text("utf8"))
        fit["refit"]["beta95"][0][0] += .03
        self.corrupt(result,"回归 CI")

    def test_authorizer_denies_writes_functions_and_multiple_statements(self):
        dbpath = self.src/"source.db"
        with closing(sqlite3.connect(dbpath)) as db:
            db.execute("CREATE TABLE samples(v REAL)")
            db.execute("INSERT INTO samples VALUES (7)")
            db.commit()
        before = lab.fingerprint(dbpath)
        with closing(lab.readonly_db(dbpath)) as db:
            self.assertEqual(db.execute('SELECT v FROM samples').fetchone(),(7,))
            self.assertEqual(db.execute('PRAGMA table_info(samples)').fetchone()[1],"v")
            for sql in ("UPDATE samples SET v=42","DELETE FROM samples","PRAGMA query_only=OFF",
                        "PRAGMA user_version=4","ATTACH ':memory:' AS other","SELECT abs(v) FROM samples",
                        "SELECT v FROM samples; SELECT v FROM samples"):
                with self.subTest(sql=sql),self.assertRaises(sqlite3.Error):
                    db.execute(sql)
        self.assertEqual(lab.fingerprint(dbpath),before)

    def test_science_report_and_stats_drift(self):
        self.cfg.update(route="diagnose",auto_export=True)
        self.case["output_contract"]["report_format"] = "科研报告，禁止未溯源数字"
        (self.src/"task.md").write_bytes("若无特别要求则使用 key = value。".encode())
        result = self.compute()
        report = (self.dst/"report.md").read_text("utf8")
        for phrase in ("分组总表","Kruskal","Holm","95%","ug/m3","Cohen","Cliff","敏感性对照","方法局限"):
            self.assertIn(phrase,report)
        for raw in ("{","}","[","]","None","True","False"):
            self.assertNotIn(raw,report)
        sheet = lab.decode(self.dst/"stats.json")
        self.assertAlmostEqual(sheet["eta_squared"],result["estimates"]["full"]["diagnostics"]["eta_squared"])
        sheet["pair_1_ci_high"] += 1
        (self.dst/"stats.json").write_bytes(json.dumps(sheet).encode())
        with self.assertRaises(ValueError):
            replay.reconcile(self.recipe,self.src,self.dst)

    def test_diagnostics_route_three_families_and_effects(self):
        base = [-4,-3,-2,-1,0,1,2,3,4]
        self.cfg["route"] = "diagnose"
        for expected,changed in (("student",base),("welch",[10*x for x in base]),("rank",base[:-1]+[100])):
            with self.subTest(family=expected):
                self.table(["site","class","pm"],[(f"{g}-{i}",g,v+g*3)
                           for g,values in enumerate([base,changed,base],1) for i,v in enumerate(values)])
                fit = self.compute()["estimates"]
                self.assertEqual(fit["primary"],expected)
                full = fit["full"]
                for key in ("eta_squared","epsilon_squared"):
                    self.assertTrue(0<=full["diagnostics"][key]<=1)
                for row in full["contrasts"]:
                    self.assertLessEqual(row[expected]["p"],row[expected]["holm"])
                    self.assertAlmostEqual(row["cliffs_delta"],2*row["rank"]["superiority"]-1)
                if expected=="student":
                    self.assertAlmostEqual(full["diagnostics"]["eta_squared"],162/(162+180))
                    self.assertAlmostEqual(full["contrasts"][0]["cohen_d"],-3/(7.5**.5))

    def test_paired_wide_columns_and_signed_rank(self):
        self.cfg.update(paired_with="before",auto_export=True)
        diffs = [-2,-1,1,2,3,4,5,6,7,8]
        self.table(["site","before","pm"],[(i,10+i,10+i+d) for i,d in enumerate(diffs)])
        for mode in ("paired","paired_t","wilcoxon"):
            self.cfg["route"] = mode
            fit = self.compute()["estimates"]
            self.assertEqual(fit["primary"],"paired_t" if mode=="paired" else mode)
            self.assertAlmostEqual(fit["gap"],3.3)
            self.assertLess(fit["gap95"][0],fit["gap"])
            self.assertAlmostEqual(fit["wilcoxon"][0],5)
        self.table(["site","before","pm"],[(i,i,i+1) for i in range(7)])
        self.assertIn("零方差",self.compute(2)["estimates"]["undefined"])

    def test_pearson_spearman_and_replayed_ci(self):
        self.cfg.update(predictor="temp",auto_export=True)
        self.table(["site","temp","pm"],[(i,i,float(v)) for i,v in enumerate([1,3,2,5,8,7,9,60])])
        for mode in ("pearson","spearman","correlation"):
            self.cfg["route"] = mode
            result = self.compute()
            fit = result["estimates"]
            self.assertEqual(fit["primary"],"spearman" if mode=="correlation" else mode)
            self.assertAlmostEqual(fit["spearman"]["r"],1-6*4/(8*63))
            self.assertLess(fit["pearson"]["r"],fit["spearman"]["r"])
        fit["spearman"]["ci95"][0] -= .1
        self.corrupt(result,"相关 CI")

    def test_chi_square_multilevel_and_sparse_fisher(self):
        self.cfg.update(route="chi_square",factor="class",event="x",auto_export=True)
        grid = [[12,6,6],[6,12,6],[6,6,12]]
        self.table(["site","class","pm"],[(f"{i}-{j}-{k}",i,"xyz"[j])
                   for i,row in enumerate(grid) for j,count in enumerate(row) for k in range(count)])
        fit = self.compute()["estimates"]
        self.assertEqual(fit["counts"],grid)
        self.assertAlmostEqual(fit["chi_square"],9.)
        self.assertAlmostEqual(fit["cramers_v"],.25)
        self.cfg.update(route="contingency")
        self.table(["site","class","pm"],[(i,i//4,"x" if i in (0,4,5,6) else "y") for i in range(8)])
        self.assertEqual(self.compute()["estimates"]["primary"],"fisher")

    def test_open_snapshot_missing_and_quality(self):
        self.cfg.update(route="describe",factor="class",missing_codes=[-999])
        self.cfg.pop("id")
        self.table(["site","class","pm"],[("01",1,0),("02",1,""),("03",1,"fault"),("04",1,-999),
                     ("05",2,3),("05",2,3),("06",2,5),("07",2,6),("08",2,80)])
        self.case["output_contract"]["allowed_files"] = []
        record = self.compute()
        def read(name):
            with (self.dst/name).open(encoding="utf-8",newline="") as fd:
                return list(csv.DictReader(fd))
        self.assertEqual([r["pm"] for r in read("raw_snapshot.csv")[:4]],["0","","fault","-999"])
        self.assertEqual([r["pm"] for r in read("cleaned.csv")[:4]],["0","","",""])
        q = read("row_quality.csv")
        self.assertEqual((q[1]["missing"],q[2]["invalid_numeric"],q[5]["duplicate_of"]),("pm","pm","5"))
        self.assertEqual((q[8]["outlier"],q[8]["included"]),("1","1"))
        self.assertEqual([r["n"] for r in read("descriptives.csv")],["1","5"])
        self.assertEqual(read("posthoc.csv"),[])
        self.assertTrue(record["warnings"])
        self.assertEqual(record["status"],"completed")
        self.assertEqual(record["uncertainty"],[])
        self.cfg["column_roles"] = {"class":"categorical"}
        self.assertFalse(any(w.startswith("class ") for w in self.compute()["warnings"]))

    def test_multi_question_cohorts_figures_and_hashes(self):
        self.cfg.update(analyses=[dict(id="spatial",group="class",method="welch"),
                                  dict(id="lag",method="paired_t",paired_with="before")])
        self.table(["site","class","pm","before"],[(f"s{i}",i//5,i+1,i-1+i%3 if i!=9 else "") for i in range(10)])
        info = self.compute()
        self.assertEqual([a["cohort"]["n"] for a in info["analyses"]],[10,9])
        self.assertEqual([a["method"] for a in lab.decode(self.dst/"assumptions.json")["analyses"]],["welch","paired_t"])
        sheet = lab.decode(self.dst/"stats.json")
        self.assertEqual((sheet["n"],sheet["spatial.n"],sheet["lag.n"]),(10,10,9))
        archive = lab.decode(self.dst/"analysis_evidence.json")
        self.assertNotIn("s9",archive["analyses"][1]["members"])
        for entry in archive["figures"]:
            self.assertEqual(entry["sha256"],lab.fingerprint(self.dst/entry["path"]))
        for name in (*info["tables"],"assumptions.json","analysis_evidence.json","figures/lag.svg"):
            with self.subTest(name=name):
                p = self.dst/name
                data = p.read_bytes()
                p.write_bytes(data+b" ")
                with self.assertRaisesRegex(ValueError,"附件"):
                    replay.reconcile(self.recipe,self.src,self.dst)
                p.write_bytes(data)
        info["analyses"][1]["estimates"]["gap"] += .7
        lab.checkpoint(self.dst,info)
        with self.assertRaisesRegex(ValueError,"配对"):
            replay.reconcile(self.recipe,self.src,self.dst)

    def test_questions_strict_report_and_automatic_plan(self):
        case = dict(case_id="air",dataset="wind.csv",unit="ug/m3",measure="pm",id="site",
                    questions=[dict(analysis_id="zone",route="welch",factor="class"),
                               dict(analysis_id="network",route="describe")],
                    output_contract=dict(report_format="key = value",stats_keys=["n","zone.p_value","network.mean"]))
        self.case = case
        self.cfg = lab.infer_plan(case,"",self.src)
        data = self.compute()
        self.assertEqual(len(data["analyses"]),2)
        self.assertEqual(list(lab.decode(self.dst/"stats.json")),case["output_contract"]["stats_keys"])
        self.assertTrue(replay.check_report_trace(self.dst/"report.md",self.dst/"stats.json"))
        replay.reconcile(self.recipe,self.src,self.dst)

    def test_ambiguous_integer_predictor_has_warning_only(self):
        self.cfg.update(route="ols",predictors=["class"])
        record = self.compute()
        self.assertEqual(record["status"],"completed")
        self.assertIn("class",record["warnings"][0])
        self.assertNotIn("undefined",record["estimates"])
        self.assertTrue(record["contract_valid"])
        self.assertEqual(record["uncertainty"],[])

    def test_duplicate_or_unsafe_question_names(self):
        for names in (("a","a"),("station","../raw"),("b","B")):
            with self.subTest(names=names):
                self.cfg["questions"] = [dict(id=name,method="describe") for name in names]
                self.assertIn("问题标识",self.compute(2)["uncertainty"][0])
                self.assertFalse((self.dst.parent/"raw.svg").exists())

    def test_thirteen_routes_build_and_replay_without_mapping(self):
        self.case["output_contract"] = {"required_fields":["sources","artifacts","change_record","report","stats"],
                                        "required_files":["stats.json","report.md"]}
        self.table(["site","zone","band","pm","before","flow","haze","type"],[
            (f"s{i}",i%3,i%2,4+i*.65+(i*7%11),3+i*.57+(i*5%7),i+1,
             "yes" if i%7 in (0,1,4) else "no","abc"[(i//3+i%2)%3]) for i in range(36)])
        questions = [dict(route=r,factor="zone") for r in ("auto","anova","welch_anova","kruskal")]
        questions += [dict(route=r,factor="band") for r in ("student","welch")]
        questions += [dict(route=r,paired_with="before") for r in ("paired_t","wilcoxon")]
        questions += [dict(route=r,predictor="flow") for r in ("pearson","spearman")]
        questions += [dict(route="fisher",measure="haze",event="yes",factor="band"),
                      dict(route="chi_square",measure="type",factor="zone"),
                      dict(route="ols",predictors=["flow"])]
        for q in questions:
            q["analysis_id"] = q["route"]
        self.cfg = dict(dataset="wind.csv",id="site",measure="pm",unit="ug/m3",analyses=questions,auto_export=True)
        self.recipe.write_bytes(json.dumps(self.cfg).encode())
        (self.src/"case.json").write_bytes(json.dumps(self.case).encode())
        for script,flags in (("contrast_lab.py",["build"]),("estimate_replay.py",[])):
            run = subprocess.run([sys.executable,"-B",CODE/script,*flags,self.recipe,self.src,self.dst],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
        data = lab.decode(self.dst/"result.json")
        self.assertEqual(data["status"],"completed")
        self.assertTrue(data["warnings"])
        self.assertEqual(data["output_contract_check"]["needs_agent_mapping"],[])
        fits = {row["analysis_id"]:row["estimates"] for row in data["analyses"]}
        self.assertEqual(len(fits),13)
        self.assertTrue(all("undefined" not in v for v in fits.values()))
        self.assertEqual(fits["welch_anova"]["full"]["diagnostics"]["welch_F"][1],2)
        self.assertEqual(fits["fisher"]["primary"],"fisher")
        self.assertEqual(fits["chi_square"]["chi_df"],4)
        self.assertAlmostEqual(fits["chi_square"]["cramers_v"],(fits["chi_square"]["chi_square"]/72)**.5)
        model = fits["ols"]["full"]
        self.assertEqual((len(model["HC3"]),len(model["cook_d"]),len(model["reset2"])),(2,36,4))
        self.assertEqual(len(data["figures"]),13)

    def test_private_receipt_custom_names_and_strict_keys(self):
        names = ["model.json","summary.md"]
        self.case["output_contract"] = dict(allowed_files=names,required_files=names,
                                            stats_keys=["n","cohen_d","ci_low","ci_high"],report_format="key = value")
        self.cfg.update(auto_export=True,bind={})
        self.table(["site","class","pm"],[(i,i//5,i+1) for i in range(10)])
        self.recipe.write_bytes(json.dumps(self.cfg).encode())
        (self.src/"case.json").write_bytes(json.dumps(self.case).encode())
        self.assertEqual(lab.execute(self.recipe,self.src,self.dst),0)
        self.assertEqual({p.name for p in self.dst.iterdir()},set(names))
        self.assertTrue(lab.check_report_trace(self.dst/"summary.md",self.dst/"model.json"))
        replay.reconcile(self.recipe,self.src,self.dst)


if __name__ == "__main__":
    unittest.main()
