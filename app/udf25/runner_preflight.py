"""Local read-only readiness probe for a specific preinstalled image.
Does not pull/build images, start containers, access project data, or consume grants.
"""
import argparse
import json
import re
import tempfile
from pathlib import Path
from .isolated_runner import LocalDocker


def probe(image_id):
    if not isinstance(image_id,str) or not re.fullmatch(r'sha256:[0-9a-f]{64}',image_id):
        raise ValueError('Expected local image ID, not tag or repository digest')
    status='local_engine_or_image_unverified'
    try:
        with tempfile.TemporaryDirectory(prefix='udf-r10c-preflight-') as tmp:
            docker=LocalDocker(Path(tmp))
            docker.preflight({'image_id':image_id})
            status='linux_engine_and_image_metadata_observed'
    except Exception:
        pass
    return dict(protocol='r10c-preflight-v1',image_id=image_id,status=status,
                image_pulled=False,container_started=False,authorization_consumed=False,
                actual_isolation_verified=False,acceptance_allowed=False)


def main():
    p=argparse.ArgumentParser(description='Read-only local Docker image readiness probe')
    p.add_argument('--image-id',required=True);a=p.parse_args()
    try: result=probe(a.image_id)
    except ValueError as e:p.error(str(e))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['status']=='linux_engine_and_image_metadata_observed' else 2

if __name__=='__main__': raise SystemExit(main())
