"""只读声明、失败回执与跨进程回放。所有用例关闭外部渲染。"""
import sys
sys.dont_write_bytecode = True

import io
import json
import os
import subprocess
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import flight_io as flight
import frame_bailiff as gate
import layout_compass as compass
import sounding_atlas as atlas


class FlightContext(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = stack.enter_context(flight.air_space())
        stack.enter_context(patch.dict(os.environ,PATH="",PYTHONUTF8="1"))
        self.inbox,self.work,self.out = (self.root/k for k in ("input","work","output"))
        self.inbox.mkdir()
        self.work.mkdir()
        self.case = self.inbox/"case.json"
        self.plan = self.work/"fit.json"
        self.args = ["--input",str(self.inbox),"--work",str(self.work),"--output",str(self.out)]

    def test_snapshot_and_identifier_priority(self):
        observation = self.inbox/"站点.csv"
        observation.write_bytes(b"East,7\n")
        files = flight.sources(self.inbox)
        case,task,warnings = flight.input_context(self.inbox)
        self.assertEqual(task,"")
        self.assertEqual(case,{"case_id":"auto-"+flight.fingerprint(files)[:8]})
        self.assertEqual(len(warnings),3)
        other = self.root/"copy"
        other.mkdir()
        (other/observation.name).write_bytes(observation.read_bytes())
        self.assertEqual(flight.input_context(other)[0],case)
        observation.write_bytes(b"East,8\n")
        self.assertNotEqual(flight.input_context(self.inbox)[0],case)
        for payload,expected in ((dict(case_id="A",id="B",task_id="C"),"A"),
                                 (dict(case_id="  ",id="B",task_id="C"),"B"),
                                 (dict(task_id="C"),"C")):
            self.case.write_bytes(json.dumps(payload).encode())
            self.assertEqual(flight.input_context(self.inbox)[0]["case_id"],expected)

    def test_broken_declaration_refused_before_inference_and_verification(self):
        for body in (b"{",b"[]",b"null",b'{"id":"A","id":"B"}',
                     b'{"output_contract":{"files":[],"files":[]}}',b'{"n":NaN}'):
            with self.subTest(body=body), redirect_stderr(io.StringIO()) as err:
                self.case.write_bytes(body)
                self.assertEqual(flight.discover(compass.infer_plan,self.args),2)
                self.assertEqual(flight.run_cli(compass.execute,self.plan,self.inbox,self.work,self.out),2)
                self.assertEqual(flight.run_cli(flight.verify_cli,self.args),2)
                with patch.object(sys,"argv",["frame_bailiff.py","--sonde-return",*self.args]):
                    self.assertEqual(flight.run_cli(gate.second_pass),2)
                self.assertIn("case.json",err.getvalue())
                self.assertFalse(self.out.exists())
                self.assertFalse((self.work/flight.STARTER).exists())

    def test_open_contract_is_invalid_when_build_or_review_fails(self):
        self.plan.write_bytes(b'{"canvas":"missing.pptx"}')
        self.assertEqual(compass.execute(self.plan,self.inbox,self.work,self.out),2)
        case,_,_ = flight.input_context(self.inbox)
        packet = flight.verify_delivery(case,self.inbox,self.out,self.work)
        self.assertTrue(packet["uncertainty"])
        self.assertFalse(packet["contract_valid"])
        for status,notes in (("failed",[]),("partial",[]),("completed",["连续原文未命中"])):
            packet = dict(case_id=case["case_id"],status=status,uncertainty=notes)
            self.assertFalse(flight.evidence(case,self.out,packet)[0])
            flight.close_case(case,self.out,packet,self.plan,self.inbox,work=self.work)
            self.assertFalse(packet["contract_valid"])
            self.assertEqual(flight.verify_status(case,packet),2)
            self.assertNotEqual(packet["status"],"completed")

    def replay(self,spec):
        before = flight.sources(self.inbox)
        self.plan.write_bytes(json.dumps(spec).encode())
        code = compass.execute(self.plan,self.inbox,self.work,self.out)
        packet = flight.load_json(self.out/"result.json")
        self.assertEqual(code,0,packet["uncertainty"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(flight.verify_cli(self.args),0)
            with patch.object(sys,"argv",["frame_bailiff.py","--sonde-return",*self.args]):
                self.assertEqual(gate.second_pass(),0)
        replay = self.root/"replay-output"
        args = [sys.executable,"-B",self.out/"reproduce.py","--skill-dir",ROOT,"--input",self.inbox,
                "--work",self.root/"replay-work","--output",replay]
        proc = subprocess.run(args,capture_output=True,cwd=self.root,timeout=15)
        self.assertEqual(proc.returncode,0,proc.stderr.decode("utf-8","replace"))
        name = packet["product"]
        self.assertEqual((self.out/name).read_bytes(),(replay/name).read_bytes())
        self.assertEqual(flight.sources(self.inbox),before)
        return packet

    @unittest.skipUnless(compass.Presentation,"需要 python-pptx")
    def test_digest_build_review_replay_without_case_or_task(self):
        doc = compass.Presentation()
        page = doc.slides.add_slide(doc.slide_layouts[0])
        page.shapes.title.text = "Winter ozone survey"
        doc.save(self.inbox/"source.pptx")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(flight.discover(compass.infer_plan,self.args),0)
        report = flight.read_text(self.work/"digest.md")
        packet = self.replay(flight.load_json(self.work/flight.STARTER))
        self.assertRegex(packet["case_id"],r"^auto-[0-9a-f]{8}$")
        for marker in ("case.json","task.md",packet["case_id"]):
            self.assertIn(marker,report)
            self.assertIn(marker,str(packet["warnings"]))

    @unittest.skipUnless(compass.Presentation,"需要 python-pptx")
    def test_replay_migration_with_original_notes(self):
        self.case.write_bytes(b'{"id":"WIND-23"}')
        (self.inbox/"task.md").write_bytes("保留旧稿与讲稿。".encode())
        doc = compass.Presentation()
        doc.save(self.inbox/"target.pptx")
        page = doc.slides.add_slide(doc.slide_layouts[1])
        page.shapes.title.text = "Winter observations"
        page.placeholders[1].text = "East station"
        page.notes_slide.notes_text_frame.text = "Sampling at local noon."
        doc.save(self.inbox/"source.pptx")
        packet = self.replay(dict(canvas="target.pptx",prior="source.pptx"))
        self.assertEqual(packet["case_id"],"WIND-23")
        self.assertEqual(packet["sounding_trace"][0]["wind_note"],"Sampling at local noon.")

    @unittest.skipUnless(compass.Presentation,"需要 python-pptx")
    def test_replay_paper_with_new_native_workbook(self):
        self.case.write_bytes(b'{"task_id":"PAPER-37"}')
        compass.Presentation().save(self.inbox/"target.pptx")
        excerpt = "Winter ozone differences were East -3 ppb, West 7 ppb."
        with atlas.pdf_engine().open() as paper:
            paper.new_page().insert_text((35,45),excerpt)
            paper.save(self.inbox/"paper.pdf")
        row = dict(pressure_level=1,core_sample=excerpt,heading="Winter ozone differences",
                   airframe="chart",chart=dict(categories=["East","West"],values=[-3,7],unit="ppb"))
        packet = self.replay(dict(canvas="target.pptx",sounding="paper.pdf",radiosonde=[row],
                                  product="talk/ozone.pptx"))
        self.assertEqual(packet["case_id"],"PAPER-37")
        self.assertEqual(len(packet["sounding_trace"][0]["sonde_bytes"]),1)
