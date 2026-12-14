"""Read visible Vietnamese captions and align their timing to dialogue."""
import csv
from difflib import SequenceMatcher
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unicodedata

OCR_WIDTH, OCR_HEIGHT = 960, 216


def caption_key(text):
    folded = unicodedata.normalize('NFD', text.casefold()).replace('đ', 'd')
    return re.sub(r'[^a-z0-9]+', ' ', ''.join(char for char in folded if not unicodedata.combining(char))).strip()


def similar_caption(left, right):
    a, b = sorted((caption_key(left), caption_key(right)), key=len)
    return bool(a and (a == b or (len(a.split()) >= 3 and f' {a} ' in f' {b} ')
                       or SequenceMatcher(None, a, b).ratio() >= .80))


def subtitle_lines(words):
    groups = {}
    for word in words:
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


def read_captions(source, ffmpeg, tesseract, stop):
    header = f'P5\n{OCR_WIDTH} {OCR_HEIGHT}\n255\n'.encode()
    size = OCR_WIDTH * OCR_HEIGHT
    threshold = bytes(255 if level >= 165 else 0 for level in range(256))
    command = [
        ffmpeg, '-v', 'error', '-xerror', '-i', str(source), '-an', '-vf',
        f'fps=2:start_time=0,crop=iw:ih*0.4:0:ih*0.6,scale={OCR_WIDTH}:{OCR_HEIGHT},format=gray',
        '-pix_fmt', 'gray', '-f', 'rawvideo', 'pipe:1',
    ]
    with TemporaryDirectory(prefix='ocr-', dir=source.parent) as directory:
        root = Path(directory)
        images = []
        with subprocess.Popen(command, stdout=subprocess.PIPE) as frames:
            try:
                for index, frame in enumerate(iter(lambda: frames.stdout.read(size), b'')):
                    if stop.is_set():
                        return []
                    if len(frame) != size:
                        raise RuntimeError('Khung hình OCR bị thiếu dữ liệu.')
                    mask = frame.translate(threshold)
                    if mask.count(255) >= 100:
                        image = root / f'{index}.pgm'
                        image.write_bytes(header + mask)
                        images.append(image)
                if frames.wait():
                    raise RuntimeError('FFmpeg không đọc hết được video nguồn.')
            finally:
                if frames.poll() is None:
                    frames.kill()
        if not images or stop.is_set():
            return []
        image_list = root / 'frames.txt'
        image_list.write_text(''.join(f'{image}\n' for image in images))
        result = subprocess.run(
            [tesseract, str(image_list), 'stdout', '-l', 'vie', '--psm', '11',
             '-c', 'tessedit_create_tsv=1'],
            capture_output=True, check=True, timeout=30,
        )

    pages = {}
    for word in csv.DictReader(result.stdout.decode('utf-8').splitlines(),
                               delimiter='\t', quoting=csv.QUOTE_NONE):
        if word.get('level') == '5':
            pages.setdefault(int(word['page_num']), []).append(word)
    cues = []
    current = None
    for page, image in enumerate(images, start=1):
        timestamp = int(image.stem) / 2
        text, confidence = subtitle_lines(pages.get(page, ()))
        if current and text:
            if timestamp <= current[1] + .5 and similar_caption(current[2], text):
                current_score = current[3] + min(len(current[2]), 44) / 5
                score = confidence + min(len(text), 44) / 5
                best = (text, confidence) if score > current_score else current[2:]
                current = (current[0], timestamp + .5, *best)
                continue
        if current and (text or timestamp > current[1] + .5):
            cues.append(current[:3])
            current = None
        if text:
            current = (timestamp, timestamp + .5, text, confidence)
    if current:
        cues.append(current[:3])
    return cues


def align_dialogue(source, cues, ffmpeg, duration):
    # Silero's bundled speech detector uses the soundtrack only for timing.
    # The words sent to Nam Minh always come from the Vietnamese captions.
    try:
        import numpy as np
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except ImportError:
        return cues
    pcm = subprocess.check_output([
        ffmpeg, '-v', 'error', '-i', str(source), '-map', '0:a:0',
        '-ac', '1', '-ar', '16000', '-f', 'f32le', 'pipe:1',
    ], timeout=10)
    speech = get_speech_timestamps(
        np.frombuffer(pcm, dtype='<f4'), VadOptions(min_silence_duration_ms=250, speech_pad_ms=0),
    )
    starts = [item['start'] / 16000 for item in speech]
    aligned = []
    for index, (start, end, text) in enumerate(cues):
        previous = aligned[-1][1] if aligned else 0
        nearest = min(starts, key=lambda voice_start: abs(voice_start - start), default=start)
        if abs(start - nearest) <= .35 and previous <= nearest < end - .2:
            start = nearest
        next_start = cues[index + 1][0] if index + 1 < len(cues) else duration
        aligned.append((start, min(end, next_start, duration), text))
    return aligned
