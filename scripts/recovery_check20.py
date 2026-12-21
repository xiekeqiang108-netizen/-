"""Run the trusted UDF recovery tests only, on pytest's temporary runtime."""
import json
from pathlib import Path
import platform
import sys
import tempfile
import xml.etree.ElementTree as ET
from .test_supervisor import run_process, evidence_matches

TESTS = ['tests/test_'+name+'.py' for name in (
    'recovery20h','v44','v29','close35_19_restore','close35_19_preflight_zh',
    'udf25_r10a','close35_s02')]


def main():
    root = Path(__file__).resolve().parents[1]
    out = Path(tempfile.mkdtemp(prefix='udf-recovery-'))
    print('Evidence:',out,flush=True)
    base = [sys.executable,'-m','pytest','-q',*TESTS]
    summary = dict(build=json.loads((root/'BUILD_INFO.json').read_text(encoding='utf-8'))['build'],
                   platform=platform.system(), python=platform.python_version(),
                   synthetic_only=True, production_ready=False, verified=False)
    try:
        discovery = run_process(base+['--collect-only'],root,out/'collection.log',120)
        summary['discovery']=discovery
        if discovery['status']!='passed' or not discovery['cleanup_confirmed']:
            return 1
        ids=[line.strip().replace('\\','/') for line in (out/'collection.log').read_text(encoding='utf-8',errors='replace').splitlines()
             if line.startswith(('tests/', 'tests\\')) and '::' in line]
        if len(set(ids))!=len(ids) or set(n.split('::')[0] for n in ids)!=set(TESTS):
            return 1
        xml=out/'cases.xml'
        run=run_process(base+['--junitxml='+str(xml)],root,out/'test.log',300)
        summary.update(expected=len(ids),run=run)
        if run['status']!='passed' or not run['cleanup_confirmed']:
            return 1
        cases=ET.parse(xml).findall('.//testcase')
        summary['passed']=sum(not any(c.find(t) is not None for t in ('failure','error','skipped')) for c in cases)
        summary['verified']=len(ids)==len(cases)==summary['passed'] and evidence_matches(cases,ids)
        return 0 if summary['verified'] else 1
    finally:
        (out/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
        print('PASS' if summary['verified'] else 'NOT VERIFIED',out/'summary.json')


if __name__=='__main__':
    sys.exit(main())
