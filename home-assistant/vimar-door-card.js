/* Vimar K40955 door card: one dashboard card instead of the Door + Door live views (T43).
 *
 * Layout (top to bottom): video, "slide to open the gate" row, status line, round Answer / Hang up buttons.
 * Video: the AlexxIT WebRTC card (custom:webrtc-camera) is put in place of the placeholder without navigation
 * and without a page reload: when the view is opened (autostart), on a tap on the placeholder, or when the HA
 * call of the logged-in user starts. Hang up / end of that call removes it again (the WebRTC card then closes
 * the stream and releases the microphone after its own 5 s disconnect delay); it stays off until the placeholder
 * is tapped or the view is opened again.
 * App in the background / screen off / tab hidden: the video is closed at once, in the visibilitychange handler.
 * The WebRTC card does the same after a 5 s timer, but the Android app freezes the WebView's timers
 * (WebView.pauseTimers) while it is in the background: that timer never ran, the go2rtc consumer and the
 * microphone stayed on until the app was force-stopped. A call this phone holds is left alone (screen-off
 * hang-up and the 120 s limit still apply) unless hidden_ends_call is set.
 * While the video is shown the indoor monitor is in use ("viewing"): with autostart do not make this view the
 * first view of the dashboard.
 *
 * Runs in the browser only: no backend component, no polling, no timers. It only reacts to state updates HA
 * already sends to the dashboard and to the page's visibility. It sends the same commands as the two views did:
 *   Answer    -> script.vimar_answer {user: <id of the logged-in user>}
 *   Hang up   -> mqtt.publish <topic>/end_remote, except in state viewing/idle (T38: no "41" while mainapp's
 *                live session is still open)
 *   Open gate -> mqtt.publish <topic>/open_gate
 * Log: opening / closing of the video, with the reason, goes to Home Assistant's log as logger custom_components.vimar_k40955.card (system_log.write),
 * filtered by the same verbosity selector as the other Vimar components (input_select.vimar_log_level).
 *
 * Video transport (WebRTC / MSE): chosen in the integration's options (Settings > Devices & services > Vimar K40955 >
 * the cogwheel). WebRTC = video, door audio and the phone's microphone (talk-back). MSE = video and door audio only, NO
 * microphone: you cannot talk to the door. MSE goes through the normal Home Assistant address, so it also works on a mobile
 * network where WebRTC cannot connect (symmetric NAT, docs/04-home-assistant.md 4.9). The integration publishes the choice
 * as the state of VIDEO_MODE_ENTITY; a card key `mode: webrtc|mse` overrides it for that card. A change applies the next
 * time the video is started (a running video keeps its transport; no restart, T35).
 *
 * Install: copy this file to /config/www/, add the dashboard resource /local/vimar-door-card.js (JavaScript
 * module), then use the card:
 *   type: custom:vimar-door-card
 * Optional keys with their defaults: see DEFAULTS below.
 */

export const DEFAULTS = {
  stream: 'vimar_k40955',                           // go2rtc stream name
  call_state: 'sensor.vimar_k40955_call_state',
  owner: 'input_text.vimar_call_owner',             // HA user id of the person who answered (set by the script)
  priority: 'input_button.vimar_monitor_priority',  // pressed when someone swipes the monitor's remote page (T57)
  answer_script: 'vimar_answer',
  save_script: 'vimar_save_picture',                // the video's save (floppy) button: HA saves the picture in
                                                    // /media/vimar/. '' = the WebRTC card's browser download
  topic: 'vimar/k40955/cmd',
  mode: '',                                         // '' = the integration's option (see above), or 'webrtc' / 'mse' for this card
  media: 'video,audio,microphone',                  // 'microphone' is dropped in MSE mode
  muted: false,                                     // needs "Autoplay videos" in the Android companion app (T42)
  autostart: true,                                  // open the video when the view is opened (idle / viewing only)
  autostart_ringing: false,                         // also during a ring. mainapp treats a live session opened
                                                    // during a ring as an app answer (T41): only with the T41
                                                    // bridge installed (Answer then takes the call over)
  hidden_ends_call: false,                          // page hidden during a call THIS phone holds: false = the video
                                                    // stays (screen-off hang-up / 120 s limit apply), true = Hang up
  log: true,                                        // write to the HA log (logger custom_components.vimar_k40955.card)
  log_level: 'input_select.vimar_log_level',        // verbosity selector shared with the other Vimar components
};

