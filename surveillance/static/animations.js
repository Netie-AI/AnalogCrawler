/**
 * Cute crawler animations: stickman, dino, rolling blocks, infinity zoom.
 */

const Scene = {
  digitalRunning: false,
  analogRunning: false,
  digitalBlocks: 0,
  analogBlocks: 0,
  infinityScale: 1,
  frame: 0,
};

// ── Main hero canvas ──
function initMainScene() {
  const canvas = document.getElementById("scene-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;

  let stickX = 40;
  let brickX = 120;
  let stackH = 0;
  let dinoY = H - 48;
  let dinoVy = 0;
  let dinoJump = false;
  let cactusX = W + 50;
  let legPhase = 0;

  function drawStickman(x, y, push) {
    ctx.strokeStyle = "#7c9cff";
    ctx.lineWidth = 2.5;
    ctx.lineCap = "round";
    legPhase += 0.15;
    const leg = Math.sin(legPhase) * 8;

    ctx.beginPath();
    ctx.arc(x, y - 28, 7, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x, y - 21);
    ctx.lineTo(x, y - 5);
    ctx.moveTo(x, y - 16);
    ctx.lineTo(x + (push ? 14 : 8), y - 10);
    ctx.moveTo(x, y - 16);
    ctx.lineTo(x - 10, y - 8);
    ctx.moveTo(x, y - 5);
    ctx.lineTo(x - 8 + leg, y + 12);
    ctx.moveTo(x, y - 5);
    ctx.lineTo(x + 8 - leg, y + 12);
    ctx.stroke();
  }

  function drawBrick(x, y, w, h, color) {
    ctx.fillStyle = color;
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = "rgba(255,255,255,.2)";
    ctx.strokeRect(x, y, w, h);
  }

  function drawDino(x, y, running) {
    ctx.fillStyle = "#4ae8a0";
    if (running) {
      ctx.fillRect(x, y, 22, 24);
      ctx.fillRect(x + 18, y + 8, 14, 6);
      ctx.fillRect(x + 4, y + 24, 6, 8);
      ctx.fillRect(x + 14, y + 24, 6, 8);
      ctx.fillStyle = "#070b12";
      ctx.fillRect(x + 14, y + 4, 4, 4);
    } else {
      ctx.fillRect(x, y + 8, 20, 20);
      ctx.fillRect(x + 14, y + 4, 10, 6);
    }
  }

  function drawCactus(x, y) {
    ctx.fillStyle = "#2dba7a";
    ctx.fillRect(x, y, 8, 28);
    ctx.fillRect(x - 6, y + 10, 6, 6);
    ctx.fillRect(x + 8, y + 6, 6, 6);
  }

  function loop() {
    ctx.clearRect(0, 0, W, H);

    // Ground
    ctx.strokeStyle = "#1a2535";
    ctx.beginPath();
    ctx.moveTo(0, H - 20);
    ctx.lineTo(W, H - 20);
    ctx.stroke();

    const running = Scene.digitalRunning || Scene.analogRunning;

    // Left: stickman pushing bricks (digital)
    if (Scene.digitalRunning) {
      stickX = 40 + Math.sin(Scene.frame * 0.08) * 4;
      brickX = 130 + Math.sin(Scene.frame * 0.06) * 20;
      if (Scene.frame % 60 < 2) stackH = Math.min(stackH + 1, 8);
      drawStickman(stickX, H - 32, true);
      drawBrick(brickX, H - 36, 28, 16, "#5a7fd4");
      for (let i = 0; i < stackH; i++) {
        drawBrick(170, H - 36 - i * 17, 28, 15, "#7c9cff");
      }
      ctx.fillStyle = "rgba(124,156,255,.5)";
      ctx.font = "10px monospace";
      ctx.fillText("push →", brickX - 10, H - 44);
    } else {
      drawStickman(40, H - 32, false);
    }

    // Right: dino runner (analog)
    if (Scene.analogRunning) {
      cactusX -= 3;
      if (cactusX < -20) cactusX = W + 30 + Math.random() * 80;
      if (cactusX < 80 && cactusX > 50 && !dinoJump) {
        dinoVy = -9;
        dinoJump = true;
      }
      dinoVy += 0.5;
      dinoY += dinoVy;
      if (dinoY >= H - 48) {
        dinoY = H - 48;
        dinoVy = 0;
        dinoJump = false;
      }
      drawCactus(cactusX, H - 48);
      drawDino(60, dinoY, true);
      ctx.fillStyle = "rgba(74,232,160,.5)";
      ctx.font = "10px monospace";
      ctx.fillText("run!", 58, dinoY - 8);
    } else {
      drawDino(60, H - 48, false);
    }

    // Rolling blocks center
    const cx = W * 0.55;
    for (let i = 0; i < 5; i++) {
      const angle = Scene.frame * 0.04 + i * 1.2;
      const bx = cx + Math.cos(angle) * 50;
      const by = H - 50 + Math.sin(angle) * 12;
      ctx.save();
      ctx.translate(bx, by);
      ctx.rotate(angle);
      drawBrick(-8, -8, 16, 16, i % 2 ? "#7c9cff" : "#4ae8a0");
      ctx.restore();
    }

    if (!running) {
      ctx.fillStyle = "rgba(107,125,150,.6)";
      ctx.font = "12px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Start daemons to wake the builders…", W / 2, H / 2);
      ctx.textAlign = "left";
    }

    Scene.frame++;
    requestAnimationFrame(loop);
  }
  loop();
}

