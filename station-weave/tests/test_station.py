import sys; sys.dont_write_bytecode = True
import csv, json, sqlite3, subprocess, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from contextlib import ExitStack
from flight_io import air_space
import sample_weaver as engine
from ledger_echo import check_report_trace, reconcile


class StationTest(unittest.TestCase):
    def setUp(self):
        scratch = ExitStack()
        self.addCleanup(scratch.close)
        root = scratch.enter_context(air_space())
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

    def test_default_complete_evidence_and_row_exclusions(self):
        engine.save(self.src/"case.json",{"case_id":"field"})
        self.assertTrue(engine.weave(*self.args))
        self.assertEqual({p.name for p in self.dest.iterdir()},
                         {"members.csv","ledger.csv","exclusions.json","tracks.svg","report.md",
                          "stats.json","reflight_stations.py","result.json","missing.csv",
                          "invalid_numeric.csv","duplicates.csv","outliers.csv"} |
                          ({"tracks.png"} if engine.sky.can_rasterize() else set()))
        report = (self.dest/"report.md").read_text("utf-8")
        for phrase in ("队列流程","主分析","敏感性分析","方法与局限性","|coast|主分析|5|11.2|"):
            self.assertIn(phrase,report)
        for residue in ("{'","['","None","{groups}","{unit}"):
            self.assertNotIn(residue,report)
        records = engine.load(self.dest/"exclusions.json")["rows"]
        self.assertIn({"layer":1,"row":3,"id":"002","reasons":["repeat"]},records)
        self.assertIn({"layer":1,"row":10,"id":"","reasons":["keyless","qc:1:flag"]},records)
        self.assertEqual(engine.load(self.dest/"result.json")["station_census"]["eligible_keys"],5)
        self.assertTrue(reconcile(*self.args))
        (self.dest/"reflight_stations.py").write_bytes(b"pass\n")
        with self.assertRaises(ValueError):
            reconcile(*self.args)

    def test_quality_tables_editable_plot_and_placeholder_gate(self):
        self.values.write_bytes(self.values.read_bytes()+b"010,not_numeric,A\n")
        self.assertTrue(engine.weave(*self.args))
        for file,token in (("missing.csv","ND"),("invalid_numeric.csv","not_numeric"),
                           ("duplicates.csv","完全重复"),("outliers.csv","Tukey")):
            self.assertIn(token,(self.dest/file).read_text("utf-8"))
        svg = self.dest/"tracks.svg"
        self.assertIn(b"<text",svg.read_bytes())
        if engine.sky.can_rasterize():
            engine.sky.check_png(self.dest/"tracks.png",engine.digest(svg))
            with self.assertRaisesRegex(ValueError,"来源"):
                engine.sky.check_png(self.dest/"tracks.png","stale")
        report = self.dest/"tracks.md"
        clean = report.read_bytes()
        for marker in ("{metric}","{{station}}","${report.sum}"):
            report.write_bytes(clean+marker.encode())
            with self.assertRaisesRegex(ValueError,"占位符"):
                reconcile(*self.args)
        report.write_bytes(clean)
        (self.dest/"outliers.csv").write_bytes(b"empty\n")
        with self.assertRaisesRegex(ValueError,"质量台账"):
            reconcile(*self.args)

    def test_standard_report_even_with_key_value_instructions_for_another_file(self):
        (self.src/"task.md").write_bytes("附注可采用 key = value，也应在报告中描述样本。".encode())
        self.assertFalse(engine.report_policy({"output_contract":{}},self.src)[0])
        (self.src/"task.md").write_bytes("逐行 key = value，禁止附加其他数字。".encode())
        self.assertTrue(engine.report_policy({},self.src)[0])
        self.assertFalse(engine.report_policy({"output_contract":{"report_format":"narrative"}},self.src)[0])
        (self.src/"task.md").write_bytes(b"")
        self.assertTrue(engine.report_policy({"output_contract":{"report_format":"key_value",
                                            "rules":{"no_extra_numbers":True}}},self.src)[0])

    def test_sqlite_authorizer_admits_only_reads_and_schema(self):
        snapshot = self.db.read_bytes()
        with closing(engine.readonly_db(self.db)) as db:
            self.assertTrue(db.execute('PRAGMA table_info("station data")').fetchall())
            self.assertTrue(db.execute('SELECT id FROM "station data"').fetchall())
            for sql in ('DELETE FROM "station data"','DROP TABLE "station data"',
                        'PRAGMA query_only=OFF','PRAGMA writable_schema=ON',"ATTACH ':memory:' AS second",
                        'SELECT 1; SELECT 2','SELECT random()'):
                with self.subTest(sql=sql),self.assertRaises(sqlite3.Error):
                    db.execute(sql)
        self.assertEqual(self.db.read_bytes(),snapshot)
        Path(str(self.db)+"-wal").touch()
        with self.assertRaisesRegex(ValueError,"WAL"):
            engine.readonly_db(self.db)
        with self.assertRaisesRegex(ValueError,"WAL"):
            engine.infer_plan(self.case,"",self.src)

    def test_many_to_many_never_multiplies_members_and_audit_replays(self):
        engine.save(self.src/"case.json",{"case_id":"multiplicity"})
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('INSERT INTO "station data" VALUES ("002","coast","Y")')
            db.commit()
        self.assertTrue(engine.weave(*self.args))
        packet = engine.load(self.dest/"result.json")
        summary = packet["station_census"]
        self.assertEqual(summary,dict(primary_rows=10,primary_keys=8,matched_keys=7,raw_join_rows=10,
                                      excess_rows=3,many_to_many=["002"],eligible_keys=5,unique_members=True))
        self.assertTrue(reconcile(*self.args))
        summary["eligible_keys"] = 8
        engine.save(self.dest/"result.json",packet)
        with self.assertRaisesRegex(ValueError,"联表基数"):
            reconcile(*self.args)

    def test_composite_key_sql_join_quarantines_conflicts_and_replays(self):
        self.values.write_bytes(b"site_id,visit_date,pm\n001,03,0\n001,04,12\n001,04,15\n"
                                b"001,05,16\n001,,5\nA|B,C,2\nA,B|C,7\n")
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE visits(s TEXT,d TEXT,zone TEXT)")
            db.executemany("INSERT INTO visits VALUES (?,?,?)", [
                ("A","B|C","north"),("001","04","west"),("001","03","east"),
                ("A|B","C","south"),("001","04","north"),("001","05","east"),("001",None,"east")])
            db.commit()
        engine.save(self.src/"case.json",dict(case_id="repeat-visits"))
        plan = dict(metric="PM2.5",unit="ug/m3",layers=[
            dict(file=self.values.name,key=["site_id","visit_date"],read="pm"),
            dict(file=self.db.name,table="visits",composite_key=["s","d"],group="zone")])
        engine.save(self.path,plan)
        self.assertTrue(engine.weave(*self.args))
        self.assertTrue(reconcile(*self.args))
        packet = engine.load(self.dest/"result.json")
        self.assertEqual(packet["status"],"completed")
        self.assertEqual(packet["uncertainty"],[])
        self.assertIn("多对多",str(packet["warnings"]))
        audit = packet["station_census"]
        self.assertEqual((audit["primary_keys"],audit["eligible_keys"],audit["raw_join_rows"]),(5,4,8))
        self.assertEqual(audit["many_to_many"],['["001","04"]'])
        lost = engine.load(self.dest/"exclusions.json")
        self.assertEqual(lost["rejected"]['["001","04"]'],["duplicate:1","duplicate:2","many_to_many"])
        self.assertEqual(lost["keyless"],[[1,5,[]],[2,7,[]]])
        with (self.dest/"members.csv").open(encoding="utf-8",newline="") as f:
            values = {tuple(json.loads(r["id"])):(r["stratum"],r["reading"]) for r in csv.DictReader(f)}
        self.assertEqual(values,{("001","03"):("east","0"),("001","05"):("east","16"),
                                 ("A","B|C"):("north","7"),("A|B","C"):("south","2")})
        self.assertIn("visit_date",(self.dest/"missing.csv").read_text("utf-8"))
        self.assertIn("同键冲突",(self.dest/"duplicates.csv").read_text("utf-8"))
        member = self.dest/"members.csv"
        member.write_bytes(member.read_bytes().replace(b'""03""',b'""04""'))
        with self.assertRaisesRegex(ValueError,"成员"):
            reconcile(*self.args)

    def test_composite_auto_discovery_pairing_and_key_validation(self):
        self.values.write_bytes(b"site_id,visit_date,pm\n001,01,2\n001,02,4\n002,01,8\n")
        ref = self.src/"later.csv"
        ref.write_bytes(b"site_id,visit_date,ret\n001,02,11\n002,01,10\n001,01,5\n")
        case = dict(case_id="repeat",composite_key=["site_id","visit_date"],unit="ppb",
                    soundings=[dict(wind_test="twin_t",airmatch=dict(file=ref.name,read="ret"))])
        plan = engine.infer_plan(case,"",self.src)
        self.assertEqual(plan["layers"],[dict(file="air.csv",key=case["composite_key"],read="pm")])
        engine.save(self.src/"case.json",case)
        engine.save(self.path,plan)
        self.assertTrue(engine.weave(*self.args))
        self.assertTrue(reconcile(*self.args))
        block = engine.load(self.dest/"result.json")["soundings"][0]
        self.assertEqual(block["profile_n"],3)
        self.assertEqual(block["wind_estimate"]["gap"],4)
        self.assertEqual(block["station_readings"]['["001","02"]'][2],11)
        plan["layers"].append(dict(file=ref.name,key="site_id",read="ret"))
        with self.assertRaisesRegex(ValueError,"主键列数"):
            engine.assemble(self.src,plan)
        for invalid in ([],["site_id","site_id"],["site_id",None],["site_id","bad_column"]):
            with self.subTest(key=invalid),self.assertRaisesRegex(ValueError,"主键"):
                engine.read_layer(self.src,dict(file="air.csv",key=invalid))

    def test_auto_and_digest_recover_visit_keys_and_measure_unit(self):
        self.db.unlink()
        self.values.write_bytes(b"site_id,visit_date,pm,unit\n01,01,7,ug/m3\n01,02,4,ug/m3\n")
        (self.src/"zone.csv").write_bytes(b"site_id,visit_date,zone\n01,02,B\n01,01,A\n")
        engine.save(self.src/"case.json",dict(case_id="time"))
        work = self.path.parent/"work"
        for mode in ("digest","--auto"):
            run = subprocess.run([sys.executable,"-B",engine.__file__,mode,"--input",self.src,
                                  "--work",work,"--output",self.dest],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
            if mode=="digest":
                starter = engine.load(work/"plan.starter.json")
                self.assertFalse(self.dest.exists())
                self.assertEqual(starter["unit"],"ug/m3")
                self.assertTrue(all(layer["key"]==["site_id","visit_date"] for layer in starter["layers"]))
        self.assertEqual(starter,engine.load(work/"weave.json"))
        self.assertTrue(reconcile(work/"weave.json",self.src,self.dest))
        self.assertEqual(engine.load(self.dest/"result.json")["station_census"]["eligible_keys"],2)
        inferred = engine.infer_plan({"layers":starter["layers"]},"",self.src)
        self.assertEqual((inferred["unit"],inferred["metric"]),("ug/m3","pm"))

    def test_mirror_missing_keys_is_warning_and_three_steps_exit_zero(self):
        self.values.write_bytes(b"site_id,visit_date,pm\n01,02,0\n01,03,7\n03,01,10\n")
        (self.src/"copy.csv").write_bytes(b"site_id,visit_date,pm\n01,03,7\n01,02,0\n")
        case = dict(case_id="low-friction",key=["site_id","visit_date"],unit="ppb")
        engine.save(self.src/"case.json",case)
        work = self.path.parent/"work"
        plan = work/"plan.starter.json"
        script = Path(engine.__file__)
        for cmd in ([script,"digest","--input",self.src,"--work",work,"--output",self.dest],
                    [script,"build",plan,self.src,self.dest],[script.with_name("ledger_echo.py"),plan,self.src,self.dest]):
            run = subprocess.run([sys.executable,"-B","-S",*cmd],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
        data = engine.load(self.dest/"result.json")
        self.assertEqual(data["status"],"completed")
        self.assertEqual(data["output_contract_check"]["needs_agent_mapping"],[])
        self.assertIn("镜像键集",str(data["warnings"]))
        self.assertIn("geometry-only",str(data["warnings"]))
        self.assertEqual(data["station_census"]["eligible_keys"],2)

    def test_verify_cli_pending_mapping_is_not_a_failed_replay(self):
        engine.save(self.src/"case.json",dict(case_id="pm-pending",
            output_contract={"required_fields":["field_note"],"allowed_files":[]}))
        build = [sys.executable,"-B","-S",engine.__file__,"build",*self.args]
        created = subprocess.run(build,capture_output=True)
        self.assertEqual(created.returncode,0,created.stderr)
        check = [sys.executable,"-B","-S",Path(engine.__file__).with_name("ledger_echo.py"),*self.args]
        run = subprocess.run(check,capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertIn(b"field_note",run.stderr)
        packet = engine.load(self.dest/"result.json")
        self.assertEqual(packet["status"],"partial")
        self.assertEqual(packet["output_contract_check"]["needs_agent_mapping"],["field_note"])
        (self.dest/"members.csv").unlink()
        self.assertNotEqual(subprocess.run(check,capture_output=True).returncode,0)

    def test_reproduce_to_fresh_directory_and_private_scope(self):
        engine.save(self.src/"case.json",{"case_id":"restricted","output_contract":{
                    "allowed_files":["joined.csv","report.md"],"required_files":["joined.csv","report.md"]}})
        self.assertTrue(engine.weave(*self.args))
        runner = self.path.parent/"reflight_stations.py"
        self.assertTrue(runner.is_file())
        self.assertEqual({p.name for p in self.dest.iterdir()},{"joined.csv","report.md"})
        replay = self.path.parent/"second"
        work = self.path.parent/"replay"
        root = Path(engine.__file__).resolve().parents[1]
        process = subprocess.run([sys.executable,"-B",runner,"--skill-dir",root,"--input",self.src,
                                  "--work",work,"--output",replay],capture_output=True,cwd=self.path.parent)
        self.assertEqual(process.returncode,0,process.stderr)
        self.assertEqual({p.name for p in replay.iterdir()},{"joined.csv","report.md"})
        for name in ("joined.csv","report.md"):
            self.assertEqual((replay/name).read_bytes(),(self.dest/name).read_bytes())
        self.assertTrue((work/"result.json").is_file())

    def test_automatic_bounds_filter_and_input_key_preservation(self):
        plan = engine.infer_plan({"case_id":"bounded","bounds":[0,20]},"",self.src)
        self.assertEqual(plan["bounds"],[0,20])
        kept,removed,_ = engine.assemble(self.src,plan)
        self.assertIn("001",kept)
        self.assertEqual(str(kept["001"][1]),"0")
        self.assertIn("invalid:1",removed["rejected"]["005"])

    def sounding(self,rows,profiles,completed=True):
        self.values.write_bytes(("site,zone,reading,other\n"+rows).encode())
        engine.save(self.src/"case.json",{"case_id":"soundings"})
        plan = dict(metric="Ozone",unit="ppb",soundings=profiles,
                    layers=[dict(file="air.csv",key="site",read="reading",group="zone")])
        engine.save(self.path,plan)
        self.assertEqual(engine.weave(*self.args),completed)
        self.assertEqual(reconcile(*self.args),completed)
        return engine.load(self.dest/"result.json")["soundings"]

    def test_crosswind_and_sector_families(self):
        rows = "".join(f"{g}{i},{g},{v},0\n" for g,values in (
                        ("A",[1,2,3,4,8]),("B",[2,3,4,5,6]),("C",[7,8,9,10,11])) for i,v in enumerate(values))
        profiles = [dict(wind_test="crosswind_"+s,airmass_order=["A","B"]) for s in ("welch","pooled","rank")]
        profiles.extend(dict(wind_test="sector_"+s) for s in ("welch","pooled","rank"))
        runs = self.sounding(rows,profiles)
        for block in runs[:3]:
            fit = block["wind_estimate"]
            self.assertAlmostEqual(fit["gap"],-.4)
            self.assertEqual((block["profile_n"],len(block["left_at_station"])),(10,5))
            self.assertGreater(fit["half_span"],0)
            self.assertLess(fit["hedges_g"],0)
        for block in runs[3:]:
            pairs = block["wind_estimate"]["sector_pairs"]
            self.assertEqual(len(pairs),3)
            self.assertTrue(all(p["probability"]<=p["holm"]<=1 for p in pairs))
        self.assertNotIn("{'",(self.dest/"report.md").read_text("utf-8"))
        self.assertIn("总体口径",(self.dest/"network_climatology.svg").read_text("utf-8"))

    def test_keyed_pairs_separate_marginal_gap_and_figure(self):
        (self.src/"return.csv").write_bytes(b"station,y\nz,70\nc,19\na,11\nb,15\n")
        second = dict(file="return.csv",key="station",read="y")
        profiles = [dict(wind_test=code,airmatch=second) for code in ("twin_t","twin_signed")]
        blocks = self.sounding("a,west,10,0\nb,west,12,0\nc,west,14,0\nd,west,100,0\n",profiles)
        for block in blocks:
            self.assertEqual(block["profile_n"],3)
            self.assertEqual(block["wind_estimate"]["gap"],3)
            self.assertEqual(block["margin_gap"],-5.25)
            self.assertEqual(set(block["left_at_station"]),{"d","z"})
            self.assertNotIn('data-station="d"',(self.dest/block["chart"]).read_text("utf-8"))
            self.assertEqual(block["station_readings"]["c"],["west",14,19])
        self.assertIn("边缘均值差",(self.dest/"report.md").read_text("utf-8"))

    def test_continuous_covariate_leverage_and_missing(self):
        rows = "".join(f"{i},coast,{y},{x}\n" for i,(x,y) in enumerate(
            [(1,4),(2,5),(3,8),(4,8),(5,11),(6,13),(7,15),(8,17),(80,121),("ND",1)]))
        profiles = [dict(wind_test=code,airmatch="other") for code in ("coflow_pearson","coflow_spearman","windline_ols")]
        blocks = self.sounding(rows,profiles)
        for block in blocks:
            self.assertEqual(block["profile_n"],9)
            self.assertIn("9",block["left_at_station"])
        fit = blocks[-1]["wind_estimate"]
        self.assertEqual(fit["high_leverage"],["8"])
        self.assertEqual(len(fit["refit_members"]),8)
        self.assertAlmostEqual(sum(fit["residuals"].values()),0)
        self.assertNotAlmostEqual(fit["gap"],fit["wind_refit"]["gap"])

    def test_occurrence_exact_chi_and_zero_cell(self):
        rows = "".join(f"{g}{i},{g},{int(i<n)},0\n" for g,n in (("A",12),("B",8)) for i in range(20))
        profiles = [dict(wind_test="occurrence_"+s,event_mark=1) for s in ("fisher","chi")]
        for block in self.sounding(rows,profiles):
            fit = block["wind_estimate"]
            self.assertAlmostEqual(fit["odds_ratio"],2.25)
            self.assertAlmostEqual(fit["risk_difference"],.2)

    def test_sparse_chi_stops_but_fisher_preserves_event_counts(self):
        rows = "a,A,1,0\nb,A,1,0\nc,B,0,0\nd,B,1,0\n"
        runs = self.sounding(rows,[dict(wind_test="occurrence_fisher"),dict(wind_test="occurrence_chi")],False)
        self.assertIsNone(runs[0]["wind_estimate"]["odds_ratio"])
        self.assertGreater(runs[0]["wind_estimate"]["probability"],0)
        self.assertIn("稀疏",runs[1]["wind_estimate"]["hold_reason"])
        self.assertNotIn("probability",runs[1]["wind_estimate"])

    def test_independent_science_replay_without_hashes(self):
        from ledger_echo import check_science
        rows = "a,A,11,8\nb,A,18,10\nc,B,9,4\nd,B,10,9\ne,B,20,ND\n"
        self.sounding(rows,[dict(wind_test="twin_t",airmatch="other")])
        packet,archive,chart = (self.dest/n for n in ("result.json","airmass_soundings.json","tracks.svg"))
        sheet = self.dest/"stats.json"
        baseline = [p.read_bytes() for p in (packet,archive,chart,sheet)]
        self.assertTrue(check_science(*self.args))
        for change in ("gap","probability","half_span","profile_n","chart","mean","sheet"):
            with self.subTest(change=change):
                payload = engine.load(packet)
                test = payload["soundings"][0]
                if change=="chart":
                    chart.write_bytes(baseline[2].replace(b'data-station="d"',b'data-station="e"'))
                elif change=="profile_n":
                    test["profile_n"] += 1
                elif change=="sheet":
                    payload["metrics"]["mean"] += 1
                    engine.save(sheet,payload["metrics"])
                elif change=="mean":
                    payload["comparisons"][0]["full"]["avg"] += 1
                else:
                    test["wind_estimate"][change] += .01
                engine.save(packet,payload)
                engine.save(archive,payload["soundings"])
                with self.assertRaises(ValueError):
                    check_science(*self.args)
                for path,raw in zip((packet,archive,chart,sheet),baseline):
                    path.write_bytes(raw)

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