/** Same as "version" in custom_components/vimar_k40955/manifest.json (the release number). Logged once per page load, so
 *  a log shows which copy of this file the browser or the phone app really runs. */
export const CARD_VERSION = '1.0.7';
let versionLogged = false;
let camCount = 0;                                  // numbers the video elements in the DEBUG log

const LOG_LEVELS = ['ERROR', 'WARNING', 'INFO', 'DEBUG'];

/** Is a message of this level written, given the selector's state? Unknown / unavailable selector: INFO. */
export function logAllowed(level, selected) {
  const want = LOG_LEVELS.indexOf(level);
  let have = LOG_LEVELS.indexOf(String(selected || '').toUpperCase());
  if (have < 0) have = LOG_LEVELS.indexOf('INFO');
  return want >= 0 && want <= have;
}

/** State written by the integration (options: Video transport). */
export const VIDEO_MODE_ENTITY = 'sensor.vimar_k40955_video_mode';

/** Text shown when MSE is the transport. */
export const MSE_NOTE = 'MSE: video and door audio only, no microphone. You cannot talk to the door.';
export const PENDING_NOTE = 'The running video keeps its transport; the changed option applies the next time the video is started.';

/** Transport to use: this card's own `mode` if valid, else the integration's option, else WebRTC. */
export function pickMode(cfgMode, option) {
  for (const v of [cfgMode, option]) {
    const m = String(v == null ? '' : v).trim().toLowerCase();
    if (m === 'webrtc' || m === 'mse') return m;
  }
  return 'webrtc';
}

/** Normalised transport of a mode value (anything but 'mse' counts as WebRTC). */
export function modeButton(mode) {
  return String(mode).trim().toLowerCase() === 'mse' ? 'mse' : 'webrtc';
}

/** media for the WebRTC card: MSE has no microphone path, so it is dropped there (no permission prompt either). */
export function mediaFor(mode, media) {
  if (modeButton(mode) !== 'mse') return media;
  const m = String(media).split(',').map(x => x.trim()).filter(x => x && x !== 'microphone');
  return (m.length ? m : ['video', 'audio']).join(',');
}

/* ---- logic (no DOM; tested with node, test/logic_test.mjs) --------------------------------------------- */

/** New model after a state update. m = {live, myCall}: live = stream shown, myCall = this user holds the HA call. */
export function onState(m, st, owner, me, ringVideo) {
  const mine = st === 'answered_HA' && !!me && owner === me;
  if (mine && !m.myCall) return {live: true, myCall: true};       // my call started (button, notification, reload)
  if (!mine && m.myCall) {
    // my call is over: stop the stream. Owner cleared while the call still runs: keep the picture.
    return {live: st === 'answered_HA' ? m.live : false, myCall: false};
  }
  // R3 (docs/09): someone else answered -> video off here. Not in answered_app: with the cloud blocked that is
  // our own viewer opened during the ring (T41), which the takeover Answer needs. Owner still empty: wait.
  if (m.live && !m.myCall && (st === 'answered_monitor' || (st === 'answered_HA' && !!owner && owner !== me))) {
    return {live: false, myCall: false};
  }
  // T50: a ring while this phone only watches. mainapp freezes the picture, ends the session 10 s later, and the
  // reconnect makes it stand down with the ringtone still playing (answered_app, Answer locked ~40 s). Closing
  // the video now keeps the ring a normal ring; it comes back after Answer. Not with autostart_ringing (B1 fix).
  if (m.live && !m.myCall && st === 'ringing' && !ringVideo) return {live: false, myCall: false};
  return m;
}

/** May the video open by itself when the view is opened? Never during a call held elsewhere (a live session
 *  opened after an answer at the indoor unit gets no frames and is reset), never with an unknown state. */
export function autoStartAllowed(cfg, st) {
  return !!cfg.autostart && startAllowed(cfg, st);
}

/** May the video be started here at all (view opened or Start video tapped)? Only in idle / viewing. Not during a
 *  ring: a viewer opened then makes mainapp stand down with its ringtone still playing (answered_app, T41/T48),
 *  unless autostart_ringing (needs the B1 fix, docs/09 step C). Not during a call held elsewhere (R3). */
/** Swipe on the indoor monitor (input_button pressed, T57) less than 60 s ago: no autostart, so the phone does not
 *  take the monitor back. state = the input_button's state (ISO time of the last press). */
