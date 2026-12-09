const toastElement = document.getElementById('toast');
const studioForm = document.getElementById('studioForm');
const videoUrlInput = document.getElementById('videoUrl');
const subtitleUrlInput = document.getElementById('subtitleUrl');
const subtitleFileInput = document.getElementById('subtitleFile');
const rightsConfirm = document.getElementById('rightsConfirm');
const studioStatus = document.getElementById('studioStatus');
const studioPlayer = document.getElementById('studioPlayer');
const studioVideo = document.getElementById('studioVideo');
const studioCaption = document.getElementById('studioCaption');
const studioVoice = document.getElementById('studioVoice');
const delayValue = document.getElementById('delayValue');
let cues = [];
let activeCue = -1;
let voiceEnabled = true;
let subtitleDelay = 0;

function toast(message) {
  toastElement.textContent = message;
  toastElement.classList.add('show');
  clearTimeout(toastElement.timer);
  toastElement.timer = setTimeout(() => toastElement.classList.remove('show'), 2600);
}

function setStudioStatus(message, type = '') {
  studioStatus.textContent = message;
  studioStatus.className = `studio-status ${type}`.trim();
}

function netflixUrl(titleId) {
  return titleId ? `https://www.netflix.com/watch/${encodeURIComponent(titleId)}` : 'https://www.netflix.com/browse';
}

function openNetflix(titleId) {
  toast('Đang chuyển sang ứng dụng Netflix…');
  setTimeout(() => window.location.assign(netflixUrl(titleId)), 450);
}

document.querySelectorAll('.netflix-trigger').forEach(button => {
  button.addEventListener('click', () => openNetflix(button.dataset.netflixId));
});

document.getElementById('detailButton').addEventListener('click', () => {
  toast('Trong Netflix, chọn Âm thanh & Phụ đề → Tiếng Việt');
});
document.getElementById('searchButton').addEventListener('click', () => openNetflix());

function parseTimestamp(value) {
  const match = value.trim().replace(',', '.').match(/(?:(\d+):)?(\d{2}):(\d{2}(?:\.\d+)?)/);
  if (!match) return NaN;
  return Number(match[1] || 0) * 3600 + Number(match[2]) * 60 + Number(match[3]);
}

function parseSubtitles(source) {
  const cleaned = source.replace(/^\uFEFF/, '').replace(/\r/g, '').replace(/^WEBVTT[^\n]*\n+/, '');
  return cleaned.split(/\n{2,}/).map(block => {
    const lines = block.split('\n').filter(Boolean);
    const timingIndex = lines.findIndex(line => line.includes('-->'));
    if (timingIndex < 0) return null;
    const [startRaw, endRaw] = lines[timingIndex].split('-->');
    const start = parseTimestamp(startRaw);
    const end = parseTimestamp(endRaw.trim().split(/\s+/)[0]);
    const text = lines.slice(timingIndex + 1).join(' ')
      .replace(/<[^>]+>/g, '').replace(/\\N/gi, ' ').replace(/\{[^}]+\}/g, '').trim();
    return Number.isFinite(start) && Number.isFinite(end) && text ? { start, end, text } : null;
  }).filter(Boolean).sort((a, b) => a.start - b.start);
}

function validateMediaUrl(raw) {
  let url;
  try { url = new URL(raw); } catch { throw new Error('URL video không hợp lệ.'); }
  if (!['http:', 'https:'].includes(url.protocol)) throw new Error('Chỉ hỗ trợ URL HTTP hoặc HTTPS.');
  const extension = url.pathname.toLowerCase().match(/\.(mp4|webm|m4v|ogg|m3u8)$/)?.[1];
  if (!extension) throw new Error('URL phải trỏ trực tiếp tới tệp MP4, WebM, M4V, OGG hoặc M3U8.');
  if (extension === 'm3u8' && !studioVideo.canPlayType('application/vnd.apple.mpegurl')) {
    throw new Error('Trình duyệt này không hỗ trợ HLS gốc. Hãy dùng MP4/WebM hoặc mở trên Android TV hỗ trợ HLS.');
  }
  return url.href;
}

