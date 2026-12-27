import io, json, sys, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from flight_io import air_space, load_json
from part_witness import audit_quotes, packets, speech_plan
from slide_suture import launch
from test_cirrus import real_deck


class Evidence(unittest.TestCase):
    def setUp(self):
        directory = air_space()
        self.root = directory.__enter__()
        self.addCleanup(directory.__exit__,None,None,None)
        self.inbox = self.root/"input"
        self.inbox.mkdir()
        self.source = self.inbox/"readings.txt"
        self.quote = "基线回收率为 93.6% 而新方法产率为 85%，偏差 −2.4 μg/m³。"
        self.source.write_bytes(self.quote.encode())

    def audit(self, **changes):
        entry = dict(metric="回收率",value=93.6,unit="%",quote=self.quote)
        entry.update(changes)
        return audit_quotes(dict(source=self.source.name,source_page=1,claims=[entry]),self.inbox)[0]

    def test_metric_unit_and_sign_binding(self):
        self.assertEqual(self.audit()["match"],"exact")
        self.assertEqual(self.audit(metric="产率",value="85%")["match"],"exact")
        self.assertEqual(self.audit(metric="偏差",value=-2.4,unit="µg/m³")["match"],"exact")
        for expected,claim in [("metric_mismatch",dict(value=85)),
                               ("metric_mismatch",dict(value=85,quote="回收率达到 85%")),
                               ("metric_mismatch",dict(value=85,quote="85%")),
                               ("unit_mismatch",dict(unit="mg")),
                               ("sign_mismatch",dict(metric="偏差",value=2.4,unit="μg/m³"))]:
            with self.subTest(claim=claim), self.assertRaisesRegex(ValueError,expected):
                self.audit(**claim)
        self.quote = "回收率 93.6%，产率 85%。"
        self.source.write_bytes(self.quote.encode())
        with self.assertRaisesRegex(ValueError,"metric_mismatch"):
            self.audit(value=85)
        legacy = dict(source=self.source.name,quote=self.quote,words="**回收率** 85%")
        with self.assertRaisesRegex(ValueError,"metric_mismatch"):
            audit_quotes(dict(quotes=[legacy]),self.inbox)
        self.quote = "回收率与产率分别为 93.6% 和 85%。"
        self.source.write_bytes(self.quote.encode())
        self.assertEqual(self.audit(metric="产率",value=85)["match"],"exact")
        with self.assertRaisesRegex(ValueError,"metric_mismatch"):
            self.audit(metric="回收率",value=85)

    def test_paraphrase_retained_and_fabricated_number_blocked(self):
        self.assertTrue(self.audit(quote="实验得到的回收率约为93.6%。")["review_required"])
        row = audit_quotes(dict(quotes=[dict(source=self.source.name,quote="回收率较高")]),self.inbox)[0]
        self.assertEqual(row["match"],"unverified_warning")
        with self.assertRaisesRegex(ValueError,"缺少指定引文依据"):
            audit_quotes(dict(quotes=[dict(source=self.source.name,quote="回收率为 93.9%")]),self.inbox)

    def test_reordered_notes_timing_and_residual_values_are_soft(self):
        (self.inbox/"base.pptx").write_bytes(real_deck())
        (self.inbox/"case.json").write_bytes(b'{"case_id":"proof-187"}')
        entry = dict(metric="回收率",value=93.6,unit="%",source=self.source.name,quote="回收率约为93.6%")
        job = dict(basis="base.pptx",target_minutes=10,order=[3,1,2],claims=[entry],edits=[
            dict(page=1,shape=4,series=1,point=2,value=12),
            dict(page=3,notes="起始页仍记有 8"),
            dict(page=2,notes="温"*200+" word"*135)])
        plan,out = self.root/"suture.json",self.root/"out"
        plan.write_bytes(json.dumps(job).encode())
        with patch("part_witness.shutil.which",return_value=None):
            self.assertEqual(launch(plan,self.inbox,out),0)
        report = load_json(out/"result.json")
        self.assertEqual(report["exceptions"],[])
        self.assertEqual(report["status"],"completed")
        warnings = "\n".join(report["warnings"])
        for label in ("第 1 页讲稿残留旧值 8","第 2 页正文残留旧值 8","演讲时长","unverified_warning"):
            self.assertIn(label,warnings)
        data = load_json(out/"evidence_map.json")
        self.assertTrue(data["quotes"][0]["review_required"])
        plan = load_json(out/"slide_plan.json")
        self.assertEqual(plan["target_seconds"],600)
        self.assertEqual(plan["slides"][2]["estimated_seconds"],120)
        self.assertEqual(plan["slides"][0]["title"],"Prior ozone survey")
        notes = (out/"speaker_notes.md").read_text("utf8")
        self.assertLess(notes.index("起始页"),notes.index("温温"))

    def test_unchanged_notes_included_without_creating_missing_notes(self):
        package = packets(io.BytesIO(real_deck()))
        before = package.copy()
        plan,notes = speech_plan(package,{},set(),[])
        self.assertEqual([s["basis"] for s in plan["slides"]],["slide","slide","notes"])
        self.assertIn("West site",notes)
        self.assertEqual(before,package)
