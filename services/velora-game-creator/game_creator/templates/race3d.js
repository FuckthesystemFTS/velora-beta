(() => {
  const meta = window.VELORA_GAME_META;
  const $ = (id) => document.getElementById(id);
  const held = { left: false, right: false, up: false, down: false };
  const state = { running: false, finished: false, score: 0, lap: 0, lives: 3,
    time: meta.time_limit_seconds, speed: 0, attempts: 0, startedAt: 0 };
  let scene, camera, renderer, car, wheels = [], obstacles = [], progress = 0;
  let lane = 0, last = 0, lastSecond = 0, collisionAt = -10, audio;
  const radius = 35, keys = new Set();
  function tone(frequency, duration = 0.1) {
    try {
      audio ||= new (window.AudioContext || window.webkitAudioContext)();
      const oscillator = audio.createOscillator(), gain = audio.createGain();
      oscillator.type = 'triangle'; oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.06, audio.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + duration);
      oscillator.connect(gain).connect(audio.destination);
      oscillator.start(); oscillator.stop(audio.currentTime + duration);
    } catch (_) { }
  }
  function hud() {
    $('hud').textContent = `Giri ${state.lap}/${meta.target} · Checkpoint ${state.score} · Vite ${state.lives} · ${Math.round(state.speed * 3.6)} km/h · ${state.time}s`;
  }
  function finish(result) {
    if (state.finished) return;
    state.finished = true; state.running = false;
    const duration = Date.now() - state.startedAt;
    $('overlay').hidden = false;
    $('heading').textContent = result === 'won' ? 'Gara completata!' : 'Gara terminata';
    $('subtitle').textContent = `Giri ${state.lap}/${meta.target} · Checkpoint ${state.score} · ${Math.round(duration/1000)} secondi`;
    $('start').textContent = 'Rigioca'; tone(result === 'won' ? 900 : 180, 0.32);
    window.parent.postMessage({ type: 'velora.game.result.v1', model_id: meta.model_id,
      game_id: meta.game_id, version: meta.version, result, score: state.score,
      duration_ms: duration, level_reached: Math.min(meta.target, state.lap + 1),
      attempts: state.attempts, completed_at: new Date().toISOString() }, '*');
  }
  function makeScene() {
    if (renderer) { renderer.dispose(); renderer.domElement.remove(); }
    scene = new THREE.Scene(); scene.background = new THREE.Color(meta.palette[1]);
    scene.fog = new THREE.Fog(meta.palette[1], 70, 185);
    camera = new THREE.PerspectiveCamera(65, 16 / 9, 0.1, 260);
    renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'low-power' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(960, 540, false);
    $('game').replaceChildren(renderer.domElement);
    scene.add(new THREE.HemisphereLight(0xcfe8ff, 0x203040, 2.4));
    const light = new THREE.DirectionalLight(0xffffff, 2.5);
    light.position.set(35, 75, 20); scene.add(light);
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(300, 300),
      new THREE.MeshLambertMaterial({ color: 0x173b38 }));
    ground.rotation.x = -Math.PI / 2; ground.position.y = -0.05; scene.add(ground);
    const road = new THREE.Mesh(new THREE.RingGeometry(radius - 6, radius + 6, 96),
      new THREE.MeshLambertMaterial({ color: 0x29354a, side: THREE.DoubleSide }));
    road.rotation.x = -Math.PI / 2; road.position.y = 0.02; scene.add(road);
    const stripeMaterial = new THREE.MeshBasicMaterial({ color: meta.palette[2] });
    for (let i = 0; i < 32; i++) {
      const angle = 2 * Math.PI * i / 32;
      const stripe = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.025, 0.12), stripeMaterial);
      stripe.position.set(radius * Math.cos(angle), 0.05, radius * Math.sin(angle));
      stripe.rotation.y = -angle; scene.add(stripe);
    }
    const checkpointMaterial = new THREE.MeshBasicMaterial({ color: 0x67e8f9, transparent: true, opacity: 0.8 });
    for (let i = 0; i < 4; i++) {
      const angle = (i + 1) * Math.PI / 2;
      const marker = new THREE.Mesh(new THREE.BoxGeometry(10, 0.04, 0.5), checkpointMaterial);
      marker.position.set(radius * Math.cos(angle), 0.1, radius * Math.sin(angle));
      marker.rotation.y = -angle; scene.add(marker);
    }
    const bodyMaterial = new THREE.MeshStandardMaterial({ color: meta.palette[0], roughness: 0.35, metalness: 0.2 });
    car = new THREE.Group();
    const body = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.9, 4), bodyMaterial);
    body.position.y = 1.05; car.add(body);
    const cabin = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.65, 1.9),
      new THREE.MeshStandardMaterial({ color: 0x9bd5f7, transparent: true, opacity: 0.85 }));
    cabin.position.set(0, 1.8, -0.25); car.add(cabin);
    wheels = [];
    for (const x of [-1.25, 1.25]) for (const z of [-1.3, 1.3]) {
      const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, 0.3, 12),
        new THREE.MeshStandardMaterial({ color: 0x111827 }));
      wheel.rotation.z = Math.PI / 2; wheel.position.set(x, 0.5, z);
      car.add(wheel); wheels.push(wheel);
    }
    scene.add(car);
    obstacles = [];
    const count = meta.difficulty === 'hard' ? 12 : 7;
    for (let i = 0; i < count; i++) {
      const angle = 0.42 + i * (2 * Math.PI - 0.7) / count;
      const offset = (i % 3 - 1) * 2.2;
      const cone = new THREE.Mesh(new THREE.ConeGeometry(0.9, 2.3, 8),
        new THREE.MeshLambertMaterial({ color: 0xfb7185 }));
      cone.position.set((radius + offset) * Math.cos(angle), 1.15,
        (radius + offset) * Math.sin(angle));
      scene.add(cone); obstacles.push({ angle, offset, mesh: cone });
    }
  }
  function start() {
    try { makeScene(); } catch (_) {
      $('heading').textContent = 'WebGL non disponibile';
      $('subtitle').textContent = 'Apri il gioco in un browser con WebGL attivo.';
      $('overlay').hidden = false; return;
    }
    Object.assign(state, { running: true, finished: false, score: 0, lap: 0,
      lives: 3, time: meta.time_limit_seconds, speed: 0 });
    state.attempts++; state.startedAt = Date.now();
    progress = 0; lane = 0; collisionAt = -10; last = performance.now(); lastSecond = last;
    $('overlay').hidden = true; hud(); tone(520); requestAnimationFrame(frame);
  }
  function frame(now) {
    if (!state.running) return;
    const dt = Math.min(0.05, Math.max(0, (now - last) / 1000)); last = now;
    if (keys.has('arrowup') || keys.has('w') || held.up) state.speed = Math.min(28, state.speed + 14 * dt);
    else state.speed = Math.max(0, state.speed - 5 * dt);
    if (keys.has('arrowdown') || keys.has('s') || held.down) state.speed = Math.max(0, state.speed - 20 * dt);
    const steer = Number(keys.has('arrowright') || keys.has('d') || held.right)
      - Number(keys.has('arrowleft') || keys.has('a') || held.left);
    lane = Math.max(-4.3, Math.min(4.3, lane + steer * 6 * dt));
    const before = progress;
    progress += state.speed * dt / radius;
    for (let checkpoint = Math.floor(before / (Math.PI / 2)) + 1;
         checkpoint <= Math.floor(progress / (Math.PI / 2)); checkpoint++) {
      state.score++; tone(740);
    }
    state.lap = Math.floor(progress / (2 * Math.PI));
    if (state.lap >= meta.target) { finish('won'); return; }
    const angle = progress % (2 * Math.PI), trackRadius = radius + lane;
    car.position.set(trackRadius * Math.cos(angle), 0, trackRadius * Math.sin(angle));
    car.rotation.y = -angle - Math.PI / 2;
    for (const wheel of wheels) wheel.rotation.x += state.speed * dt * 1.4;
    for (const obstacle of obstacles) {
      const difference = Math.abs(Math.atan2(Math.sin(angle - obstacle.angle), Math.cos(angle - obstacle.angle)));
      if (difference < 0.045 && Math.abs(lane - obstacle.offset) < 1.65 && now - collisionAt > 1500) {
        collisionAt = now; state.lives--; state.speed *= 0.25; tone(160, 0.25);
        if (state.lives <= 0) { finish('lost'); return; }
      }
    }
    const tangent = new THREE.Vector3(-Math.sin(angle), 0, Math.cos(angle));
    const wanted = car.position.clone().addScaledVector(tangent, -15).add(new THREE.Vector3(0, 8, 0));
    camera.position.lerp(wanted, Math.min(1, dt * 5));
    camera.lookAt(car.position.x, 1, car.position.z);
    renderer.render(scene, camera);
    if (now - lastSecond >= 1000) {
      const elapsed = Math.floor((now - lastSecond) / 1000);
      state.time = Math.max(0, state.time - elapsed);
      lastSecond += elapsed * 1000;
      if (state.time <= 0) { finish('lost'); return; }
    }
    hud(); requestAnimationFrame(frame);
  }
  $('start').addEventListener('click', start);
  document.addEventListener('keydown', (event) => {
    const key = event.key.toLowerCase(); keys.add(key);
    if (key.startsWith('arrow')) event.preventDefault();
    if (key === 'r' && state.finished) start();
  });
  document.addEventListener('keyup', (event) => keys.delete(event.key.toLowerCase()));
  document.querySelectorAll('[data-direction]').forEach((button) => {
    const direction = button.dataset.direction;
    button.addEventListener('pointerdown', (event) => { event.preventDefault(); held[direction] = true; });
    for (const name of ['pointerup', 'pointercancel', 'pointerleave'])
      button.addEventListener(name, () => { held[direction] = false; });
  });
  window.__veloraGame = { getState: () => ({ ...state }), restart: start };
  hud();
})();
