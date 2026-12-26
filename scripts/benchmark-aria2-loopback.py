"""Optional local-only aria2 CLI/Galaxy wrapper comparison. No network targets or media.
This benchmark verifies file integrity; timings are descriptive, never a release threshold.
"""
import argparse,hashlib,json,os,re,shutil,statistics,subprocess,sys,tempfile,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'local-engine'))
from aria2_transfer import Aria2TransferOptions,Aria2TransferSession,build_aria2_command
BODY=hashlib.shake_256(b'Galaxy-R14-benchmark-owned-fixture').digest(8*1024*1024)
SHA=hashlib.sha256(BODY).hexdigest()
reqs=[]
class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*_): pass
    def do_GET(self):
        r=self.headers.get("Range",""); m=re.fullmatch(r"bytes=(\d+)-(\d*)",r)
        start=int(m[1]) if m else 0; end=int(m[2]) if m and m[2] else len(BODY)-1
        if start>=len(BODY): self.send_error(416);return
        end=min(end,len(BODY)-1); reqs.append((start,end))
        self.send_response(206 if m else 200)
        if m: self.send_header('Content-Range',f'bytes {start}-{end}/{len(BODY)}')
        self.send_header('Content-Length',str(end-start+1));self.send_header('Accept-Ranges','bytes');self.end_headers()
        try:
            for p in range(start,end+1,65536):
                self.wfile.write(BODY[p:min(p+65536,end+1)]);time.sleep(.003)
        except (BrokenPipeError,ConnectionResetError): pass
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--aria2', type=Path, default=shutil.which('aria2c'));args=parser.parse_args()
if not args.aria2 or not args.aria2.is_file(): parser.error('A local aria2c executable is required')
binary=args.aria2.resolve()
os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
os.environ.update(NO_PROXY='localhost,127.0.0.1',no_proxy='localhost,127.0.0.1')
server=ThreadingHTTPServer(('127.0.0.1',0),Fixture);threading.Thread(target=server.serve_forever,daemon=True).start()
url=f'http://127.0.0.1:{server.server_port}/fixture.bin';out=[]
try:
    with tempfile.TemporaryDirectory() as temp:
        for conn in [1,4]:
            for repeat in range(3):
                for mode in (['aria2','Galaxy'] if repeat%2==0 else ['Galaxy','aria2']):
                    d=Path(temp)/f'{conn}-{repeat}-{mode}';d.mkdir();options=Aria2TransferOptions(url,d,'fixture.bin',connections=conn,sha256=SHA,max_attempts=1)
                    before=len(reqs);t=time.perf_counter()
                    if mode=='aria2':
                        p=subprocess.run(build_aria2_command(binary,options),capture_output=True,timeout=20);assert p.returncode==0,p.stderr
                    else:
                        s=Aria2TransferSession(binary,options);s.start();s.join(20);assert s.state=='completed',s.snapshot()
                    elapsed=time.perf_counter()-t
                    actual=(d/'fixture.bin').read_bytes();assert actual==BODY
                    rec=dict(mode=mode,connections=conn,repeat=repeat+1,seconds=round(elapsed,4),bytes=len(actual),sha256=hashlib.sha256(actual).hexdigest(),requests=reqs[before:]);out.append(rec);print(json.dumps(rec),flush=True)
                    (d/'fixture.bin').unlink()
        for mode in ['aria2','Galaxy']:
            d=Path(temp)/f'bad-{mode}';d.mkdir();options=Aria2TransferOptions(url,d,'fixture.bin',connections=1,sha256='a'*64,max_attempts=1)
            if mode=='aria2':
                p=subprocess.run(build_aria2_command(binary,options),capture_output=True,timeout=20);assert p.returncode!=0;state=f'exit {p.returncode}'
            else:
                s=Aria2TransferSession(binary,options);s.start();s.join(20);assert s.state=='failed',s.snapshot();state=s.state
            print(json.dumps(dict(mode=mode,wrong_sha_state=state)),flush=True)
    med={f'{m}-{c}':statistics.median(x['seconds'] for x in out if x['mode']==m and x['connections']==c) for m in ['aria2','Galaxy'] for c in [1,4]}
    print(json.dumps(dict(median_seconds=med,scope='single cloud loopback, shared engine and same command; no external throughput claim')),flush=True)
finally:server.shutdown();server.server_close()
