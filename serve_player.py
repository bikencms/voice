from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import csv,json,webbrowser,sys
root=Path(__file__).resolve().parent
class Player(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path!='/speech' or self.headers.get('Origin')!='http://127.0.0.1:8765' or self.headers.get('Content-Type')!='application/json':
            return self.send_error(403)
        try:
            import asyncio,edge_tts
            n=int(self.headers['Content-Length'])
            if not 0<n<3000: return self.send_error(400)
            obj=json.loads(self.rfile.read(n))
            voice={'HoaiMy':'vi-VN-HoaiMyNeural','NamMinh':'vi-VN-NamMinhNeural'}[obj['voice']]
            async def synth():
                stream=edge_tts.Communicate(obj['text'][:260],voice)
                return b''.join([x['data'] async for x in stream.stream() if x['type']=='audio'])
            data=asyncio.run(asyncio.wait_for(synth(),10))
        except Exception:
            return self.send_error(502)
        self.send_response(200)
        self.send_header('Content-Type','audio/mpeg')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        try:
            if self.path=='/episodes':
                with (root/'video.csv').open(encoding='utf-8-sig',newline='') as f:
                    data=json.dumps(list(csv.DictReader(f))).encode()
                mime='application/json'
            elif self.path in ('/','/hls.min.js','/voice.js','/tesseract.min.js'):
                data=(root/'player'/('index.html' if self.path=='/' else self.path[1:])).read_bytes()
                mime='text/html; charset=utf-8' if self.path=='/' else 'application/javascript'
            else:
                return self.send_error(404)
        except (OSError,ValueError,csv.Error):
            return self.send_error(500)
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(data)
if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8765),Player)
    url='http://127.0.0.1:8765/'
    print(url,flush=True)
    if '--quiet' not in sys.argv: webbrowser.open(url)
    server.serve_forever()

