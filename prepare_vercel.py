import csv,json,shutil
from pathlib import Path
base=Path(__file__).resolve().parent
target=base/'cinevoice-player'
public=target/'public'
public.mkdir(parents=True,exist_ok=True)
with (base/'video.csv').open(encoding='utf-8-sig',newline='') as f:
    rows=[{key:r.get(key,'') for key in ('Phim','Tap','Server','Loai','Video')} for r in csv.DictReader(f) if r.get('Video') and r.get('Loai','').lower() in ('mp4','m3u8')]
if not rows: raise ValueError('CSV không có video')
for name in ['hls.min.js','tesseract.min.js','LICENSE']:
    shutil.copyfile(base/'player'/name,public/name)
for name,src,dst in [('index.html','/episodes','/episodes.json'),('voice.js','/speech','/api/speech')]:
    text=(base/'player'/name).read_text(encoding='utf-8-sig')
    if "fetch('"+src+"'" not in text: raise ValueError(name)
    (public/name).write_text(text.replace("fetch('"+src+"'","fetch('"+dst+"'"),encoding='utf-8')
if (base/'vod').is_dir():
    shutil.copytree(base/'vod',public/'vod',dirs_exist_ok=True)
(public/'episodes.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
print(len(rows),'video')
