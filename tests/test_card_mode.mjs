// Pure logic of the card's WebRTC / MSE switch (no DOM): node tests/test_card_mode.mjs
import {pickMode, modeButton, mediaFor, MODE_KEY, MSE_NOTE, DEFAULTS, CARD_VERSION} from '../home-assistant/vimar-door-card.js';
import {readFileSync} from 'node:fs';
let fails = 0;
const eq = (name, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (ok ? '' : `  got ${JSON.stringify(got)} want ${JSON.stringify(want)}`)); };

eq('default mode is webrtc', DEFAULTS.mode, 'webrtc');
eq('switch shown by default', DEFAULTS.mode_switch, true);
eq('stored choice wins over the configured mode', pickMode('webrtc', 'mse'), 'mse');
eq('stored webrtc wins over configured mse', pickMode('mse', 'webrtc'), 'webrtc');
eq('nothing stored: configured mode', pickMode('mse', null), 'mse');
eq('garbage stored is ignored', pickMode('webrtc', 'javascript:1'), 'webrtc');
eq('list in config is passed through when nothing is stored', pickMode('webrtc,mse', null), 'webrtc,mse');
eq('button for mse', modeButton('mse'), 'mse');
eq('button for MSE with spaces', modeButton(' MSE '), 'mse');
eq('button for webrtc', modeButton('webrtc'), 'webrtc');
eq('a list counts as webrtc', modeButton('webrtc,mse'), 'webrtc');
eq('webrtc keeps the microphone', mediaFor('webrtc', 'video,audio,microphone'), 'video,audio,microphone');
eq('mse drops the microphone', mediaFor('mse', 'video,audio,microphone'), 'video,audio');
eq('mse with only a microphone falls back to video,audio', mediaFor('mse', 'microphone'), 'video,audio');
eq('a list keeps the media as configured', mediaFor('webrtc,mse', 'video,audio,microphone'), 'video,audio,microphone');
eq('note says no microphone and no talking', /no microphone/.test(MSE_NOTE) && /cannot talk/.test(MSE_NOTE), true);
// the integration ships a copy of the card and the version is logged: both must match
eq('integration copy identical to home-assistant copy',
   readFileSync(new URL('../custom_components/vimar_k40955/vimar-door-card.js', import.meta.url), 'utf8') ===
   readFileSync(new URL('../home-assistant/vimar-door-card.js', import.meta.url), 'utf8'), true);
const man = JSON.parse(readFileSync(new URL('../custom_components/vimar_k40955/manifest.json', import.meta.url), 'utf8'));
eq('CARD_VERSION equals manifest version', CARD_VERSION, man.version);
eq('storage key', MODE_KEY, 'vimar-door-card-mode');
console.log('FAILS:', fails); process.exit(fails ? 1 : 0);
