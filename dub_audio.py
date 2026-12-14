"""OCR, speech synthesis and audio mixing for temporary video segments."""
import asyncio
import csv
from difflib import SequenceMatcher
import json
import re
import shutil
import subprocess
from time import monotonic
from urllib.request import Request, urlopen
import wave

VOICE = 'vi-VN-NamMinhNeural'
SPEECH_ORIGIN = 'https://voice.ibear.vn'
SAMPLE_RATE = 24000
OCR_WIDTH, OCR_HEIGHT = 960, 216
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


def subtitle_lines(tsv):
    groups = {}
    for word in csv.DictReader(tsv.splitlines(), delimiter='\t', quoting=csv.QUOTE_NONE):
        text = word['text'].strip()
        if word['level'] != '5' or not any(char.isalnum() for char in text):
            continue
        confidence = float(word['conf'])
        if confidence < 28:
            continue
        x, y, width, height = (int(word[key]) for key in ('left', 'top', 'width', 'height'))
        if y < OCR_HEIGHT * .32 or not 8 <= height <= OCR_HEIGHT * .26:
            continue
        key = tuple(word[field] for field in ('block_num', 'par_num', 'line_num'))
        groups.setdefault(key, []).append((x, y, width, text, confidence))
    lines = []
    for words in groups.values():
        words.sort()
        center = (words[0][0] + words[-1][0] + words[-1][2]) / 2
        confidence = sum(word[4] for word in words) / len(words)
        text = ' '.join(word[3] for word in words)
        minimum = 48 if len(words) > 1 else 75
        if OCR_WIDTH * .29 <= center <= OCR_WIDTH * .71 and confidence >= minimum and len(text) >= 3:
            lines.append((min(word[1] for word in words), text, confidence))
    lines.sort()
    return ' '.join(line[1] for line in lines), sum(line[2] for line in lines) / max(1, len(lines))


def recognize(source, ffmpeg, tesseract, stop):
    header = f'P5\n{OCR_WIDTH} {OCR_HEIGHT}\n255\n'.encode()
    size = OCR_WIDTH * OCR_HEIGHT
    threshold = bytes(255 if level >= 165 else 0 for level in range(256))
    command = [ffmpeg, '-v', 'error', '-xerror', '-i', str(source), '-an', '-vf',
               f'fps=2:start_time=0,crop=iw:ih*0.4:0:ih*0.6,scale={OCR_WIDTH}:{OCR_HEIGHT},format=gray',
               '-pix_fmt', 'gray', '-f', 'rawvideo', 'pipe:1']
    cues = []
    current = None
    with subprocess.Popen(command, stdout=subprocess.PIPE) as frames:
        try:
            for index, frame in enumerate(iter(lambda: frames.stdout.read(size), b'')):
                if stop.is_set():
                    return []
                if len(frame) != size:
                    raise RuntimeError('Khung hình OCR bị thiếu dữ liệu.')
                timestamp = index / 2
                mask = frame.translate(threshold)
                text, confidence = '', 0
                if mask.count(255) >= 100:
                    result = subprocess.run([tesseract, 'stdin', 'stdout', '-l', 'vie', '--psm', '11',
                                             '-c', 'tessedit_create_tsv=1'],
                                            input=header + mask, capture_output=True, timeout=15)
                    if result.returncode:
                        raise RuntimeError(result.stderr.decode(errors='replace').strip())
                    text, confidence = subtitle_lines(result.stdout.decode('utf-8'))
                if current and text:
                    old_key = re.sub(r'\W+', '', current[2].casefold())
                    new_key = re.sub(r'\W+', '', text.casefold())
                    if timestamp <= current[1] + .5 and SequenceMatcher(None, old_key, new_key).ratio() >= .75:
                        best = (text, confidence) if confidence > current[3] else current[2:]
                        current = (current[0], timestamp + .5, *best)
                        continue
                if current and (text or timestamp > current[1] + .5):
                    cues.append(current[:3])
                    current = None
                if text:
                    current = (timestamp, timestamp + .5, text, confidence)
            if frames.wait():
                raise RuntimeError('FFmpeg không đọc hết được video nguồn.')
        finally:
            if frames.poll() is None:
                frames.kill()
    if current:
        cues.append(current[:3])
    return cues


def hosted_speech(text):
    request = Request(
        SPEECH_ORIGIN + '/api/speech',
        data=json.dumps({'voice': 'NamMinh', 'text': text[:260]}).encode(),
        headers={'Origin': SPEECH_ORIGIN, 'Content-Type': 'application/json'},
    )
    with urlopen(request, timeout=10) as response:
        audio = response.read(2_000_000)
        if response.headers.get_content_type() != 'audio/mpeg' or not audio:
            raise RuntimeError('API không trả âm thanh Nam Minh.')
        return audio, response.headers.get('X-CineVoice-Voice') or 'NamMinh'


async def synthesize(text, target, connection):
    import edge_tts

    if monotonic() >= connection.get('retry_at', 0):
        try:
            speech = edge_tts.Communicate(text, VOICE, rate='+10%')
            await asyncio.wait_for(speech.save(str(target)), 5)
            return 'NamMinh'
        except Exception:
            connection['retry_at'] = monotonic() + 60
    try:
        audio, speaker = await asyncio.to_thread(hosted_speech, text)
        target.write_bytes(audio)
        return speaker
    except (OSError, RuntimeError):
        say = shutil.which('say')
        if not say:
            raise
        fallback = target.with_suffix('.aiff')
        try:
            await asyncio.to_thread(
                subprocess.run, [say, '-v', 'Linh', '-o', str(fallback), '--', text],
                check=True, timeout=10, capture_output=True,
            )
            target.write_bytes(fallback.read_bytes())
        finally:
            fallback.unlink(missing_ok=True)
        return 'Linh'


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
    fallback_lines = missing_lines = 0
    limiter = asyncio.Semaphore(3)

    async def prepare(index, text):
        async with limiter:
            if stop.is_set():
                return None
            if text in cache:
                cache.move_to_end(text)
                return cache[text], 'NamMinh'
            piece = temp / f'voice-{index}.audio'
            try:
                speaker = await synthesize(text, piece, connection)
                audio = piece.read_bytes()
                if speaker == 'NamMinh':
                    cache[text] = audio
                    if len(cache) > 48:
                        cache.popitem(last=False)
                return audio, speaker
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
                return None, fallback_lines, missing_lines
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
                audio, speaker = prepared
                clip.write_bytes(audio)
                pcm = decode_speech(ffmpeg, clip)
                if len(pcm) > available * 2:
                    tempo = min(2, len(pcm) / (available * 2))
                    pcm = decode_speech(ffmpeg, clip, tempo)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                missing_lines += 1
                continue
            fallback_lines += speaker != 'NamMinh'
            silence(output, start_frame - cursor)
            pcm = pcm[:available * 2]
            output.writeframesraw(pcm)
            cursor = start_frame + len(pcm) // 2
    return (voice_path if cursor else None), fallback_lines, missing_lines


def render(ffmpeg, source, voice, destination, duration):
    command = [ffmpeg, '-v', 'error', '-nostdin', '-i', str(source)]
    if voice:
        command += ['-i', str(voice), '-filter_complex', MIX, '-map', '[audio]']
    else:
        command += ['-map', '0:a:0']
    subprocess.run([
        *command, '-map', '0:v:0', '-c:v', 'copy',
        '-t', str(duration), '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '64k',
        '-f', 'mpegts', str(destination),
    ], check=True, timeout=60)
