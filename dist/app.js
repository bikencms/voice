const searchForm = document.getElementById('searchForm');
const movieQuery = document.getElementById('movieQuery');
const resultsGrid = document.getElementById('resultsGrid');
const resultsTitle = document.getElementById('resultsTitle');
const resultCount = document.getElementById('resultCount');
const sourceStatus = document.getElementById('sourceStatus');
const player = document.getElementById('player');
const video = document.getElementById('video');
const caption = document.getElementById('caption');
const voiceToggle = document.getElementById('voiceToggle');
const subtitleLabel = document.getElementById('subtitleLabel');
const toastElement = document.getElementById('toast');
let resultStore = new Map();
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

function updateClock() {
  document.getElementById('clock').textContent = new Intl.DateTimeFormat('vi-VN', { hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date());
}
updateClock();
setInterval(updateClock, 30000);

function stripHtml(value = '') {
  const node = document.createElement('div');
  node.innerHTML = Array.isArray(value) ? value.join(' ') : String(value);
  return (node.textContent || '').replace(/\s+/g, ' ').trim();
}

function licenseLabel(value = '') {
  const license = String(Array.isArray(value) ? value[0] : value).toLowerCase();
  if (license.includes('publicdomain') || license.includes('public domain')) return 'Public Domain';
  if (license.includes('zero') || license.includes('cc0')) return 'CC0';
  const match = license.match(/licenses\/(by(?:-sa|-nc|-nd|-nc-sa|-nc-nd)?)\//);
  if (match) return `CC ${match[1].toUpperCase()}`;
  if (license.includes('cc by-sa')) return 'CC BY-SA';
  if (license.includes('cc by')) return 'CC BY';
  return value ? stripHtml(value) : 'Chưa rõ';
}

function allowsAdaptation(value = '') {
  const license = String(Array.isArray(value) ? value[0] : value).toLowerCase();
  if (license.includes('publicdomain') || license.includes('public domain') || license.includes('cc0') || license.includes('zero')) return true;
  return (license.includes('/by/') || license.includes('/by-sa/') || license.includes('cc by') || license.includes('cc by-sa')) && !license.includes('-nc') && !license.includes('-nd');
}

function languageOf(name = '') {
  const normalized = name.toLowerCase();
  if (/(^|[._ -])(vi|vie|vietnamese)([._ -]|$)/.test(normalized)) return 'VI';
  if (/(^|[._ -])(en|eng|english)([._ -]|$)/.test(normalized)) return 'EN';
  return 'SUB';
}

function chooseVideo(files = []) {
  return files.filter(file => /\.(mp4|webm|m4v)$/i.test(file.name || '') && Number(file.size || 0) > 500000)
    .sort((a, b) => {
      const score = file => (/512kb/i.test(file.name) ? 0 : /\.mp4$/i.test(file.name) ? 1 : 2) + Number(file.size || 0) / 1e12;
      return score(a) - score(b);
    })[0] || null;
}

function chooseSubtitle(files = []) {
  const subtitles = files.filter(file => /\.(srt|vtt)$/i.test(file.name || ''));
  return subtitles.find(file => languageOf(file.name) === 'VI') || subtitles.find(file => languageOf(file.name) === 'EN') || subtitles[0] || null;
}

async function searchInternetArchive(term) {
  const clean = term.replace(/["\\()[\]{}:]/g, ' ').replace(/\s+/g, ' ').trim();
  const params = new URLSearchParams({ q: `title:("${clean}") AND mediatype:movies AND licenseurl:*`, rows: '8', page: '1', output: 'json' });
  ['identifier', 'title', 'year', 'licenseurl', 'description', 'creator'].forEach(field => params.append('fl[]', field));
  const response = await fetch(`https://archive.org/advancedsearch.php?${params}`);
  if (!response.ok) throw new Error(`Internet Archive ${response.status}`);
  const payload = await response.json();
  const docs = payload.response?.docs || [];
  return Promise.all(docs.map(async (doc, index) => {
    let metadata = null;
    try {
      const detail = await fetch(`https://archive.org/metadata/${encodeURIComponent(doc.identifier)}`);
      if (detail.ok) metadata = await detail.json();
    } catch {}
    const licenseValue = metadata?.metadata?.licenseurl || doc.licenseurl || '';
    const videoFile = chooseVideo(metadata?.files || []);
    const subtitleFile = chooseSubtitle(metadata?.files || []);
    const base = `https://archive.org/download/${encodeURIComponent(doc.identifier)}/`;
    return {
      id: `ia-${doc.identifier}-${index}`,
      source: 'Internet Archive',
      title: stripHtml(metadata?.metadata?.title || doc.title || doc.identifier),
      year: metadata?.metadata?.year || doc.year || '',
      description: stripHtml(metadata?.metadata?.description || doc.description || 'Mục phim trong thư viện Internet Archive.'),
      license: licenseLabel(licenseValue), licenseRaw: licenseValue,
      sourceUrl: `https://archive.org/details/${encodeURIComponent(doc.identifier)}`,
      image: `https://archive.org/services/img/${encodeURIComponent(doc.identifier)}`,
      videoUrl: videoFile ? base + encodeURIComponent(videoFile.name) : null,
      subtitleUrl: subtitleFile ? base + encodeURIComponent(subtitleFile.name) : null,
      subtitleLanguage: subtitleFile ? languageOf(subtitleFile.name) : null,
      playable: Boolean(videoFile) && allowsAdaptation(licenseValue)
    };
  }));
}

async function searchWikimedia(term) {
  const params = new URLSearchParams({
    action: 'query', generator: 'search', gsrsearch: `${term} filetype:video`, gsrnamespace: '6', gsrlimit: '8',
    prop: 'imageinfo', iiprop: 'url|extmetadata', iiurlwidth: '640', format: 'json', origin: '*'
  });
  const response = await fetch(`https://commons.wikimedia.org/w/api.php?${params}`);
  if (!response.ok) throw new Error(`Wikimedia ${response.status}`);
  const payload = await response.json();
  return Object.values(payload.query?.pages || {}).map((page, index) => {
    const info = page.imageinfo?.[0] || {};
    const meta = info.extmetadata || {};
    const licenseValue = meta.LicenseShortName?.value || meta.UsageTerms?.value || '';
    const videoUrl = info.url || null;
    return {
      id: `wc-${page.pageid}-${index}`,
      source: 'Wikimedia Commons',
      title: stripHtml(meta.ObjectName?.value || page.title?.replace(/^File:/, '') || 'Video Wikimedia'),
      year: stripHtml(meta.DateTimeOriginal?.value || '').slice(0, 10),
      description: stripHtml(meta.ImageDescription?.value || 'Video tự do trên Wikimedia Commons.'),
      license: licenseLabel(licenseValue), licenseRaw: licenseValue,
      sourceUrl: info.descriptionurl || `https://commons.wikimedia.org/?curid=${page.pageid}`,
      image: info.thumburl || null,
      videoUrl,
      subtitleUrl: null,
      subtitleLanguage: null,
      playable: Boolean(videoUrl) && allowsAdaptation(licenseValue)
    };
  });
}

function statusPill(label, state, detail = '') {
  const span = document.createElement('span');
  span.className = `status-pill ${state}`;
  span.textContent = `${label}: ${detail || (state === 'ok' ? 'đã xong' : 'lỗi')}`;
  return span;
}

function createCard(result) {
  const article = document.createElement('article');
  article.className = 'result-card';
  const poster = document.createElement('div');
  poster.className = 'poster';
  if (result.image) {
    const image = document.createElement('img');
    image.src = result.image;
    image.alt = '';
    image.loading = 'lazy';
    image.referrerPolicy = 'no-referrer';
    poster.appendChild(image);
  }
  const source = document.createElement('span'); source.className = 'source-badge'; source.textContent = result.source;
  const license = document.createElement('span'); license.className = 'license'; license.textContent = result.license;
  poster.append(source, license);
  const body = document.createElement('div'); body.className = 'card-body';
  const title = document.createElement('h3'); title.textContent = result.title;
  const meta = document.createElement('p'); meta.className = 'meta'; meta.textContent = [result.year, result.source].filter(Boolean).join(' · ');
  const description = document.createElement('p'); description.className = 'description'; description.textContent = result.description;
  const tracks = document.createElement('div'); tracks.className = 'track-row';
  const videoTrack = document.createElement('span'); videoTrack.className = `track ${result.playable ? 'good' : ''}`; videoTrack.textContent = result.videoUrl ? 'VIDEO' : 'KHÔNG CÓ FILE';
  const subtitleTrack = document.createElement('span'); subtitleTrack.className = `track ${result.subtitleUrl ? 'good' : ''}`; subtitleTrack.textContent = result.subtitleUrl ? `PHỤ ĐỀ ${result.subtitleLanguage}` : 'CHƯA CÓ SUB';
  tracks.append(videoTrack, subtitleTrack);
  const actions = document.createElement('div'); actions.className = 'card-actions';
  const open = document.createElement('a'); open.className = 'open-source focusable'; open.href = result.sourceUrl; open.target = '_blank'; open.rel = 'noopener'; open.textContent = 'Mở nguồn';
  const play = document.createElement('button'); play.className = 'play-source focusable'; play.type = 'button'; play.textContent = result.subtitleUrl ? 'Phát + AI' : 'Phát video'; play.disabled = !result.playable;
  if (result.playable) play.addEventListener('click', () => openPlayer(result.id));
  actions.append(open, play);
  body.append(title, meta, description, tracks, actions);
  article.append(poster, body);
  return article;
}

function renderResults(results, term) {
  resultStore = new Map(results.map(result => [result.id, result]));
  resultsGrid.replaceChildren();
  resultsTitle.textContent = results.length ? `Kết quả cho “${term}”` : `Không tìm thấy “${term}”`;
  resultCount.textContent = `${results.length} kết quả`;
  if (!results.length) {
    const empty = document.createElement('div'); empty.className = 'empty-state';
    const heading = document.createElement('h3'); heading.textContent = 'Không có nguồn mở phù hợp';
    const text = document.createElement('p'); text.textContent = 'Thử tên tiếng Anh, tên gốc hoặc thêm năm phát hành. Phim thương mại còn bản quyền thường không có file tải hợp pháp.';
    empty.append(heading, text); resultsGrid.appendChild(empty); return;
  }
  results.forEach(result => resultsGrid.appendChild(createCard(result)));
}

searchForm.addEventListener('submit', async event => {
  event.preventDefault();
  const term = movieQuery.value.trim();
  if (!term) return;
  resultsTitle.textContent = `Đang tìm “${term}”…`;
  resultCount.textContent = 'Đang tìm';
  resultsGrid.innerHTML = '<div class="empty-state"><b>◌</b><h3>Đang kiểm tra các thư viện mở</h3><p>Đọc metadata, giấy phép, định dạng video và phụ đề…</p></div>';
  sourceStatus.replaceChildren(statusPill('Internet Archive', '', 'đang tìm'), statusPill('Wikimedia', '', 'đang tìm'));
  const settled = await Promise.allSettled([searchInternetArchive(term), searchWikimedia(term)]);
  const results = settled.flatMap(item => item.status === 'fulfilled' ? item.value : []);
  sourceStatus.replaceChildren(
    statusPill('Internet Archive', settled[0].status === 'fulfilled' ? 'ok' : 'error', settled[0].status === 'fulfilled' ? `${settled[0].value.length} mục` : 'không truy cập được'),
    statusPill('Wikimedia', settled[1].status === 'fulfilled' ? 'ok' : 'error', settled[1].status === 'fulfilled' ? `${settled[1].value.length} mục` : 'không truy cập được')
  );
  renderResults(results, term);
  document.getElementById('resultsSection').scrollIntoView({ behavior: 'smooth', block: 'start' });
});

function parseTimestamp(value) {
  const match = value.trim().replace(',', '.').match(/(?:(\d+):)?(\d{2}):(\d{2}(?:\.\d+)?)/);
  return match ? Number(match[1] || 0) * 3600 + Number(match[2]) * 60 + Number(match[3]) : NaN;
}

function parseSubtitles(source) {
  const cleaned = source.replace(/^\uFEFF/, '').replace(/\r/g, '').replace(/^WEBVTT[^\n]*\n+/, '');
  return cleaned.split(/\n{2,}/).map(block => {
    const lines = block.split('\n').filter(Boolean);
    const timingIndex = lines.findIndex(line => line.includes('-->'));
    if (timingIndex < 0) return null;
    const [startRaw, endRaw] = lines[timingIndex].split('-->');
    const start = parseTimestamp(startRaw); const end = parseTimestamp(endRaw.trim().split(/\s+/)[0]);
    const text = lines.slice(timingIndex + 1).join(' ').replace(/<[^>]+>/g, '').replace(/\\N/gi, ' ').replace(/\{[^}]+\}/g, '').trim();
    return Number.isFinite(start) && Number.isFinite(end) && text ? { start, end, text } : null;
  }).filter(Boolean).sort((a, b) => a.start - b.start);
}

async function openPlayer(id) {
  const result = resultStore.get(id);
  if (!result?.videoUrl) return;
  cues = []; activeCue = -1; subtitleDelay = 0; voiceEnabled = true;
  document.getElementById('delayValue').textContent = '0.0s';
  document.getElementById('playerTitle').textContent = result.title;
  document.getElementById('playerLicense').textContent = result.license;
  caption.textContent = '';
  voiceToggle.classList.add('active'); voiceToggle.querySelector('i').textContent = '✓';
  if (result.subtitleUrl) {
    subtitleLabel.textContent = `Đang tải ${result.subtitleLanguage}…`;
    try {
      const response = await fetch(result.subtitleUrl);
      if (!response.ok) throw new Error();
      cues = parseSubtitles(await response.text());
      subtitleLabel.textContent = cues.length ? `${result.subtitleLanguage} · ${cues.length} câu` : 'Phụ đề không hợp lệ';
    } catch { subtitleLabel.textContent = 'Không tải được phụ đề'; }
  } else subtitleLabel.textContent = 'Không có phụ đề';
  voiceToggle.disabled = !cues.length;
  if (!cues.length) {
    voiceToggle.classList.remove('active');
    voiceToggle.querySelector('i').textContent = '—';
  }
  player.classList.add('open'); player.setAttribute('aria-hidden', 'false'); document.body.style.overflow = 'hidden';
  video.src = result.videoUrl; video.volume = cues.length ? .45 : 1; video.load(); video.play().catch(() => {});
  setTimeout(() => document.getElementById('closePlayer').focus(), 100);
}

function closePlayer() {
  video.pause(); window.speechSynthesis?.cancel(); player.classList.remove('open'); player.setAttribute('aria-hidden', 'true'); document.body.style.overflow = '';
}

function speak(cue) {
  if (!voiceEnabled || !cues.length || !window.speechSynthesis) return;
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(cue.text); utterance.lang = 'vi-VN';
  utterance.rate = Math.min(1.35, Math.max(.8, cue.text.length / Math.max(1, cue.end - cue.start) / 12));
  const vietnameseVoice = speechSynthesis.getVoices().find(voice => voice.lang.toLowerCase().startsWith('vi'));
  if (vietnameseVoice) utterance.voice = vietnameseVoice;
  speechSynthesis.speak(utterance);
}

video.addEventListener('timeupdate', () => {
  const time = video.currentTime + subtitleDelay;
  const index = cues.findIndex(cue => time >= cue.start && time <= cue.end);
  if (index === activeCue) return;
  activeCue = index;
  caption.textContent = index >= 0 ? cues[index].text : '';
  if (index >= 0) speak(cues[index]);
});
video.addEventListener('seeking', () => { activeCue = -1; window.speechSynthesis?.cancel(); });
video.addEventListener('error', () => toast('Nguồn video không phát được hoặc máy chủ chặn CORS.'));
document.getElementById('closePlayer').addEventListener('click', closePlayer);
document.getElementById('fullscreen').addEventListener('click', () => player.requestFullscreen?.());
voiceToggle.addEventListener('click', () => {
  voiceEnabled = !voiceEnabled; voiceToggle.classList.toggle('active', voiceEnabled); voiceToggle.querySelector('i').textContent = voiceEnabled ? '✓' : '—';
  video.volume = voiceEnabled ? .45 : 1; if (!voiceEnabled) window.speechSynthesis?.cancel();
});
function changeDelay(amount) { subtitleDelay = Math.max(-5, Math.min(5, subtitleDelay + amount)); document.getElementById('delayValue').textContent = `${subtitleDelay.toFixed(1)}s`; activeCue = -1; }
document.getElementById('delayDown').addEventListener('click', () => changeDelay(-.5));
document.getElementById('delayUp').addEventListener('click', () => changeDelay(.5));

function focusables() {
  const scope = player.classList.contains('open') ? '.player ' : '';
  return [...document.querySelectorAll(`${scope}.focusable`)].filter(element => element.offsetParent !== null && !element.disabled);
}
document.addEventListener('keydown', event => {
  if ((event.key === 'Escape' || event.key === 'BrowserBack') && player.classList.contains('open')) { event.preventDefault(); closePlayer(); return; }
  if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter'].includes(event.key)) return;
  const active = document.activeElement;
  if (event.key === 'Enter' && active?.classList.contains('focusable') && active.tagName !== 'INPUT') { active.click(); return; }
  if (event.key === 'Enter') return;
  const items = focusables(); if (!items.length) return; if (!items.includes(active)) { items[0].focus(); return; }
  event.preventDefault(); const rect = active.getBoundingClientRect(); const cx = rect.left + rect.width / 2; const cy = rect.top + rect.height / 2; const horizontal = /Left|Right/.test(event.key);
  const options = items.filter(item => item !== active).map(item => { const next = item.getBoundingClientRect(); const dx = next.left + next.width / 2 - cx; const dy = next.top + next.height / 2 - cy; const valid = event.key === 'ArrowRight' ? dx > 8 : event.key === 'ArrowLeft' ? dx < -8 : event.key === 'ArrowDown' ? dy > 8 : dy < -8; return { item, valid, score: (horizontal ? Math.abs(dx) : Math.abs(dy)) + (horizontal ? Math.abs(dy) : Math.abs(dx)) * 2.4 }; }).filter(option => option.valid).sort((a, b) => a.score - b.score);
  if (options[0]) { options[0].item.focus(); options[0].item.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' }); }
});
movieQuery.focus();
