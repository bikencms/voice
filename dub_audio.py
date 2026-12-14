"""OCR, speech synthesis and audio mixing for temporary video segments."""
import asyncio
import csv
from difflib import SequenceMatcher
import re
import subprocess
import wave

VOICE = 'vi-VN-NamMinhNeural'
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


def recognize(source, ffmpeg, tesseract, stop):
    header = f'P5\n{OCR_WIDTH} {OCR_HEIGHT}\n255\n'.encode()
    size = OCR_WIDTH * OCR_HEIGHT
    threshold = bytes(255 if level >= 185 else 0 for level in range(256))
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
                text = ''
                if mask.count(255) >= 100:
                    result = subprocess.run([tesseract, 'stdin', 'stdout', '-l', 'vie', '--psm', '11'],
                                            input=header + mask, capture_output=True, timeout=15)
                    if result.returncode:
                        raise RuntimeError(result.stderr.decode(errors='replace').strip())
                    candidate = ' '.join(result.stdout.decode('utf-8').split())
                    if len(candidate) >= 3 and any(letter.isalpha() for letter in candidate):
                        text = candidate
                if text and current and SequenceMatcher(None, current[2].casefold(), text.casefold()).ratio() >= .85:
                    current = (current[0], timestamp + .5, current[2])
                else:
                    if current and current[1] - current[0] >= 1:
                        cues.append(current)
                    current = (timestamp, timestamp + .5, text) if text else None
            if frames.wait():
                raise RuntimeError('FFmpeg không đọc hết được video nguồn.')
        finally:
            if frames.poll() is None:
                frames.kill()
    if current and current[1] - current[0] >= 1:
        cues.append(current)
    return cues


async def synthesize(text, target):
    import edge_tts

    for attempt in range(3):
        try:
            speech = edge_tts.Communicate(text, VOICE, rate='+10%')
            await asyncio.wait_for(speech.save(str(target)), 30)
            return
        except Exception:
            if attempt == 2:
                raise
            await asyncio.sleep(2 ** attempt)


def decode_speech(ffmpeg, clip, tempo=1):
    return subprocess.check_output([ffmpeg, '-v', 'error', '-i', str(clip), '-af', f'atempo={tempo}',
                                    '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 's16le', 'pipe:1'])


def silence(output, frames):
    block = b'\0' * (SAMPLE_RATE * 2)
    for _ in range(frames // SAMPLE_RATE):
        output.writeframesraw(block)
    output.writeframesraw(block[:(frames % SAMPLE_RATE) * 2])


async def narration(cues, temp, ffmpeg, stop):
    voice_path = temp / 'narration.wav'
    clip = temp / 'line.mp3'
    cursor = 0
    with wave.open(str(voice_path), 'wb') as output:
        output.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
        for index, (start, end, text) in enumerate(cues):
            if stop.is_set():
                return None
            start_frame = max(cursor, round(start * SAMPLE_RATE))
            next_start = cues[index + 1][0] if index + 1 < len(cues) else end + .7
            available = round(min(end + .7, next_start) * SAMPLE_RATE) - start_frame
            if available < SAMPLE_RATE // 4:
                continue
            await synthesize(text, clip)
            pcm = decode_speech(ffmpeg, clip)
            if len(pcm) > available * 2:
                tempo = min(2, len(pcm) / (available * 2))
                pcm = decode_speech(ffmpeg, clip, tempo)
            silence(output, start_frame - cursor)
            pcm = pcm[:available * 2]
            output.writeframesraw(pcm)
            cursor = start_frame + len(pcm) // 2
    return voice_path if cursor else None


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
