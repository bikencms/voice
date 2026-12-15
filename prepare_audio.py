"""Prepare and resume audio-only AAC caching for the episodes in video.csv."""
import argparse
import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

from dub_audio import episode_sources, narration, render
from dub_cache import AudioCache, SEGMENT_SECONDS
from dub_subtitles import align_dialogue, read_captions
from dubbed_stream import capture, prerequisites


@contextmanager
def episode_lock(cache):
    cache.root.mkdir(parents=True, exist_ok=True)
    with (cache.root / 'preparing.lock').open('a') as lock:
        try:
            if fcntl:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except (BlockingIOError, OSError):
            raise RuntimeError('Tập này đang được chuẩn bị bởi tiến trình khác.') from None
        yield


def prepare_episode(episode, source, ffmpeg, tesseract, stop, max_segments=None):
    cache = AudioCache(episode, source)
    duration = cache.metadata()
    index = 0
    speech_cache = OrderedDict()
    speech_connection = {}
    with episode_lock(cache), TemporaryDirectory(prefix='cinevoice-audio-') as work, \
            ThreadPoolExecutor(max_workers=1) as reader:
        root = Path(work)
        pending = None
        written = 0
        while not stop.is_set() and (duration is None or index * SEGMENT_SECONDS < duration - .15):
            if cache.part(index).is_file() and duration is not None:
                index += 1
                continue
            if max_segments is not None and written >= max_segments:
                break
            source_file = root / f'{index}.mp4'
            if pending is None:
                pending = reader.submit(capture, ffmpeg, source, index * SEGMENT_SECONDS, source_file, stop)
            length, total = pending.result()
            pending = None
            if total and duration is None:
                duration = total
                cache.record_duration(duration)
            if length < .15:
                if duration is None:
                    raise RuntimeError('Không xác định được thời lượng video.')
                break
            last = length < SEGMENT_SECONDS - .15 or (
                duration and (index + 1) * SEGMENT_SECONDS >= duration - .15
            )
            next_index = index + 1
            if not last and (max_segments is None or written + 1 < max_segments):
                while cache.part(next_index).is_file() and duration and next_index * SEGMENT_SECONDS < duration:
                    next_index += 1
                if not duration or next_index * SEGMENT_SECONDS < duration - .15:
                    pending = reader.submit(capture, ffmpeg, source, next_index * SEGMENT_SECONDS,
                                            root / f'{next_index}.mp4', stop)
            cues = read_captions(source_file, ffmpeg, tesseract, stop)
            if cues:
                cues = align_dialogue(source_file, cues, ffmpeg, length)
            voice, missing = None, 0
            for _ in range(3):
                if not cues or stop.is_set():
                    break
                voice, missing = asyncio.run(narration(
                    cues, root, ffmpeg, stop, speech_cache, speech_connection,
                ))
                if not missing:
                    break
                print(f'Tập {episode}, {index * SEGMENT_SECONDS}s: đang chờ Nam Minh', flush=True)
                speech_connection['retry_at'] = min(speech_connection.get('retry_at', 0), monotonic() + 2)
                stop.wait(2)
            if stop.is_set():
                break
            if missing:
                print(f'Tập {episode}, {index * SEGMENT_SECONDS}s: sẽ thử lại sau; giữ nguyên giọng Nam Minh',
                      flush=True)
                source_file.unlink(missing_ok=True)
                if last:
                    break
                index = next_index
                continue
            incomplete = cache.part(index).with_suffix('.partial.m4a')
            incomplete.unlink(missing_ok=True)
            try:
                render(ffmpeg, source_file, voice, incomplete, length, audio_only=True)
                incomplete.replace(cache.part(index))
            finally:
                incomplete.unlink(missing_ok=True)
            source_file.unlink(missing_ok=True)
            written += 1
            print(f'Tập {episode} · {min((index + 1) * SEGMENT_SECONDS, duration or float("inf")):.0f}s âm thanh', flush=True)
            if last:
                if duration is None:
                    cache.record_duration(index * SEGMENT_SECONDS + length)
                break
            index = next_index
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--episode', action='append', type=int, help='Tập ưu tiên; mặc định chuẩn bị toàn bộ.')
    parser.add_argument('--max-segments', type=int, help='Giới hạn số đoạn mới của mỗi tập để chạy thử.')
    args = parser.parse_args()
    if args.max_segments is not None and args.max_segments < 1:
        parser.error('--max-segments phải lớn hơn 0.')
    sources = dict(episode_sources(Path(__file__).with_name('video.csv')))
    ffmpeg, tesseract = prerequisites()
    stop = Event()
    failed = []
    try:
        selected = args.episode or list(sources)
        for episode in selected:
            try:
                prepare_episode(episode, sources[episode], ffmpeg, tesseract, stop, args.max_segments)
            except (KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
                print(f'Tập {episode} chưa hoàn tất: {error}', flush=True)
                failed.append(episode)
        if args.max_segments is None:
            while not stop.wait(15):
                remaining = []
                for episode in selected:
                    if episode not in sources:
                        continue
                    seconds, duration = AudioCache(episode, sources[episode]).coverage()
                    if not duration or seconds < duration - .15:
                        remaining.append(episode)
                if not remaining:
                    break
                for episode in remaining:
                    try:
                        prepare_episode(episode, sources[episode], ffmpeg, tesseract, stop)
                    except (OSError,RuntimeError,subprocess.SubprocessError) as error:
                        print(f'Tập {episode} chưa hoàn tất: {error}', flush=True)
    except KeyboardInterrupt:
        stop.set()
        return 130
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