export function priorityRecent(state, now) {
  const t = Date.parse(state);
  return !isNaN(t) && now - t >= 0 && now - t < 60000;
}

export function startAllowed(cfg, st) {
  if (st === 'idle' || st === 'viewing') return true;
  return st === 'ringing' && !!cfg.autostart_ringing;
}

/** R4 (docs/09, option 1): only the owner of the HA call ends it with end_remote; on every other phone and in
 *  every other state Hang up only removes the local stream. myCall covers an owner cleared during the call. */
export function hangupPublishes(st, owner, me, myCall) {
  return st === 'answered_HA' && (myCall || (!!me && owner === me));
}

/** Text under the buttons; '' = hidden. persons = [{user_id, name}]. */
export function statusText(st, owner, persons) {
  if (st === 'ringing') return 'Incoming call';
  if (st === 'answered_monitor') return 'Answered at the indoor unit';
  if (st === 'answered_app') return 'Video opened during the ring: Answer after the ringtone (~40 s)';
  if (st === 'answered_HA') {
    const p = persons.find(x => x.user_id === owner);
    return 'Answered by ' + (p ? p.name : 'another device');
  }
  return '';
}

/* ---- DEBUG diagnostics: why does a video stay on loading? Read only, nothing here changes the video. ------- */

/** State of the WebRTC card's video and connection, as one line. video, pc, wsState, pcState and the mode label are
 *  internals of that card: whatever is missing shows as '?' or is left out. A track marked (no-data) gets no media. */
export function videoSnapshot(cam) {
  try {
    const v = cam && cam.video;
    if (!v) return 'no video element';
    const val = x => (x === undefined || x === null ? '?' : x);
    const tracks = v.srcObject && v.srcObject.getTracks
      ? v.srcObject.getTracks().map(t => `${t.kind}:${t.readyState}${t.muted ? '(no-data)' : ''}`).join(',')
      : '';
    const root = cam.shadowRoot || cam;
    const label = root.querySelector && root.querySelector('.mode');
    return `paused=${val(v.paused)} readyState=${val(v.readyState)} time=${Number(v.currentTime || 0).toFixed(1)} ` +
      `size=${val(v.videoWidth)}x${val(v.videoHeight)} muted=${val(v.muted)} tracks=${tracks || 'none'} ` +
      `label='${label ? String(label.textContent || '').trim() : '?'}' ws=${val(cam.wsState)} pc=${val(cam.pcState)}` +
      (cam.pc ? ` connection=${val(cam.pc.connectionState)} ice=${val(cam.pc.iceConnectionState)}` : '');
  } catch (e) {
    return 'unreadable: ' + (e && e.message);
  }
}

/** What the phone received, from RTCPeerConnection.getStats(). */
export function statsText(report) {
  const out = [];
  report.forEach(s => {
    if (s.type !== 'inbound-rtp') return;
    out.push(`${s.kind} bytes=${s.bytesReceived} packets=${s.packetsReceived}` +
      (s.kind === 'video' ? ` lost=${s.packetsLost} framesDecoded=${s.framesDecoded} keyFrames=${s.keyFramesDecoded}` : ''));
  });
  return out.join('; ') || 'no inbound stream';
}

/* ---- card ---------------------------------------------------------------------------------------------- */

