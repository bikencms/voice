const toastElement = document.getElementById('toast');

function toast(message) {
  toastElement.textContent = message;
  toastElement.classList.add('show');
  clearTimeout(toastElement.timer);
  toastElement.timer = setTimeout(() => toastElement.classList.remove('show'), 2600);
}

function netflixUrl(titleId) {
  return titleId
    ? `https://www.netflix.com/watch/${encodeURIComponent(titleId)}`
    : 'https://www.netflix.com/browse';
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

function updateClock() {
  document.getElementById('clock').textContent = new Intl.DateTimeFormat('vi-VN', {
    hour: '2-digit', minute: '2-digit', hour12: false
  }).format(new Date());
}

updateClock();
setInterval(updateClock, 30000);

function focusables() {
  return [...document.querySelectorAll('.focusable')].filter(element => element.offsetParent !== null);
}

document.addEventListener('keydown', event => {
  if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter'].includes(event.key)) return;
  const active = document.activeElement;
  if (event.key === 'Enter' && active?.classList.contains('focusable')) {
    active.click();
    return;
  }
  const items = focusables();
  if (!items.length) return;
  if (!items.includes(active)) {
    items[0].focus();
    return;
  }
  event.preventDefault();
  const rect = active.getBoundingClientRect();
  const centerX = rect.left + rect.width / 2;
  const centerY = rect.top + rect.height / 2;
  const horizontal = event.key === 'ArrowRight' || event.key === 'ArrowLeft';
  const candidates = items.filter(item => item !== active).map(item => {
    const next = item.getBoundingClientRect();
    const dx = next.left + next.width / 2 - centerX;
    const dy = next.top + next.height / 2 - centerY;
    const valid = event.key === 'ArrowRight' ? dx > 8
      : event.key === 'ArrowLeft' ? dx < -8
      : event.key === 'ArrowDown' ? dy > 8 : dy < -8;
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
