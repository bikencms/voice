import asyncio
from flask import Flask,request,Response,abort
import edge_tts

app=Flask(__name__)
app.config['MAX_CONTENT_LENGTH']=3000

@app.post('/api/speech')
def speech():
    if request.headers.get('Origin')!='https://'+request.host: abort(403)
    data=request.get_json()
    if not isinstance(data,dict): abort(400)
    text=data.get('text')
    voice={'HoaiMy':'vi-VN-HoaiMyNeural','NamMinh':'vi-VN-NamMinhNeural'}.get(str(data.get('voice')))
    if not voice or not isinstance(text,str) or not 0<len(text)<=260: abort(400)
    async def render():
        stream=edge_tts.Communicate(text,voice)
        return b''.join([x['data'] async for x in stream.stream() if x['type']=='audio'])
    try:
        audio=asyncio.run(asyncio.wait_for(render(),9))
    except Exception:
        abort(502)
    return Response(audio,mimetype='audio/mpeg')