const CSS = `
  ha-card { overflow: hidden; }
  .video { position: relative; width: 100%; aspect-ratio: 11 / 9; background: #000; }
  .video.live { aspect-ratio: auto; }
  .ph { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center;
        justify-content: center; gap: 8px; color: #fff; background: none; border: 0; width: 100%;
        font: inherit; cursor: pointer; }
  .ph ha-icon { --mdc-icon-size: 96px; }
  .ph[hidden] { display: none; }
  .ph.off { cursor: default; opacity: 0.6; }
  .slide { position: relative; margin: 12px; height: 56px; border-radius: 28px; overflow: hidden;
        background: var(--secondary-background-color); touch-action: pan-y; user-select: none;
        -webkit-user-select: none; }
  .slide .label { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
        color: var(--secondary-text-color); pointer-events: none; }
  .slide .fill { position: absolute; left: 0; top: 0; bottom: 0; width: 0; background: var(--primary-color);
        opacity: 0.25; pointer-events: none; }
  .slide .thumb { position: absolute; left: 4px; top: 4px; width: 48px; height: 48px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center; cursor: grab; color: #fff;
        background: var(--primary-color); touch-action: none; }
  .slide.done .thumb { background: #43a047; }
  .slide:not(.drag) .thumb, .slide:not(.drag) .fill { transition: transform 0.2s, width 0.2s; }
  .status { min-height: 1.4em; padding: 4px 12px; text-align: center; font-weight: 500; }
  .row { display: flex; justify-content: space-evenly; padding: 8px 12px 20px; }
  .row button { width: 76px; height: 76px; border-radius: 50%; border: 0; cursor: pointer; color: #fff;
        display: flex; align-items: center; justify-content: center; }
  .row button ha-icon { --mdc-icon-size: 36px; }
  .row button:active { filter: brightness(0.85); }
  .answer { background: #43a047; }
  .hangup { background: #e53935; }
  .hangup.local { background: #757575; }
  .answer.on { box-shadow: 0 0 0 5px rgba(67,160,71,0.35); }
  .answer.ring { animation: ring 0.8s ease-in-out infinite alternate; }
  @keyframes ring { from { transform: scale(1); } to { transform: scale(1.12); } }
  .err { padding: 12px; color: var(--error-color, red); }
  .mnote[hidden] { display: none; }
  .mnote { padding: 4px 12px 0; text-align: center; color: var(--secondary-text-color); font-size: 0.9em; }
`;

// The WebRTC card's own style: as in door_views.yaml (no fullscreen / picture-in-picture buttons).
const CAM_STYLE = `
  .fullscreen { display: none !important; }
  .pictureinpicture { display: none !important; }
  .volume { --mdc-icon-size: 50px !important; width: 50px !important; color: white !important;
            background: rgba(100,0,0,0.65) !important; border-radius: 50%; }
`;

