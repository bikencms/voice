const fs = require('node:fs');
const path = require('node:path');
const source = path.join(__dirname, 'cinevoice-player', 'public');
const output = path.join(__dirname, 'dist');
const player = path.join(output, 'player');
const episodes = fs.readFileSync(path.join(source, 'episodes.json'), 'utf8');
if (!Array.isArray(JSON.parse(episodes))) throw new Error('Invalid episode list');
fs.mkdirSync(player, { recursive: true });
// Vercel can serve the player at /player without a trailing slash.
const html = fs.readFileSync(path.join(source, 'index.html'), 'utf8');
fs.writeFileSync(path.join(player, 'index.html'), html.replace(/(<script src=")\.\//g, '$1/player/'));
for (const file of ['hls.min.js', 'voice.js', 'tesseract.min.js', 'LICENSE']) {
  fs.copyFileSync(path.join(source, file), path.join(player, file));
}
fs.writeFileSync(path.join(output, 'episodes.json'), episodes);
// Pre-encoded dubbed episodes (HLS) served at /vod/...
const vod = path.join(__dirname, 'vod');
if (fs.existsSync(vod)) fs.cpSync(vod, path.join(output, 'vod'), { recursive: true });