async function readSubtitleSource() {
  const file = subtitleFileInput.files?.[0];
  if (file) return file.text();
  const raw = subtitleUrlInput.value.trim();
  if (!raw) throw new Error('Hãy chọn file hoặc nhập URL phụ đề SRT/VTT.');
  let url;
  try { url = new URL(raw); } catch { throw new Error('URL phụ đề không hợp lệ.'); }
  if (!['http:', 'https:'].includes(url.protocol)) throw new Error('URL phụ đề phải dùng HTTP hoặc HTTPS.');
  const response = await fetch(url.href, { mode: 'cors' });
  if (!response.ok) throw new Error(`Không tải được phụ đề (${response.status}).`);
  return response.text();
}

function openStudioPlayer(mediaUrl, parsedCues) {
  cues = parsedCues;
  activeCue = -1;
  subtitleDelay = 0;
  delayValue.textContent = 'Trễ 0.0s';
  document.getElementById('cueCount').textContent = `${cues.length} CÂU`;
  studioCaption.textContent = 'Đang chờ câu phụ đề đầu tiên…';
  studioPlayer.classList.add('open');
  studioPlayer.setAttribute('aria-hidden', 'false');
  document.body.style.overflow = 'hidden';
  studioVideo.src = mediaUrl;
  studioVideo.volume = voiceEnabled ? .45 : 1;
  studioVideo.load();
  studioVideo.play().catch(() => {});
  setTimeout(() => document.getElementById('closeStudio').focus(), 100);
}

function closeStudioPlayer() {
  studioVideo.pause();
  window.speechSynthesis?.cancel();
  studioPlayer.classList.remove('open');
  studioPlayer.setAttribute('aria-hidden', 'true');
  document.body.style.overflow = '';
  document.getElementById('loadStudio').focus();
}

function speakCue(cue) {
  if (!voiceEnabled || !('speechSynthesis' in window)) return;
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(cue.text);
  utterance.lang = 'vi-VN';
  const duration = Math.max(1, cue.end - cue.start);
  utterance.rate = Math.min(1.35, Math.max(.8, cue.text.length / duration / 12));
  const vietnameseVoice = speechSynthesis.getVoices().find(voice => voice.lang.toLowerCase().startsWith('vi'));
  if (vietnameseVoice) utterance.voice = vietnameseVoice;
  speechSynthesis.speak(utterance);
}

studioForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (!rightsConfirm.checked) {
    setStudioStatus('Bạn cần xác nhận quyền sử dụng video và phụ đề.', 'error');
    rightsConfirm.focus();
    return;
  }
  try {
    setStudioStatus('Đang kiểm tra video và đọc phụ đề…');
    const mediaUrl = validateMediaUrl(videoUrlInput.value.trim());
    const parsedCues = parseSubtitles(await readSubtitleSource());
    if (!parsedCues.length) throw new Error('Không tìm thấy timestamp hợp lệ trong phụ đề.');
    setStudioStatus(`Đã đọc ${parsedCues.length} câu phụ đề.`, 'success');
    openStudioPlayer(mediaUrl, parsedCues);
  } catch (error) {
    setStudioStatus(error.message || 'Không thể mở nội dung này.', 'error');
  }
});

subtitleFileInput.addEventListener('change', () => {
  document.getElementById('fileName').textContent = subtitleFileInput.files?.[0]?.name || 'SRT / VTT';
});

document.getElementById('demoStudio').addEventListener('click', async () => {
  try {
    const response = await fetch('demo.vtt');
    const demoCues = parseSubtitles(await response.text());
    if (demoCues.length !== 4) throw new Error('Phụ đề mẫu không hợp lệ.');
    setStudioStatus('Đang phát video và phụ đề mẫu.', 'success');
    openStudioPlayer('https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4', demoCues);
  } catch (error) {
    setStudioStatus(error.message || 'Không tải được bản mẫu.', 'error');
  }
});

