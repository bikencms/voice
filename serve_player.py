from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse,csv,json,re,webbrowser
from ipaddress import ip_address
import os
import subprocess
import sys
from threading import Lock
from urllib.parse import urlsplit

from dub_audio import episode_sources
from dub_cache import AudioCache
from dubbed_stream import DubSession, prerequisites

root=Path(__file__).resolve().parent
class Player(BaseHTTPRequestHandler):
    active=None
    session_lock=Lock()

    def reply(self,status,mime,data):
        content_range=None
        if status==200 and mime=='video/mp2t':
            size=len(data)
            requested=self.headers.get('Range','')
            match=re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})',requested)
            if match and (match[1] or match[2]):
                first=int(match[1]) if match[1] else max(0,size-int(match[2]))
                last=min(int(match[2]),size-1) if match[1] and match[2] else size-1
                if first>last:
                    status,data,content_range=416,b'',f'bytes */{size}'
                else:
                    status,data,content_range=206,data[first:last+1],f'bytes {first}-{last}/{size}'
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        if mime=='video/mp2t':
            self.send_header('Accept-Ranges','bytes')
        if content_range:
            self.send_header('Content-Range',content_range)
        try:
            self.end_headers()
            if self.command!='HEAD':
                self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):
            return

    def json_reply(self,status,data):
        self.reply(status,'application/json',json.dumps(data).encode())

    @staticmethod
    def session_state():
        active=Player.active
        if not active or active.finished.is_set():
            return {'session':None,'stopping':False}
        if active.stop.is_set():
            return {'session':None,'stopping':True}
        return {'session':active.token,'episode':active.episode,'start':active.start,'stopping':False}

    def dub_request(self,route):
        with self.session_lock:
            active=Player.active
            if route=='/dub/start':
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=256:
                        raise ValueError()
                    payload=json.loads(self.rfile.read(length))
                    episode=int(payload['episode'])
                    start=int(payload.get('start',0))
                    if not 0<=start<=24*3600:
                        raise ValueError()
                    state=self.session_state()
                    if state['stopping']:
                        return self.json_reply(409,{'error':'Máy chủ đang dọn phiên vừa dừng.'})
                    if state['session']:
                        if active.episode==episode and ('start' not in payload or active.start==start):
                            return self.json_reply(200,state)
                        return self.json_reply(409,{'error':'Đang phát tập khác.'})
                    source=dict(episode_sources(root/'video.csv')).get(episode)
                    if not source:
                        return self.json_reply(404,{'error':'Không tìm thấy tập.'})
                    Player.active=DubSession(episode,source,*prerequisites(),start=start)
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                    return self.json_reply(400,{'error':'Số tập không hợp lệ.'})
                except (OSError,RuntimeError) as error:
                    return self.json_reply(503,{'error':str(error)})
                return self.json_reply(202,self.session_state())
            if active and route==f'/dub/{active.token}/stop':
                active.stop.set()
                return self.json_reply(200,{'stopped':True})
            return self.send_error(404)

    def do_POST(self):
        host=self.headers.get('Host','')
        try:
            hostname=urlsplit('//'+host).hostname
            valid_host=hostname=='localhost' or bool(ip_address(hostname))
        except ValueError:
            valid_host=False
        if not valid_host or self.headers.get('Origin')!='http://'+host or self.headers.get('Content-Type')!='application/json':
            return self.send_error(403)
        if self.path.startswith('/dub/'):
            return self.dub_request(self.path)
        if self.path!='/speech':
            return self.send_error(404)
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
        route=urlsplit(self.path).path
        if route in ('/dub','/player','/player/'):
            self.send_response(302)
            self.send_header('Location','/player/index.html')
            self.send_header('Content-Length','0')
            self.end_headers()
            return
        if route=='/dub/current':
            return self.json_reply(200,self.session_state())
        if route=='/dub/prepared':
            try:
                prepared={}
                for episode,source in episode_sources(root/'video.csv'):
                    seconds,duration=AudioCache(episode,source).coverage()
                    if seconds:
                        prepared[episode]={'seconds':seconds,'duration':duration}
                return self.json_reply(200,prepared)
            except (OSError,ValueError,KeyError):
                return self.json_reply(500,{'error':'Không đọc được dữ liệu âm thanh đã chuẩn bị.'})
        if route=='/dub/episodes':
            try:
                return self.json_reply(200,[number for number,_ in episode_sources(root/'video.csv')])
            except (OSError,ValueError,KeyError):
                return self.json_reply(500,{'error':'Không đọc được video.csv.'})
        match=re.fullmatch(r'/dub/([\w-]+)/(index\.m3u8|status|\d+\.ts)',route)
        if match:
            active=Player.active
            if not active or match[1]!=active.token:
                return self.send_error(404)
            return self.reply(*active.response(match[2]))
        try:
            if route=='/episodes':
                with (root/'video.csv').open(encoding='utf-8-sig',newline='') as f:
                    data=json.dumps(list(csv.DictReader(f))).encode()
                mime='application/json'
            elif route.removeprefix('/player') in ('/index.html','/hls.min.js','/voice.js','/tesseract.min.js') or route=='/':
                file='index.html' if route=='/' else route.rsplit('/',1)[-1]
                data=(root/'player'/file).read_bytes()
                mime='text/html; charset=utf-8' if file.endswith('.html') else 'application/javascript'
            else:
                return self.send_error(404)
        except (OSError,ValueError,csv.Error):
            return self.send_error(500)
        self.reply(200,mime,data)

    do_HEAD=do_GET
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--quiet',action='store_true')
    parser.add_argument('--lan',action='store_true',help='Cho phép TV cùng mạng truy cập máy chủ.')
    args=parser.parse_args()
    server=ThreadingHTTPServer(('0.0.0.0' if args.lan else '127.0.0.1',8765),Player)
    if args.lan and sys.platform=='darwin':
        # Keep the processing host awake while allowing the display to sleep.
        subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())],start_new_session=True)
    url='http://127.0.0.1:8765/'
    print(url,flush=True)
    if args.lan:
        print('Trên TV mở http://<IP-của-máy-này>:8765/player/index.html',flush=True)
    if not args.quiet:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if Player.active:
            Player.active.stop.set()
            Player.active.finished.wait(120)
        server.server_close()

