"""Nam Minh speech synthesis and audio mixing for temporary video segments."""
import asyncio
import csv
import json
import re
import subprocess
from time import monotonic
from urllib.request import Request, urlopen
import wave

VOICE = 'vi-VN-NamMinhNeural'
SPEECH_ORIGIN = 'https://voice.ibear.vn'
SAMPLE_RATE = 24000
MIX = (
    '[1:a]aresample=48000,apad,asplit=2[key][voice];'
    '[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo[bed];'
    '[bed][key]sidechaincompress=threshold=0.025:ratio=12:attack=15:release=250[quiet];'
    '[quiet][voice]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1,apad[audio]'
)


def episode_sources(path):
    episodes = {}
    with path.open(encoding='utf-8-sig', newline='') as source:
        for row in csv.DictReader(source):
            episode = re.fullmatch(r'tap-(\d+)(?:-sv-\d+)?', row['Tap'], re.I)
            if episode and row['Loai'].lower() in ('m3u8', 'mp4') and row['Video'].startswith(('http://', 'https://')):
                episodes.setdefault(int(episode[1]), row['Video'])
    return sorted(episodes.items())


def hosted_speech(text):
    request = Request(
        SPEECH_ORIGIN + '/api/speech',
        data=json.dumps({'voice': 'NamMinh', 'text': text[:260], 'strict': True}).encode(),
        headers={'Origin': SPEECH_ORIGIN, 'Content-Type': 'application/json'},
    )
    with urlopen(request, timeout=10) as response:
        audio = response.read(2_000_000)
        if (response.headers.get_content_type() != 'audio/mpeg' or not audio
                or response.headers.get('X-CineVoice-Voice') != 'NamMinh'):
            raise RuntimeError('API không trả âm thanh Nam Minh.')
        return audio


async def speech_phrase(text, connection):
    import edge_tts

    if monotonic() >= connection.get('retry_at', 0):
        try:
            speech = edge_tts.Communicate(text, VOICE)
            async def read_audio():
                return b''.join([part['data'] async for part in speech.stream()
                                 if part['type'] == 'audio'])
            audio = await asyncio.wait_for(read_audio(), 4)
            if audio:
                return audio
        except Exception:
            connection['retry_at'] = monotonic() + 60
    return await asyncio.to_thread(hosted_speech, text)


def speech_phrases(text):
    if len(text) <= 48:
        return [text]
    phrases = []
    words = []
    length = 0
    for word in text.split():
        if words and length + len(word) + 1 > 44:
            phrases.append(' '.join(words))
            words, length = [], 0
        words.append(word)
        length += len(word) + 1
    if words:
        phrases.append(' '.join(words))
    return phrases


async def synthesize(text, target, connection):
    # Both providers emit the same raw MP3 format for Nam Minh.
    cache = connection.setdefault('phrases', {})

    async def synthesize_piece(phrase, depth=0):
        if phrase in cache:
            return cache[phrase]
        try:
            audio = await speech_phrase(phrase, connection)
        except (OSError, RuntimeError):
            words = phrase.split()
            if depth >= 2 or len(words) < 2:
                raise
            middle = len(words) // 2
            first = await synthesize_piece(' '.join(words[:middle]), depth + 1)
            second = await synthesize_piece(' '.join(words[middle:]), depth + 1)
            audio = first + second
        cache[phrase] = audio
        if len(cache) > 96:
            cache.pop(next(iter(cache)))
        return audio

    pieces = [await synthesize_piece(phrase) for phrase in speech_phrases(text)]
    target.write_bytes(b''.join(pieces))


def decode_speech(ffmpeg, clip, tempo=1):
    return subprocess.check_output([ffmpeg, '-v', 'error', '-i', str(clip), '-af', f'atempo={tempo}',
                                    '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 's16le', 'pipe:1'])


def silence(output, frames):
    block = b'\0' * (SAMPLE_RATE * 2)
    for _ in range(frames // SAMPLE_RATE):
        output.writeframesraw(block)
    output.writeframesraw(block[:(frames % SAMPLE_RATE) * 2])


async def narration(cues, temp, ffmpeg, stop, cache, connection):
    voice_path = temp / 'narration.wav'
    clip = temp / 'line.audio'
    cursor = 0
    missing_lines = 0
    limiter = asyncio.Semaphore(3)

    async def prepare(index, text):
        async with limiter:
            if stop.is_set():
                return None
            if text in cache:
                cache.move_to_end(text)
                return cache[text]
            piece = temp / f'voice-{index}.audio'
            try:
                await synthesize(text, piece, connection)
                audio = piece.read_bytes()
                cache[text] = audio
                if len(cache) > 48:
                    cache.popitem(last=False)
                return audio
            except (OSError, RuntimeError, subprocess.SubprocessError):
                return None
            finally:
                piece.unlink(missing_ok=True)

    texts = dict.fromkeys(text for _, _, text in cues)
    audio_by_text = dict(zip(texts, await asyncio.gather(
        *(prepare(index, text) for index, text in enumerate(texts))
    )))
    with wave.open(str(voice_path), 'wb') as output:
        output.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
        for index, (start, end, text) in enumerate(cues):
            if stop.is_set():
                return None, missing_lines
            start_frame = max(cursor, round(start * SAMPLE_RATE))
            next_start = cues[index + 1][0] if index + 1 < len(cues) else end + .7
            available = round(min(end + .7, next_start) * SAMPLE_RATE) - start_frame
            if available < SAMPLE_RATE // 4:
                continue
            try:
                prepared = audio_by_text[text]
                if not prepared:
                    missing_lines += 1
                    continue
                clip.write_bytes(prepared)
                pcm = decode_speech(ffmpeg, clip)
                if len(pcm) > available * 2:
                    tempo = min(2, len(pcm) / (available * 2))
                    pcm = decode_speech(ffmpeg, clip, tempo)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                missing_lines += 1
                continue
            silence(output, start_frame - cursor)
            pcm = pcm[:available * 2]
            output.writeframesraw(pcm)
            cursor = start_frame + len(pcm) // 2
    return (voice_path if cursor else None), missing_lines


def render(ffmpeg, source, voice, destination, duration, audio_only=False):
    command = [ffmpeg, '-v', 'error', '-nostdin', '-i', str(source)]
    if voice:
        command += ['-i', str(voice), '-filter_complex', MIX, '-map', '[audio]']
    else:
        command += ['-map', '0:a:0']
        if audio_only:
            command += ['-af', 'apad']
    video = [] if audio_only else ['-map', '0:v:0', '-c:v', 'copy']
    container = ['-movflags', '+faststart'] if audio_only else ['-f', 'mpegts']
    subprocess.run([
        *command, *video,
        '-t', str(duration), '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '64k',
        *container, str(destination),
    ], check=True, timeout=60)
