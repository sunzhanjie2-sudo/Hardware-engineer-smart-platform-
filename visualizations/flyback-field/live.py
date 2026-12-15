"""Read-only, local HTTP bridge to the installed calculator; no external web dependencies."""
import argparse
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
from urllib.parse import parse_qs, urlsplit
import webbrowser

from engine_bridge import HERE, file_stamp, fingerprint, load_project, project_files, solve

PAGE = HERE / "反激能量场.html"


@lru_cache(maxsize=12)
def digest(path, stamp):
    return fingerprint(path)


class Library:
    def __init__(self, project):
        doc=PAGE.read_text(encoding="utf8")
        data=json.loads(doc.split('<script id="film-data" type="application/json">',1)[1].split("</script>",1)[0])
        self.baseline={k:v["baselineHash"] for k,v in data["projects"].items()}
        self.override={}
        self.first="qr"
        if project:
            p=project.resolve(strict=True)
            spec,_=load_project(str(p),file_stamp(p))
            self.first="qr" if spec["topology"]=="QR-FLYBACK" else "pwm"
            self.override[self.first]=p

    def state(self,key):
        if key not in self.baseline:
            raise ValueError("未识别的工程")
        path=self.override.get(key)
        if not path:
            archive,editable=project_files(key)
            path=archive if digest(editable,file_stamp(editable))==self.baseline[key] else editable
        stamp=file_stamp(path)
        spec,source=load_project(str(path),stamp)
        expected="QR-FLYBACK" if key=="qr" else "FLYBACK"
        if spec["topology"]!=expected:
            raise ValueError("已保存工程的拓扑变更。请用该 JSON 重新启动实时计算。")
        return spec,source,source["sha256"]

    @lru_cache(maxsize=36)
    def cycle(self,key,stamp,controls):
        spec,source,current=self.state(key)
        if current!=stamp:
            raise ValueError("求解前工程已更新，请重试。")
        return solve(spec,dict(controls),key,source)


def handlers(library):
    class Handler(BaseHTTPRequestHandler):
        def send(self,status,body,ctype):
            self.send_response(status)
            self.send_header("Content-Type",ctype)
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass

        def payload(self,status,data):
            self.send(status,json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode(),"application/json; charset=utf-8")

        def do_GET(self):
            url=urlsplit(self.path)
            if url.path=="/":
                self.send(200,PAGE.read_bytes(),"text/html; charset=utf-8")
            elif url.path=="/api/state":
                try:
                    key=parse_qs(url.query).get("project",["qr"])[0]
                    spec,_,stamp=library.state(key)
                    rail=spec["outputs"][0]
                    self.payload(200,dict(stamp=stamp,defaults=dict(vin=spec["V_in"],watts=rail["P_out"],volts=rail["V_out"],frequency=spec["f_sw"])))
                except (ValueError,OSError,KeyError,TypeError) as exc:self.payload(422,dict(error=str(exc)))
            elif url.path=="/favicon.ico":
                self.send(204,b"","image/x-icon")
            else:self.payload(404,dict(error="没有该资源"))

        def do_POST(self):
            if self.path!="/api/cycle":
                self.payload(404,dict(error="没有该资源"));return
            origin=self.headers.get("Origin")
            if origin and urlsplit(origin).netloc!=self.headers.get("Host"):
                self.payload(403,dict(error="需要从本页调用"));return
            try:
                size=int(self.headers.get("Content-Length",0))
                if not 0<size<=4096 or self.headers.get_content_type()!="application/json":raise ValueError("需要 JSON 工况参数")
                body=json.loads(self.rfile.read(size))
                key=body["project"];params=body["controls"]
                if not isinstance(params,dict) or any(type(v) not in (int,float) for v in params.values()):raise ValueError("控制量必须是数值")
                _,_,stamp=library.state(key)
                cycle=library.cycle(key,stamp,tuple(sorted(params.items())))
                self.payload(200,dict(stamp=stamp,cycle=cycle))
            except (ValueError,TypeError,KeyError,OSError,ArithmeticError,RuntimeError) as exc:self.payload(422,dict(error=str(exc)))

        def log_message(self,format,*args):
            if args and "/api/state" in str(args[0]):return
            super().log_message(format,*args)
    return Handler


if __name__=="__main__":
    ap=argparse.ArgumentParser(description="反激能量场实时计算")
    ap.add_argument("--project",type=Path,help="跟随保存的计算器工程 JSON")
    ap.add_argument("--port",type=int,default=0)
    ap.add_argument("--lan",action="store_true",help="同时允许同一局域网设备浏览")
    ap.add_argument("--no-browser",action="store_true")
    args=ap.parse_args()
    lib=Library(args.project)
    with ThreadingHTTPServer(("0.0.0.0" if args.lan else "127.0.0.1",args.port),handlers(lib)) as server:
        port=server.server_address[1]
        url=f"http://127.0.0.1:{port}/?project={lib.first}"
        print(url,flush=True)
        if args.lan:
            addresses=socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET)
            for host in sorted({a[4][0] for a in addresses if not a[4][0].startswith("127.")}):
                print(f"http://{host}:{port}/?project={lib.first}",flush=True)
        if not args.no_browser:webbrowser.open(url)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
