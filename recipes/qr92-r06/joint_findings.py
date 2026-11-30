"""Capture the same acceptance verdict and discrepancies used by the native report writer."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


def collect(calculator,path):
    sys.path.insert(0,str(calculator.resolve()))
    from config_io import decode_config
    from joint_simulation_report import _archived_design_bundle,_joint_review
    record=json.loads((path/'joint-record.json').read_text(encoding='utf-8-sig'))
    bundle,issue=_archived_design_bundle(record,path)
    if issue:raise ValueError('原生设计快照 '+issue)
    spec=decode_config(bundle['base_spec'])
    review=_joint_review(record,spec,bundle,record.get('circuit',{}).get('evidence'),issue)
    data=dict(record_sha256=hashlib.sha256((path/'joint-record.json').read_bytes()).hexdigest(),
              verdict=review['verdict'],exceeded=review['exceeded'],review_rows=review['review_rows'],
              pending=review['pending'],workflow=review['workflow'],rows=review['acceptance']['rows'])
    (path/'engineering-findings.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(data['verdict'],len(data['exceeded']),data['pending'],len(data['review_rows']),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('calculator',type=Path);p.add_argument('joint',type=Path)
    a=p.parse_args();collect(a.calculator,a.joint)
