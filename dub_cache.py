"""Persistent AAC for each episode; source frames stay in temporary files."""
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

SEGMENT_SECONDS = 12
ROOT = Path(__file__).resolve().parent


class AudioCache:
    def __init__(self, episode, source):
        key = sha256(source.encode()).hexdigest()[:16]
        base = Path(os.environ.get('CINEVOICE_AUDIO_CACHE', ROOT / '.cinevoice-audio'))
        self.root = base / f'tap-{episode:02}-{key}'

    def part(self, index):
        return self.root / f'{index:06}.m4a'

    def metadata(self):
        try:
            data = json.loads((self.root / 'duration.json').read_text())
            duration = float(data['duration'])
            return duration if math.isfinite(duration) and duration > 0 else None
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def record_duration(self, duration):
        self.root.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile('w', dir=self.root, delete=False) as temporary:
            path = Path(temporary.name)
            try:
                json.dump({'duration': duration}, temporary)
                temporary.close()
                path.replace(self.root / 'duration.json')
            finally:
                path.unlink(missing_ok=True)

    def coverage(self):
        duration = self.metadata()
        if not duration:
            return 0, None
        parts = sum(path.is_file() for path in self.root.glob('[0-9]' * 6 + '.m4a'))
        return min(parts * SEGMENT_SECONDS, duration), duration

    def slices(self, position, duration):
        total = self.metadata()
        if not total or position + duration > total + .15:
            return ()
        audio = []
        end = position + duration
        while end - position > .001:
            index = int(position // SEGMENT_SECONDS)
            offset = position - index * SEGMENT_SECONDS
            length = min(SEGMENT_SECONDS - offset, end - position)
            file = self.part(index)
            if not file.is_file():
                return ()
            audio.append((file, offset, length))
            position += length
        return audio


def mux_prepared(ffmpeg, source, slices, destination, duration):
    command = [ffmpeg, '-v', 'error', '-nostdin', '-i', str(source)]
    filters = []
    for index, (file, offset, length) in enumerate(slices, 1):
        command += ['-i', str(file)]
        filters.append(f'[{index}:a]atrim=start={offset:.6f},asetpts=PTS-STARTPTS,'
                       f'apad,atrim=duration={length:.6f}[a{index}]')
    inputs = ''.join(f'[a{index}]' for index in range(1, len(slices) + 1))
    filters.append(f'{inputs}concat=n={len(slices)}:v=0:a=1[audio]')
    subprocess.run([
        *command, '-filter_complex', ';'.join(filters), '-map', '0:v:0', '-map', '[audio]',
        '-c:v', 'copy', '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '64k',
        '-t', f'{duration:.6f}', '-f', 'mpegts', str(destination),
    ], check=True, timeout=40)
