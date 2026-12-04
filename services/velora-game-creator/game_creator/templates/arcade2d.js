(() => {
  const meta = window.VELORA_GAME_META;
  const $ = (id) => document.getElementById(id);
  const state = { running: false, finished: false, score: 0, level: 1, lives: 3,
    time: meta.time_limit_seconds, attempts: 0, startedAt: 0 };
  const held = { left: false, right: false, up: false, down: false };
  let game, scene;
  let audio;

  function tone(frequency, duration = 0.1) {
    try {
      audio ||= new (window.AudioContext || window.webkitAudioContext)();
      const oscillator = audio.createOscillator(), gain = audio.createGain();
      oscillator.type = 'sine'; oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.055, audio.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + duration);
      oscillator.connect(gain).connect(audio.destination);
      oscillator.start(); oscillator.stop(audio.currentTime + duration);
    } catch (_) { /* Sound is optional; gameplay continues. */ }
  }
  function hud() {
    $('hud').textContent = `Cristalli ${state.score}/${meta.target} · Livello ${state.level}/2 · Vite ${state.lives} · Tempo ${state.time}s`;
  }
  function finish(result) {
    if (state.finished) return;
    state.finished = true; state.running = false;
    const duration = Date.now() - state.startedAt;
    $('overlay').hidden = false;
    $('heading').textContent = result === 'won' ? 'Hai vinto!' : 'Partita terminata';
    $('subtitle').textContent = `Punteggio ${state.score} · Livello ${state.level} · ${Math.round(duration / 1000)} secondi`;
    $('start').textContent = 'Rigioca';
    tone(result === 'won' ? 880 : 190, 0.3);
    const detail = { type: 'velora.game.result.v1', model_id: meta.model_id,
      game_id: meta.game_id, version: meta.version, result, score: state.score,
      duration_ms: duration, level_reached: state.level,
      attempts: state.attempts, completed_at: new Date().toISOString() };
    window.parent.postMessage(detail, '*');
  }
  function start() {
    if (game) game.destroy(true);
    state.running = true; state.finished = false; state.score = 0; state.level = 1;
    state.lives = 3; state.time = meta.time_limit_seconds;
    state.attempts += 1; state.startedAt = Date.now();
    $('overlay').hidden = true; hud(); tone(520);
    class Arena extends Phaser.Scene {
      create() {
        scene = this;
        this.cameras.main.setBackgroundColor(meta.palette[1]);
        const graphics = this.make.graphics({ x: 0, y: 0 });
        graphics.fillStyle(Phaser.Display.Color.HexStringToColor(meta.palette[0]).color);
        graphics.fillCircle(18, 18, 16); graphics.generateTexture('hero', 36, 36); graphics.clear();
        graphics.fillStyle(Phaser.Display.Color.HexStringToColor(meta.palette[2]).color);
        graphics.fillCircle(12, 12, 10); graphics.generateTexture('gem', 24, 24); graphics.clear();
        graphics.fillStyle(0xfb7185); graphics.fillRoundedRect(1, 1, 28, 28, 5);
        graphics.generateTexture('hazard', 30, 30); graphics.destroy();
        this.add.grid(480, 270, 960, 540, 48, 48, 0, 0, 0xffffff, 0.09);
        this.player = this.physics.add.sprite(480, 270, 'hero').setCollideWorldBounds(true);
        this.player.body.setCircle(16, 2, 2);
        this.player.setDepth(2);
        this.gems = this.physics.add.group({ allowGravity: false });
        this.hazards = this.physics.add.group({ allowGravity: false });
        this.physics.add.overlap(this.player, this.gems, (_player, gem) => {
          gem.destroy(); state.score++; tone(680); hud();
          if (state.score >= meta.target) finish('won');
          else if (state.score === Math.ceil(meta.target / 2) && state.level === 1) {
            state.level = 2; this.spawnHazards(2); hud();
          }
          else this.spawnGem();
        });
        this.physics.add.overlap(this.player, this.hazards, () => {
          if (this.time.now < (this.invulnerableUntil || 0) || state.finished) return;
          this.invulnerableUntil = this.time.now + 900;
          state.lives--; tone(160, 0.25); hud();
          this.tweens.add({ targets: this.player, alpha: 0.3, duration: 120, yoyo: true, repeat: 3 });
          if (state.lives <= 0) finish('lost');
        });
        this.keys = this.input.keyboard.addKeys('W,A,S,D,UP,DOWN,LEFT,RIGHT,R');
        this.spawnGem(); this.spawnHazards(meta.difficulty === 'hard' ? 6 : 4);
        this.time.addEvent({ delay: 1000, loop: true, callback: () => {
          if (!state.running) return;
          state.time--; hud(); if (state.time <= 0) finish('lost');
        }});
      }
      spawnGem() {
        const x = Phaser.Math.Between(55, 905), y = Phaser.Math.Between(55, 485);
        const gem = this.gems.create(x, y, 'gem'); gem.body.setAllowGravity(false);
        this.tweens.add({ targets: gem, scale: { from: 0.75, to: 1.15 }, duration: 550, yoyo: true, repeat: -1 });
      }
      spawnHazards(count) {
        for (let i = 0; i < count; i++) {
          const x = Phaser.Math.Between(65, 895), y = Phaser.Math.Between(65, 475);
          const hazard = this.hazards.create(x, y, 'hazard').setCollideWorldBounds(true).setBounce(1);
          hazard.body.setAllowGravity(false);
          hazard.setVelocity(Phaser.Math.Between(-120, 120), Phaser.Math.Between(-120, 120));
          this.tweens.add({ targets: hazard, angle: 360, duration: 2400, repeat: -1 });
        }
      }
      update() {
        if (!state.running) return;
        if (Phaser.Input.Keyboard.JustDown(this.keys.R)) { start(); return; }
        const x = Number(this.keys.D.isDown || this.keys.RIGHT.isDown || held.right)
          - Number(this.keys.A.isDown || this.keys.LEFT.isDown || held.left);
        const y = Number(this.keys.S.isDown || this.keys.DOWN.isDown || held.down)
          - Number(this.keys.W.isDown || this.keys.UP.isDown || held.up);
        const length = Math.hypot(x, y) || 1;
        this.player.setVelocity(255 * x / length, 255 * y / length);
      }
    }
    game = new Phaser.Game({ type: Phaser.CANVAS, parent: 'game', width: 960, height: 540,
      scale: { mode: Phaser.Scale.FIT, autoCenter: Phaser.Scale.CENTER_BOTH },
      physics: { default: 'arcade', arcade: { debug: false } }, scene: Arena });
  }
  $('start').addEventListener('click', start);
  document.addEventListener('keydown', (event) => {
    if (event.key.toLowerCase() === 'r' && state.finished) start();
  });
  document.querySelectorAll('[data-direction]').forEach((button) => {
    const direction = button.dataset.direction;
    button.addEventListener('pointerdown', (event) => { event.preventDefault(); held[direction] = true; });
    for (const name of ['pointerup', 'pointercancel', 'pointerleave'])
      button.addEventListener(name, () => { held[direction] = false; });
  });
  window.__veloraGame = { getState: () => ({ ...state }), restart: start };
  hud();
})();