studioVideo.addEventListener('timeupdate', () => {
  const adjustedTime = studioVideo.currentTime + subtitleDelay;
  const index = cues.findIndex(cue => adjustedTime >= cue.start && adjustedTime <= cue.end);
  if (index === activeCue) return;
  activeCue = index;
  if (index < 0) {
    studioCaption.textContent = '';
    return;
  }
  studioCaption.textContent = cues[index].text;
  speakCue(cues[index]);
});

studioVideo.addEventListener('seeking', () => {
  activeCue = -1;
  window.speechSynthesis?.cancel();
});
studioVideo.addEventListener('error', () => {
  toast('Không phát được video. Hãy kiểm tra URL, CORS hoặc định dạng.');
});
document.getElementById('closeStudio').addEventListener('click', closeStudioPlayer);
document.getElementById('studioFullscreen').addEventListener('click', () => studioPlayer.requestFullscreen?.());
studioVoice.addEventListener('click', () => {
  voiceEnabled = !voiceEnabled;
  studioVoice.classList.toggle('active', voiceEnabled);
  studioVoice.querySelector('i').textContent = voiceEnabled ? '✓' : '—';
  studioVideo.volume = voiceEnabled ? .45 : 1;
  if (!voiceEnabled) window.speechSynthesis?.cancel();
  toast(voiceEnabled ? 'Đã bật AI thuyết minh' : 'Đã tắt AI thuyết minh');
});

function changeDelay(amount) {
  subtitleDelay = Math.max(-5, Math.min(5, subtitleDelay + amount));
  delayValue.textContent = `Trễ ${subtitleDelay.toFixed(1)}s`;
  activeCue = -1;
}
document.getElementById('delayDown').addEventListener('click', () => changeDelay(-.5));
document.getElementById('delayUp').addEventListener('click', () => changeDelay(.5));

function updateClock() {
  document.getElementById('clock').textContent = new Intl.DateTimeFormat('vi-VN', { hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date());
}
updateClock();
setInterval(updateClock, 30000);

function focusables() {
  const scope = studioPlayer.classList.contains('open') ? '.studio-player ' : '';
  return [...document.querySelectorAll(`${scope}.focusable`)].filter(element => element.offsetParent !== null);
}

document.addEventListener('keydown', event => {
  if ((event.key === 'Escape' || event.key === 'BrowserBack') && studioPlayer.classList.contains('open')) {
    event.preventDefault();
    closeStudioPlayer();
    return;
  }
  if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter'].includes(event.key)) return;
  const active = document.activeElement;
  if (event.key === 'Enter' && active?.classList.contains('focusable') && !['INPUT'].includes(active.tagName)) {
    active.click();
    return;
  }
  if (event.key === 'Enter') return;
  const items = focusables();
  if (!items.length) return;
  if (!items.includes(active)) { items[0].focus(); return; }
  event.preventDefault();
  const rect = active.getBoundingClientRect();
  const centerX = rect.left + rect.width / 2;
  const centerY = rect.top + rect.height / 2;
  const horizontal = event.key === 'ArrowRight' || event.key === 'ArrowLeft';
  const candidates = items.filter(item => item !== active).map(item => {
    const next = item.getBoundingClientRect();
    const dx = next.left + next.width / 2 - centerX;
    const dy = next.top + next.height / 2 - centerY;
    const valid = event.key === 'ArrowRight' ? dx > 8 : event.key === 'ArrowLeft' ? dx < -8 : event.key === 'ArrowDown' ? dy > 8 : dy < -8;
    const primary = horizontal ? Math.abs(dx) : Math.abs(dy);
    const cross = horizontal ? Math.abs(dy) : Math.abs(dx);
    return { item, valid, score: primary + cross * 2.4 };
  }).filter(candidate => candidate.valid).sort((a, b) => a.score - b.score);
  if (candidates[0]) {
    candidates[0].item.focus();
    candidates[0].item.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' });
  }
});

document.querySelector('.primary').focus();