if (typeof customElements !== 'undefined' && !customElements.get('vimar-door-card')) {
  class VimarDoorCard extends HTMLElement {
    setConfig(config) {
      this._cfg = Object.assign({}, DEFAULTS, config);
      this._modeNow = pickMode(this._cfg.mode, '');
      this._m = {live: false, myCall: false};
      this._key = '';
      this._cam = null;
      if (this.shadowRoot) this._build();
    }

    getCardSize() { return 9; }

    connectedCallback() {
      if (!this.shadowRoot) { this.attachShadow({mode: 'open'}); this._build(); }
      if (!this._onVis) this._onVis = () => this._visibility();
      document.addEventListener('visibilitychange', this._onVis);
      this._auto = true;
      if (this._hass) this._update();
    }

    disconnectedCallback() {                 // view left: stop the stream; re-check the call state on return
      document.removeEventListener('visibilitychange', this._onVis);
      if (this._m.live) this._closed('view left');
      this._m = {live: false, myCall: false};
      this._key = '';
      this._auto = false;
      this._show();
    }

    /** Page hidden / visible (app to the background, screen off, tab switch). */
    _visibility() {
      const hidden = document.visibilityState === 'hidden';
      if (!hidden) { this._log('DEBUG', 'page visible again, video ' + (this._m.live ? 'open' : 'closed')); return; }
      if (!this._m.live) {
        // The video was closed moments ago (Hang up, call ended, ring ended): the WebRTC card closes its stream by a
        // 5 s timer that starts when its element is removed, and the Android app freezes that timer as soon as the page
        // is hidden (screen off right after the hang-up), so the go2rtc consumer, the relay and the indoor monitor's
        // video session would stay open. Release it now. Only the element that is NOT on screen is touched.
        const released = !!(this._cam && !this._cam.parentNode) && this._release();
        this._log('DEBUG', 'page hidden, no video open' +
          (released ? ': stream released now (the 5 s timer would not run in the background)' : ''));
        return;
      }
      if (this._m.myCall && !this._cfg.hidden_ends_call) {
        this._log('INFO', 'page hidden during my HA call: video kept (hidden_ends_call is off; the screen-off ' +
          'hang-up and the 120 s limit still end the call)');
        return;
      }
      if (this._m.myCall) { this._hangup('page hidden'); return; }   // hidden_ends_call: same as the Hang up button
      // Close the media NOW, inside the event. Not through the WebRTC card's own 5 s timer: the Android app
      // pauses the WebView's timers while it is in the background (WebView.pauseTimers), so that timer would not
      // run until the app is opened again, and the go2rtc consumer and the microphone would stay on.
      this._diag('closing (page hidden)');
      this._diagDone = true;                  // _show() would only see the closed element
      try {
        if (this._cam && typeof this._cam.ondisconnect === 'function') this._cam.ondisconnect();
      } catch (e) {
        this._log('WARNING', 'closing the stream on page hidden failed: ' + (e && e.message));
      }
      this._closed('page hidden (app in the background, screen off or tab hidden)');
      this._m = {live: false, myCall: this._m.myCall};
      this._key = '';
      this._update();
    }

    /** Write one line to the HA log (logger custom_components.vimar_k40955.card), if the selector allows its level. Never throws. */
    _log(level, msg) {
      try {
        if (!this._cfg.log || !this._hass || !this._hass.callService) return;
        const sel = this._hass.states[this._cfg.log_level];
        if (!logAllowed(level, sel && sel.state)) return;
        const d = new Date(), pad = (n, w = 2) => String(n).padStart(w, '0');
        const clock = `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`;
        const who = (this._hass.user && this._hass.user.name) || '?';
        const app = /Home ?Assistant/i.test(navigator.userAgent || '') ? 'app' : 'browser';   // the app says "Home Assistant/<version>"
        // the phone's clock and the page's visibility are in the text: system_log stamps the time HA received it
        // (late, if the app was frozen), so the two show whether the event reached HA when it happened
        const p = this._hass.callService('system_log', 'write',
          {logger: 'custom_components.vimar_k40955.card', level: level.toLowerCase(), message: `[${who}/${app} ${clock} ${document.visibilityState}] ${msg}`});
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (e) { /* logging must never break the card */ }
    }

    /** Close the WebRTC card's stream now. Its own close is a 5 s timer after its element is removed, and the Android
     *  app does not run timers while the page is hidden (screen off, app in the background): the phone would stay a
     *  go2rtc consumer, keeping the relay and the indoor monitor's video session open, until the app is force-stopped.
     *  Returns true when the element's ondisconnect() ran. Never throws. */
    _release() {
      try {
        if (this._cam && typeof this._cam.ondisconnect === 'function') { this._cam.ondisconnect(); return true; }
      } catch (e) {
        this._log('WARNING', 'releasing the stream failed: ' + (e && e.message));
      }
      return false;
    }

    _debugOn() {
      const sel = this._hass && this._hass.states[this._cfg.log_level];
      return !!(this._cfg.log && this._hass && logAllowed('DEBUG', sel && sel.state));
    }

    /** DEBUG: snapshot of the video now, then what was received so far (asynchronous). */
    _diag(why) {
      const cam = this._cam, id = this._camId;
      if (!cam || !this._debugOn()) return;
      this._log('DEBUG', `cam#${id} ${why}: ${videoSnapshot(cam)}`);
      try {
        if (cam.pc && cam.pc.getStats) {
          cam.pc.getStats().then(r => this._log('DEBUG', `cam#${id} ${why}, received: ${statsText(r)}`)).catch(() => {});
        }
      } catch (e) { /* diagnostics must never break the card */ }
    }

    /** DEBUG: log what the video element does (first picture, waiting, stalled, ...). Once per element. */
    _watchVideo() {
      const cam = this._cam, id = this._camId, v = cam && cam.video;
      if (!v || !v.addEventListener || v.vimarWatched) return;
      v.vimarWatched = true;
      for (const ev of ['loadeddata', 'playing', 'waiting', 'stalled', 'pause', 'error']) {
        v.addEventListener(ev, () => {
          if (this._debugOn()) this._log('DEBUG', `cam#${id} video event ${ev}: ${videoSnapshot(cam)}`);
        });
      }
    }

    _opened(why) { this._log('INFO', 'video opened: ' + why); }
    _closed(why) { this._log('INFO', 'video closed: ' + why); }

    set hass(hass) {
      this._hass = hass;
      if (this._cam && this._m.live) this._cam.hass = hass;
      if (this.isConnected && this.shadowRoot) this._update();
    }

    _state() { const s = this._hass.states[this._cfg.call_state]; return s ? s.state : 'unknown'; }
    _owner() { const s = this._hass.states[this._cfg.owner]; return s ? s.state : ''; }
    _prio() { const s = this._hass.states[this._cfg.priority]; return s ? s.state : ''; }
    _me() { return (this._hass.user && this._hass.user.id) || ''; }

    _build() {
      const r = this.shadowRoot;
      r.innerHTML = `<style>${CSS}</style>
        <ha-card>
          <div class="video"><button class="ph"><ha-icon icon="mdi:play-circle-outline"></ha-icon>
            <span>Start video</span></button></div>
          <div class="mnote" hidden>${MSE_NOTE}</div>
          <div class="slide"><div class="fill"></div><div class="label">Slide to open the gate</div>
            <div class="thumb"><ha-icon icon="mdi:key-variant"></ha-icon></div></div>
          <div class="status"></div>
          <div class="row">
            <button class="answer" aria-label="Answer"><ha-icon icon="mdi:phone"></ha-icon></button>
            <button class="hangup" aria-label="Hang up"><ha-icon icon="mdi:phone-hangup"></ha-icon></button>
          </div>
        </ha-card>`;
      r.querySelector('.ph').addEventListener('click', () => this._start());
      r.querySelector('.answer').addEventListener('click', () => this._answer());
      r.querySelector('.hangup').addEventListener('click', () => this._hangup());
      this._syncMode();
      this._slider(r.querySelector('.slide'));
    }

    /** Slide-to-open: the gate command is sent only when the thumb is released at the right end. */
    _slider(el) {
      const thumb = el.querySelector('.thumb'), fill = el.querySelector('.fill'), label = el.querySelector('.label');
      let x0 = 0, max = 0, dx = 0, on = false;
      const set = v => { thumb.style.transform = `translateX(${v}px)`; fill.style.width = v ? `${v + 52}px` : '0'; };
      const end = fire => {
        if (!on) return;
        on = false;
        el.classList.remove('drag');
        if (fire && max > 0 && dx >= max * 0.9) {
          this._gate();
          el.classList.add('done');
          label.textContent = 'Gate command sent';
          set(max);
          setTimeout(() => { el.classList.remove('done'); label.textContent = 'Slide to open the gate'; set(0); }, 1500);
        } else set(0);
      };
      thumb.addEventListener('pointerdown', ev => {
        if (el.classList.contains('done')) return;
        on = true; dx = 0; x0 = ev.clientX; max = el.clientWidth - thumb.offsetWidth - 8;
        el.classList.add('drag');
        try { thumb.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
        ev.preventDefault();
      });
      thumb.addEventListener('pointermove', ev => {
        if (!on) return;
        dx = Math.max(0, Math.min(max, ev.clientX - x0));
        set(dx);
      });
      thumb.addEventListener('pointerup', () => end(true));
      thumb.addEventListener('pointercancel', () => end(false));
    }

    /** React to a HA state update. Does nothing unless call state, owner or the stream flag changed. */
    _update() {
      if (!versionLogged && this._hass) { versionLogged = true; this._log('INFO', 'card ' + CARD_VERSION + ' loaded'); }
      const st = this._state(), owner = this._owner();
      this._refreshMode();
      const prio = this._prio();
      if (this._prioSeen !== undefined && prio !== this._prioSeen && this._m.live) {
        this._m = {live: false, myCall: false};  // T57: swipe on the monitor: it has priority (R3, G6)
        this._closed('swipe on the indoor monitor (it has priority)');
      }
      this._prioSeen = prio;
      if (this._auto) {                        // first update after the view was opened
        this._auto = false;
        if (autoStartAllowed(this._cfg, st) && !priorityRecent(prio, Date.now())) {
          this._m = {live: true, myCall: this._m.myCall};
          this._opened('view opened (autostart), call state ' + st);
        } else {
          this._log('DEBUG', `view opened, no autostart (call state ${st}, autostart ${this._cfg.autostart}, ` +
            `monitor priority ${priorityRecent(prio, Date.now()) ? 'recent' : 'not recent'})`);
        }
      }
      // T56: a ring that ends unanswered (ringing / answered_app -> idle) leaves the outdoor camera off while the
      // LAN session stays open: black video for as long as the view stays open. Close it like the monitor does.
      if (this._m.live && !this._m.myCall && st === 'idle' && (this._prevSt === 'ringing' || this._prevSt === 'answered_app')) {
        this._m = {live: false, myCall: false};
        this._closed(`ring ended unanswered (${this._prevSt} -> idle): the outdoor camera is off`);
      }
      if (this._prevSt !== st) this._log('DEBUG', `call state ${this._prevSt || '?'} -> ${st}, owner '${owner}'`);
      this._prevSt = st;
      const before = this._m;
      this._m = onState(this._m, st, owner, this._me(), !!this._cfg.autostart_ringing);
      if (!before.live && this._m.live) this._opened(`my HA call started (${st})`);
      if (before.live && !this._m.live) {
        this._closed(before.myCall ? `my HA call ended (${st})`
          : st === 'ringing' ? 'a ring started while this phone only watched (video after Answer)'
          : st === 'answered_monitor' ? 'answered at the indoor unit'
          : `answered by another device (${st})`);
      }
      const key = st + '|' + owner + '|' + this._m.live;
      if (key === this._key) return;
      this._key = key;
      const r = this.shadowRoot;
      const answer = r.querySelector('.answer');
      answer.classList.toggle('on', st === 'answered_HA');
      answer.classList.toggle('ring', st === 'ringing');
      const ends = hangupPublishes(st, owner, this._me(), this._m.myCall);
      const hb = r.querySelector('.hangup');
      hb.classList.toggle('local', !ends);
      const can = startAllowed(this._cfg, st), ph = r.querySelector('.ph');
      ph.disabled = !can;
      ph.classList.toggle('off', !can);
      ph.querySelector('ha-icon').setAttribute('icon', can ? 'mdi:play-circle-outline' : 'mdi:video-off-outline');
      ph.querySelector('span').textContent = can ? 'Start video' : st === 'ringing' ? 'Video after Answer' : 'No video';
      hb.setAttribute('aria-label', ends ? 'Hang up' : 'Close video');
      hb.title = ends ? 'Hang up' : 'Close video (the call goes on)';
      const persons = Object.values(this._hass.states)
        .filter(s => s.entity_id.startsWith('person.'))
        .map(s => ({user_id: s.attributes.user_id, name: s.attributes.friendly_name || s.entity_id}));
      r.querySelector('.status').textContent = statusText(st, owner, persons);
      this._show();
      this._syncMode();
    }

    /** Put the WebRTC card or the placeholder into the video area, according to this._m.live. */
    _show() {
      if (!this.shadowRoot) return;
      const box = this.shadowRoot.querySelector('.video');
      const ph = box.querySelector('.ph');
      if (!this._m.live) {
        if (this._cam && this._cam.parentNode) {
          if (!this._diagDone) this._diag('closing');
          this._diagDone = false;
          this._removedAt = Date.now();
          this._cam.remove();   // WebRTC card closes after its 5 s delay ...
          // ... unless the page is hidden: a video that ends then (my HA call ended by the screen-off hang-up, the ring
          // ended, the call was taken over) would never see that timer run. Close it now. (If the page becomes
          // hidden a moment AFTER this, _visibility() does the same.)
          if (document.visibilityState === 'hidden' && this._release()) {
            this._log('DEBUG', 'video closed while the page is hidden: stream released now (the 5 s timer would not run in the background)');
          }
        }
        box.classList.remove('live');
        ph.hidden = false;
        const err = box.querySelector('.err'); if (err) err.remove();
        return;
      }
      if (this._cam && this._cam.parentNode) return;
      if (!customElements.get('webrtc-camera')) {
        // T53: opened from the notification, the app starts cold and this card can be ready before the WebRTC
        // card's resource has loaded. Wait for it instead of giving up (before: error until the next update).
        if (!box.querySelector('.err')) {
          const e = document.createElement('div');
          e.className = 'err';
          e.textContent = 'Loading the WebRTC Camera card…';
          box.appendChild(e);
        }
        if (!this._waitCam) {
          this._waitCam = true;
          customElements.whenDefined('webrtc-camera').then(() => {
            this._waitCam = false;
            const err = box.querySelector('.err'); if (err) err.remove();
            if (this._m.live && this.isConnected) this._show();
          });
        }
        return;
      }
      if (this._cam && this._camMode !== this._modeNow) {   // not on screen here (returned above otherwise)
        this._release();                      // a recently removed element may still hold its stream
        this._cam = null;
      }
      if (!this._cam) {                       // one element, reused: a quick stop/start keeps one connection
        this._camMode = this._modeNow;
        this._camId = ++camCount;
        this._removedAt = 0;
        this._cam = document.createElement('webrtc-camera');
        this._cam.setConfig({
          streams: [{url: this._cfg.stream, mode: this._modeNow, media: mediaFor(this._modeNow, this._cfg.media)}],
          muted: this._cfg.muted, ui: true, style: CAM_STYLE,
        });
        // The WebRTC card's save (floppy) button calls its saveScreenshot(), a download in the browser.
        // Replace it on this element: Home Assistant saves the picture with the ring pictures instead.
        if (this._cfg.save_script) this._cam.saveScreenshot = () => this._save();
      }
      this._cam.hass = this._hass;
      ph.hidden = true;
      box.classList.add('live');
      box.appendChild(this._cam);
      this._watchVideo();
      if (this._debugOn()) {
        this._log('DEBUG', `cam#${this._camId} shown, ` + (this._removedAt
          ? `element reused (removed ${((Date.now() - this._removedAt) / 1000).toFixed(1)} s ago)` : 'new element') +
          `, mode ${this._camMode}: ${videoSnapshot(this._cam)}`);
      }
    }

    /** The option may change at any time; it is taken over only while no video is shown (applies from the next start). */
    _refreshMode() {
      const o = this._hass && this._hass.states[VIDEO_MODE_ENTITY];
      const want = pickMode(this._cfg.mode, o ? o.state : '');
      if (want !== this._wantSeen) {
        this._log('INFO', `video transport option: ${this._wantSeen || '(first read)'} -> ${want}` +
          `${want === 'mse' ? ' (no microphone, no talk-back)' : ''}${o ? '' : ' [no option entity: default]'}`);
        this._wantSeen = want;
      }
      if (!this._m.live) this._modeNow = want;
      this._wantNow = want;
      this._syncMode();
    }

    /** Note under the video: MSE has no talk-back; and when a running video still has the other transport. */
    _syncMode() {
      const r = this.shadowRoot;
      if (!r) return;
      const pending = !!(this._m.live && this._cam && this._wantNow && this._camMode !== this._wantNow);
      const note = [modeButton(this._modeNow) === 'mse' ? MSE_NOTE : '', pending ? PENDING_NOTE : ''].filter(Boolean).join(' ');
      const el = r.querySelector('.mnote');
      el.textContent = note;
      el.hidden = !note;
    }

    _start() {
      if (!startAllowed(this._cfg, this._state())) {
        this._log('DEBUG', 'Start video tapped but not allowed in call state ' + this._state());
        return;
      }
      this._refreshMode();
      this._opened('Start video tapped, call state ' + this._state());
      this._m = {live: true, myCall: this._m.myCall};
      this._key = '';
      this._update();
    }

    _answer() {
      // If the video already plays muted (autoplay refused sound), this tap may switch the sound on.
      try { if (this._cam && this._cam.video && this._cam.video.muted) this._cam.video.muted = false; } catch (e) { /* ignore */ }
      // The stream is not opened here: it opens when the bridge reports answered_HA for this user (onState),
      // so a live session never starts during the ring (T41: mainapp would treat it as an app answer).
      this._hass.callService('script', this._cfg.answer_script, {user: this._me()});
    }

    _hangup(why) {
      const ends = hangupPublishes(this._state(), this._owner(), this._me(), this._m.myCall);
      if (ends) {
        this._hass.callService('mqtt', 'publish', {topic: this._cfg.topic + '/end_remote', payload: 'PRESS'});
      }
      this._closed(`${typeof why === 'string' ? why : 'button'}: ${ends ? 'Hang up, end_remote published' : 'video closed, the call goes on'}`);
      this._m = {live: false, myCall: this._m.myCall};
      this._key = '';
      this._update();
    }

    _save() {
      const say = (message) => this.dispatchEvent(new CustomEvent('hass-notification',
        {detail: {message}, bubbles: true, composed: true}));
      Promise.resolve(this._hass.callService('script', this._cfg.save_script, {}))
        .then(() => say('Picture saved (Media > vimar)'), () => say('The picture could not be saved'));
    }

    _gate() {
      this._hass.callService('mqtt', 'publish', {topic: this._cfg.topic + '/open_gate', payload: 'PRESS'});
    }
  }

  customElements.define('vimar-door-card', VimarDoorCard);
  window.customCards = window.customCards || [];
  window.customCards.push({type: 'vimar-door-card', name: 'Vimar door card',
    description: 'Vimar K40955: video, slide to open the gate, Answer / Hang up in one card'});
}