// ── Infinity block grid (zoom out as count grows) ──
function renderInfinityBlocks(digitalCount, analogCount, scale) {
  const scene = document.getElementById("infinity-scene");
  if (!scene) return;

  const total = Math.min(120, digitalCount + analogCount);
  const blockSize = Math.max(4, 14 * scale);
  scene.style.setProperty("--bs", blockSize + "px");
  scene.style.gap = Math.max(1, 3 * scale) + "px";
  scene.style.transform = `scale(${scale}) translateZ(0)`;

  const existing = scene.children.length;
  if (existing === total) return;

  scene.innerHTML = "";
  for (let i = 0; i < total; i++) {
    const b = document.createElement("div");
    b.className = "infinity-block " + (i % 3 === 0 ? "analog" : "digital");
    b.style.setProperty("--i", i);
    scene.appendChild(b);
  }
}

// ── Mini panel runners ──
const miniState = { digital: null, analog: null };

function tickMini(id, color, running) {
  const canvas = document.getElementById(id);
  if (!canvas) return;
  if (!miniState[id]) {
    miniState[id] = { x: 0, running: false };
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    (function loop() {
      const st = miniState[id];
      ctx.clearRect(0, 0, W, H);
      ctx.strokeStyle = "#1a2535";
      ctx.beginPath();
      ctx.moveTo(0, H - 8);
      ctx.lineTo(W, H - 8);
      ctx.stroke();
      if (st.running) {
        st.x = (st.x + 2) % (W + 20);
        ctx.fillStyle = color;
        ctx.fillRect(st.x, H - 22, 12, 12);
        ctx.fillRect(st.x + 8, H - 18, 8, 4);
      } else {
        ctx.fillStyle = color + "66";
        ctx.fillRect(10, H - 22, 12, 12);
      }
      requestAnimationFrame(loop);
    })();
  }
  miniState[id].running = running;
}

window.CrawlerAnimations = {
  update(state) {
    Scene.digitalRunning = state.digital?.running;
    Scene.analogRunning = state.analog?.running;
    const bp = state.big_picture || {};
    Scene.digitalBlocks = bp.digital_blocks || 0;
    Scene.analogBlocks = bp.analog_blocks || 0;
    Scene.infinityScale = bp.infinity_scale || 1;
    renderInfinityBlocks(Scene.digitalBlocks, Scene.analogBlocks, Scene.infinityScale);
    tickMini("digital-mini", "#7c9cff", Scene.digitalRunning);
    tickMini("analog-mini", "#4ae8a0", Scene.analogRunning);
  },
  init() {
    initMainScene();
  },
};

document.addEventListener("DOMContentLoaded", () => CrawlerAnimations.init());
