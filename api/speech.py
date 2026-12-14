import asyncio
import logging

import edge_tts
from flask import Flask, Response, abort, request

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 3000
VOICES = {'HoaiMy': 'vi-VN-HoaiMyNeural', 'NamMinh': 'vi-VN-NamMinhNeural'}
logger = logging.getLogger(__name__)


async def synthesize(text, preferred, strict=False):
    alternate = 'HoaiMy' if preferred == 'NamMinh' else 'NamMinh'

    async def render(voice):
        stream = edge_tts.Communicate(text, VOICES[voice])
        return b''.join([chunk['data'] async for chunk in stream.stream()
                         if chunk['type'] == 'audio'])

    candidates = (preferred, preferred) if strict else (preferred, preferred, alternate)
    for index, voice in enumerate(candidates):
        try:
            audio = await asyncio.wait_for(render(voice), timeout=3.8)
            if audio:
                return audio, voice
            logger.warning('Speech provider returned no audio for %s', voice)
        except Exception as error:
            logger.warning('Speech attempt %s failed for %s (%s)',
                           index + 1, voice, type(error).__name__)
    return None, preferred


@app.post('/api/speech')
def speech():
    if request.headers.get('Origin') != 'https://' + request.host:
        abort(403)
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    voice = data.get('voice')
    text = data.get('text')
    if not isinstance(voice, str) or voice not in VOICES or not isinstance(text, str) or len(text) > 260:
        abort(400)
    text = ' '.join(text.split())
    if not any(char.isalnum() for char in text):
        abort(400)
    audio, speaker = asyncio.run(synthesize(text, voice, strict=data.get('strict') is True))
    if not audio:
        return Response(status=503, headers={'Retry-After': '2', 'Cache-Control': 'no-store'})
    return Response(audio, mimetype='audio/mpeg',
                    headers={'X-CineVoice-Voice': speaker, 'Cache-Control': 'no-store'})
