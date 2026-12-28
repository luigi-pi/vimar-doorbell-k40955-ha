// Pure logic of the card's WebRTC / MSE transport choice (no DOM): node tests/test_card_mode.mjs
import {pickMode, modeButton, mediaFor, VIDEO_MODE_ENTITY, MSE_NOTE, DEFAULTS, CARD_VERSION, videoSnapshot, statsText} from '../home-assistant/vimar-door-card.js';
import {readFileSync} from 'node:fs';
let fails = 0;
const eq = (name, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) fails++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (ok ? '' : `  got ${JSON.stringify(got)} want ${JSON.stringify(want)}`)); };

eq('card mode empty by default (integration option decides)', DEFAULTS.mode, '');
eq('no switch key any more', 'mode_switch' in DEFAULTS, false);
eq('option mse, card empty', pickMode('', 'mse'), 'mse');
eq('option webrtc, card empty', pickMode('', 'webrtc'), 'webrtc');
eq('card mode overrides the option', pickMode('webrtc', 'mse'), 'webrtc');
eq('card mse overrides option webrtc', pickMode('mse', 'webrtc'), 'mse');
eq('nothing at all: webrtc', pickMode('', ''), 'webrtc');
eq('option entity missing (undefined): webrtc', pickMode('', undefined), 'webrtc');
eq('unavailable entity state: webrtc', pickMode('', 'unavailable'), 'webrtc');
eq('garbage is ignored', pickMode('javascript:1', 'MSE '), 'mse');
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
eq('option entity', VIDEO_MODE_ENTITY, 'sensor.vimar_k40955_video_mode');
// DEBUG diagnostics: must cope with a WebRTC card that lacks any of the internals
eq('snapshot without a video element', videoSnapshot({}), 'no video element');
eq('snapshot without an element', videoSnapshot(null), 'no video element');
const snap = videoSnapshot({video: {paused: false, readyState: 0, currentTime: 0, videoWidth: 0, videoHeight: 0, muted: false,
  srcObject: {getTracks: () => [{kind: 'video', readyState: 'live', muted: true}]}}});
eq('snapshot marks a track without data', /tracks=video:live\(no-data\)/.test(snap) && /ws=\? pc=\?$/.test(snap), true);
eq('received: video counters', statsText([{type: 'inbound-rtp', kind: 'video', bytesReceived: 5, packetsReceived: 2, packetsLost: 0,
  framesDecoded: 0, keyFramesDecoded: 0}, {type: 'codec'}]), 'video bytes=5 packets=2 lost=0 framesDecoded=0 keyFrames=0');
eq('received: nothing', statsText([]), 'no inbound stream');
console.log('FAILS:', fails); process.exit(fails ? 1 : 0);
