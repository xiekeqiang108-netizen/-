import unittest, tempfile, zipfile, json
from pathlib import Path
from app.udf25.local_preflight import build_report

class Handoff(unittest.TestCase):
    def test_read_only_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            z=Path(d)/'source.zip'; out=Path(d)/'report.json'
            with zipfile.ZipFile(z,'w') as f:
                f.writestr('app.py','raise RuntimeError("must not execute")\n@app.get("/test")\ndef route(): pass\n')
            old=z.read_bytes(); r=build_report(z,out)
            self.assertEqual(z.read_bytes(),old)
            self.assertFalse(r['integration_approved'])
            self.assertEqual(len(r['route_candidates']),1)
            report=out.read_bytes()
            with self.assertRaises(FileExistsError): build_report(z,out)
            self.assertEqual(report,out.read_bytes())
    def test_bad_archive(self):
        with tempfile.TemporaryDirectory() as d:
            z=Path(d)/'bad.zip'; out=Path(d)/'report.json'
            with zipfile.ZipFile(z,'w') as f: f.writestr('../bad.py','pass')
            with self.assertRaises(ValueError): build_report(z,out)
            self.assertFalse(out.exists())
    def test_wrong_output_type(self):
        with tempfile.TemporaryDirectory() as d:
            z=Path(d)/'source.zip'; z.touch()
            with self.assertRaises(ValueError): build_report(z,z)

if __name__=='__main__': unittest.main()
