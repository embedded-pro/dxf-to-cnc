// Plays a program from above. track: {cutter, moves: [[rapid, x, y, z, minutes], ...]}
function player(root, track) {
  const M = track.moves, end = M[M.length - 1][4], low = M.reduce((a, m) => Math.min(a, m[3]), -0.001);
  root.innerHTML = '<canvas role="img" aria-label="Cutter seen from above"></canvas>' +
    '<div class="bar"><button type="button">Play</button><input type="range" min="0" max="1000" value="0" aria-label="Time">' +
    '<select aria-label="Speed"><option value="0">Whole job in 30 s</option><option value="1">Real speed</option><option value="10">10 times</option></select></div><p class="now"></p>';
  const c = root.querySelector('canvas'), g = c.getContext('2d'), [b, s, v] = root.querySelectorAll('button,input,select'), now = root.querySelector('.now');
  let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
  for (const m of M) { x0 = Math.min(x0, m[1]); x1 = Math.max(x1, m[1]); y0 = Math.min(y0, m[2]); y1 = Math.max(y1, m[2]); }
  const e = track.cutter * 2 + 4, w = x1 - x0 + 2 * e, h = y1 - y0 + 2 * e, k = Math.min(1400 / w, 900 / h);
  c.width = w * k; c.height = h * k;
  const back = document.createElement('canvas'); back.width = c.width; back.height = c.height;
  const p = back.getContext('2d'); p.lineCap = 'round';
  const X = x => (x - x0 + e) * k, Y = y => (y1 + e - y) * k;
  let done = 0, t = 0, on = false, last = 0;
  function stroke(a, m) {
    if (m[0] && m[1] === a[1] && m[2] === a[2]) return;
    const z = Math.max(a[3], m[3]), cut = z < 0;
    p.strokeStyle = cut ? `hsl(215 70% ${78 - 50 * z / low}%)` : '#d99a5b';
    p.lineWidth = cut ? track.cutter * k : 1.5;
    p.beginPath(); p.moveTo(X(a[1]), Y(a[2])); p.lineTo(X(m[1]), Y(m[2])); p.stroke();
  }
  function draw() {
    if (!done || M[done - 1][4] > t) { p.fillStyle = '#e9dcc3'; p.fillRect(0, 0, back.width, back.height); done = 1; }
    while (done < M.length && M[done][4] <= t) { stroke(M[done - 1], M[done]); done++; }
    const a = M[done - 1], n = M[Math.min(done, M.length - 1)], f = n[4] > a[4] ? (t - a[4]) / (n[4] - a[4]) : 0;
    const q = i => a[i] + (n[i] - a[i]) * f;
    g.drawImage(back, 0, 0);
    g.beginPath(); g.arc(X(q(1)), Y(q(2)), Math.max(track.cutter * k / 2, 5), 0, 7); g.fillStyle = q(3) < 0 ? '#c01530' : '#fff'; g.fill(); g.lineWidth = 2; g.strokeStyle = '#1b2530'; g.stroke();
    now.textContent = `${t.toFixed(1)} of ${end.toFixed(1)} min   X ${q(1).toFixed(1)}  Y ${q(2).toFixed(1)}  Z ${q(3).toFixed(1)} mm   ${q(3) < 0 ? 'cutting' : 'above the plate'}`;
    s.value = 1000 * t / end;
  }
  function step(at) {
    if (!on) return;
    t = Math.min(end, t + (at - last) / 60000 * (+v.value || end * 2)); last = at; draw();
    if (t >= end) stop(); else requestAnimationFrame(step);
  }
  function stop() { on = false; b.textContent = 'Play'; }
  b.onclick = () => { if (on) return stop(); if (t >= end) t = 0; on = true; b.textContent = 'Pause'; last = performance.now(); requestAnimationFrame(step); };
  s.oninput = () => { t = end * s.value / 1000; draw(); };
  draw();
}
