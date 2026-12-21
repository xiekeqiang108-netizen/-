import os,sys,subprocess,tempfile,time,json,socket,secrets
from pathlib import Path
import httpx
with tempfile.TemporaryDirectory(prefix='udf-s02-real-http-') as root:
    token=secrets.token_urlsafe(32)
    env=dict(os.environ,UDF_RUNTIME_ROOT=root,UDF_OWNER_TOKEN=token,UDF_ENABLE_SCHEDULER='0')
    with socket.socket() as s:
        try:s.bind(('127.0.0.1',8000))
        except OSError:print('BLOCKED: port unavailable');sys.exit(2)
    p=subprocess.Popen([sys.executable,'-m','app.serve'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    try:
        with httpx.Client(base_url='http://127.0.0.1:8000',trust_env=False,timeout=2) as c:
            for i in range(60):
                if p.poll() is not None:raise RuntimeError('server exited before ready')
                try:
                    r=c.get('/api/health');break
                except httpx.TransportError:time.sleep(.2)
            else:raise RuntimeError('local listener not ready')
            results={'anonymous':r.status_code,'owner':c.get('/api/health',auth=('owner',token)).status_code,'foreign_host':c.get('/api/health',auth=('owner',token),headers={'Host':'evil.invalid:8000'}).status_code,'forwarded':c.get('/api/health',auth=('owner',token),headers={'X-Forwarded-For':'127.0.0.1'}).status_code,'cross_origin':c.post('/api/projects',auth=('owner',token),headers={'Origin':'http://evil.invalid'},json={}).status_code,'no_store':c.get('/api/health',auth=('owner',token)).headers.get('cache-control')}
            assert results=={'anonymous':401,'owner':200,'foreign_host':403,'forwarded':403,'cross_origin':403,'no_store':'no-store'},results
            print(json.dumps(results,indent=2)); print('PASS: real Linux loopback HTTP via app.serve')
    finally:
        if p.poll() is None:p.terminate()
        try:out,_=p.communicate(timeout=8)
        except subprocess.TimeoutExpired:p.kill();out,_=p.communicate(timeout=4)
        print('server exit:',p.returncode)
        print(out.replace(token,'[REDACTED]')[-3000:])
