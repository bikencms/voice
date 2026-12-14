const fs = require('node:fs');
const path = require('node:path');
const source = path.join(__dirname, 'cinevoice-player', 'public');
const output = path.join(__dirname, 'dist');
const player = path.join(output, 'player');
const episodes = fs.readFileSync(path.join(source, 'episodes.json'), 'utf8');
if (!Array.isArray(JSON.parse(episodes))) throw new Error('Invalid episode list');
fs.mkdirSync(player, { recursive: true });
for (const file of ['index.html', 'hls.min.js', 'voice.js', 'tesseract.min.js', 'LICENSE']) {
  fs.copyFileSync(path.join(source, file), path.join(player, file));
}
fs.writeFileSync(path.join(output, 'episodes.json'), episodes);
