"""Serve a rolling HLS playlist with Nam Minh mixed into the original audio."""
import asyncio
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from time import monotonic

from dub_audio import narration, render
from dub_cache import AudioCache, SEGMENT_SECONDS, mux_prepared
from dub_subtitles import align_dialogue, read_captions

WINDOW_SIZE = 8
IDLE_SECONDS = 90


def ffmpeg_path():
    executable = shutil.which('ffmpeg')
    if executable:
        return executable
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


def prerequisites():
    executable = ffmpeg_path()
    if not executable:
        raise RuntimeError('Máy chủ chưa có FFmpeg.')
    tesseract = shutil.which('tesseract')
    if not tesseract:
        raise RuntimeError('Máy chủ chưa có Tesseract.')
    langs = subprocess.check_output([tesseract, '--list-langs'], text=True, timeout=5)
    if 'vie' not in langs.splitlines():
        raise RuntimeError('Tesseract chưa có dữ liệu ngôn ngữ vie.')
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        raise RuntimeError('Máy chủ chưa có thư viện edge-tts.') from None
    return executable, tesseract


def capture(ffmpeg, url, seek, destination, stop=None):
    command = [
        ffmpeg, '-hide_banner', '-loglevel', 'info', '-nostats', '-nostdin', '-rw_timeout', '15000000',
        '-reconnect', '1', '-reconnect_streamed', '1', '-reconnect_on_network_error', '1',
        '-reconnect_on_http_error', '429,5xx', '-reconnect_delay_max', '2',
        '-ss', str(seek), '-i', url, '-t', str(SEGMENT_SECONDS),
        '-map', '0:v:0', '-map', '0:a:0', '-vf', 'scale=-2:480',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast',
        '-crf', '22',
        '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '64k',
        '-progress', 'pipe:1', str(destination),
    ]
    stop = stop or Event()
    for delay in (2, 4, None):
        if stop.is_set():
            return 0, None
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=35)
            break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            destination.unlink(missing_ok=True)
            if delay is None:
                reason = (error.stderr or '').splitlines()[-4:] if isinstance(error.stderr, str) else []
                raise RuntimeError('Nguồn HLS không phản hồi sau khi thử lại. ' + ' '.join(reason)) from error
            stop.wait(delay)
    times = re.findall(r'^out_time_us=(\d+)$', result.stdout, re.MULTILINE)
    match = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', result.stderr)
    total = sum(float(value) * scale for value, scale in zip(match.groups(), (3600, 60, 1))) if match else None
    return (min(SEGMENT_SECONDS, int(times[-1]) / 1_000_000) if times else 0), total


class DubSession:
    def __init__(self, episode, url, ffmpeg, tesseract, start=0):
        self.token = secrets.token_urlsafe(20)
        self.episode = episode
        self.start = start
        self.duration = None
        self.url = url
        self.audio_cache = AudioCache(episode, url)
        self.ffmpeg = ffmpeg
        self.tesseract = tesseract
        self.stop = Event()
        self.finished = Event()
        self.lock = Lock()
        self.parts = deque()
        self.last_request = monotonic()
        self.ready = False
        self.ended = False
        self.error = None
        self.waiting_for_voice = False
        self.spoken_segments = 0
        self.cached_segments = 0
        Thread(target=self.run, daemon=True).start()
        Thread(target=self.expire, daemon=True).start()

    def expire(self):
        while not self.stop.wait(2):
            with self.lock:
                idle = monotonic() - self.last_request
            if idle >= IDLE_SECONDS:
                self.stop.set()

    def run(self):
        try:
            with TemporaryDirectory(prefix='cinevoice-hls-') as directory, ThreadPoolExecutor(max_workers=1) as ingest:
                root = Path(directory)
                first_part_time = None
                number = 0
                speech_cache = OrderedDict()
                speech_connection = {}
                try:
                    source = root / 'source-0.mp4'
                    pending = ingest.submit(capture, self.ffmpeg, self.url, self.start, source, self.stop)
                    while not self.stop.is_set():
                        duration, total = pending.result()
                        with self.lock:
                            if total:
                                self.duration = total
                        if duration < .2 or self.stop.is_set():
                            break
                        next_position = self.start + (number + 1) * SEGMENT_SECONDS
                        last = duration < SEGMENT_SECONDS - .15 or (total and next_position >= total - .1)
                        if not last:
                            next_source = root / f'source-{number + 1}.mp4'
                            pending = ingest.submit(capture, self.ffmpeg, self.url, next_position, next_source, self.stop)
                        position = self.start + number * SEGMENT_SECONDS
                        cached = self.audio_cache.slices(position, duration)
                        cues = [] if cached else read_captions(source, self.ffmpeg, self.tesseract, self.stop)
                        if cues and not self.stop.is_set():
                            cues = align_dialogue(source, cues, self.ffmpeg, duration)
                        voice = None
                        while cues and not self.stop.is_set():
                            voice, missing = asyncio.run(narration(
                                cues, root, self.ffmpeg, self.stop, speech_cache, speech_connection,
                            ))
                            if not missing:
                                break
                            with self.lock:
                                self.waiting_for_voice = True
                            # Retry the failed lines; keep successful Nam Minh audio in the session cache.
                            speech_connection['retry_at'] = min(speech_connection.get('retry_at', 0), monotonic() + 2)
                            self.stop.wait(2)
                        if self.stop.is_set():
                            break
                        segment = root / f'{number}.ts'
                        if cached:
                            mux_prepared(self.ffmpeg, source, cached, segment, duration)
                        else:
                            render(self.ffmpeg, source, voice, segment, duration)
                        source.unlink(missing_ok=True)
                        (root / 'line.audio').unlink(missing_ok=True)
                        (root / 'narration.wav').unlink(missing_ok=True)
                        # Prepare three segments immediately, then pace the rolling window.
                        if first_part_time is not None:
                            delay = first_part_time + (number - 2) * SEGMENT_SECONDS - monotonic()
                            if self.stop.wait(max(0, delay)):
                                break
                        with self.lock:
                            self.waiting_for_voice = False
                            self.parts.append((number, duration, segment))
                            self.ready = self.ready or bool(cached) or len(self.parts) >= 2 or last
                            self.cached_segments += bool(cached)
                            self.spoken_segments += bool(voice)
                            if len(self.parts) > WINDOW_SIZE:
                                self.parts.popleft()[2].unlink(missing_ok=True)
                        if first_part_time is None:
                            first_part_time = monotonic()
                        number += 1
                        if last:
                            break
                        source = next_source
                except Exception as error:
                    print(f'Lỗi phiên HLS {self.token[:6]}: {error}', flush=True)
                    with self.lock:
                        self.error = 'Không xử lý được đoạn tiếp theo. Kiểm tra log trên máy chủ.'
                with self.lock:
                    self.ended = True
                    self.ready = bool(self.parts)
                    if not self.ready and not self.error and not self.stop.is_set():
                        self.error = 'Nguồn video không trả về đoạn phát được.'
                self.stop.wait()
                with self.lock:
                    self.parts.clear()
        finally:
            self.finished.set()

    def response(self, resource):
        with self.lock:
            if self.stop.is_set():
                return 410, 'text/plain', b'Session closed'
            self.last_request = monotonic()
            if resource == 'status':
                import json
                return 200, 'application/json', json.dumps({
                    'ready': self.ready, 'ended': self.ended, 'error': self.error,
                    'waitingForVoice': self.waiting_for_voice,
                    'spokenSegments': self.spoken_segments,
                    'cachedSegments': self.cached_segments,
                    'latestSequence': self.parts[-1][0] if self.parts else -1,
                    'duration': self.duration, 'start': self.start,
                    'windowStart': self.start + (self.parts[0][0] if self.parts else 0) * SEGMENT_SECONDS,
                    'segmentSeconds': SEGMENT_SECONDS,
                }).encode()
            if resource == 'index.m3u8':
                if not self.ready:
                    return 503, 'text/plain', b'Preparing stream'
                sequence = self.parts[0][0]
                lines = ['#EXTM3U', '#EXT-X-VERSION:3',
                         f'#EXT-X-TARGETDURATION:{SEGMENT_SECONDS}',
                         f'#EXT-X-MEDIA-SEQUENCE:{sequence}',
                         f'#EXT-X-DISCONTINUITY-SEQUENCE:{sequence}',
                         '#EXT-X-INDEPENDENT-SEGMENTS']
                for number, duration, _ in self.parts:
                    if number > sequence:
                        lines.append('#EXT-X-DISCONTINUITY')
                    lines += [f'#EXTINF:{duration:.3f},', f'{number}.ts']
                if self.ended:
                    lines.append('#EXT-X-ENDLIST')
                return 200, 'application/vnd.apple.mpegurl', ('\n'.join(lines) + '\n').encode()
            for number, _, path in self.parts:
                if resource == f'{number}.ts':
                    return 200, 'video/mp2t', path.read_bytes()
            return 404, 'text/plain', b'Segment expired'
