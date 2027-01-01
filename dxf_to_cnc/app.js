const $ = i => document.getElementById(i), all = q => [...document.querySelectorAll(q)];
let view, job, shown, playing = false, last = 0, urls = [], state = { connected: false, ports: [] };

async function ask(path, q) {
  let a;
  try { a = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(q) }); }
  catch { throw new Error('The program behind this page has stopped. Start it again.'); }
  const r = await a.json();
  if (!a.ok) throw new Error(r.error);
  return r;
}

// Tabs
const tabs = [['t-dxf', 'f'], ['t-gc', 'g']];
function tab(k) {
  tabs.forEach(([t, p], i) => { $(t).setAttribute('aria-selected', i === k); $(t).tabIndex = i === k ? 0 : -1; $(p).hidden = i !== k; });
  clear();
}
tabs.forEach(([t], i) => {
  $(t).onclick = () => tab(i);
  $(t).onkeydown = e => { if (/^Arrow(Left|Right)$/.test(e.key)) { tab(1 - i); $(tabs[1 - i][0]).focus(); } };
});

function clear() {
  stop(); job = shown = null;
  $('out').hidden = $('error').hidden = true; $('hint').hidden = false;
}
function fail(m) { $('error').textContent = m; $('error').hidden = false; $('hint').hidden = true; }

async function work(form, run) {
  clear();
  const b = form.querySelector('button:not([type=button])'), t = b.textContent;
  b.disabled = true; b.textContent = 'Working…';
  try { await run(); } catch (e) { clear(); fail(e.message); }
  b.disabled = false; b.textContent = t;
}

$('f').oninput = clear;
$('f').onsubmit = e => {
  e.preventDefault();
  const f = e.target, file = f.file.files[0];
  work(f, async () => {
    const dxf = await new Promise((ok, no) => { const r = new FileReader; r.onload = () => ok(r.result.split(',')[1] || ''); r.onerror = () => no(new Error('Cannot read the file.')); r.readAsDataURL(file); });
    const name = file.name.replace(/\.dxf$/i, ''), q = { dxf, name };
    for (const k of ['material', 'thickness', 'cutter', 'zero']) q[k] = f[k].value;
    const r = await ask('/make', q);
    job = { name, material: q.material, thickness: +q.thickness,
      draw: { kind: 'draw', text: r.draw, track: r.draw_track, notes: ['This draws the true shape of the part once.'] },
      cut: { kind: 'cut', text: r.cut, track: r.track, notes: r.notes } };
    job.size = `${r.width.toFixed(1)} × ${r.height.toFixed(1)} mm. `;
    urls.forEach(URL.revokeObjectURL); urls = [];
    for (const [k, t] of [['draw', '-0-draw.nc'], ['air', '-1-air.nc'], ['cut', '-2-cut.nc']]) {
      const u = URL.createObjectURL(new Blob([r[k]], { type: 'text/plain' }));
      urls.push(u); $('a-' + k).href = u; $('a-' + k).download = name + t;
    }
    $('files').hidden = $('pick').hidden = false;
    await open('cut');
  });
};

$('g').oninput = e => { if (e.target.name !== 'file') clear(); };
$('g').file.onchange = async e => { clear(); if (e.target.files[0]) $('g').text.value = await e.target.files[0].text(); };
$('g').onsubmit = e => {
  e.preventDefault();
  const f = e.target, text = f.text.value;
  work(f, async () => {
    const r = await ask('/open', { text, cutter: f.cutter.value });
    job = { material: f.material.value, thickness: +f.thickness.value, size: '', only: { kind: r.kind, text, track: r.track, errors: r.errors,
      notes: [{ draw: 'This looks like a pen drawing: it touches Z0 and never goes below it.', air: 'This program stays above the plate.', cut: 'This program cuts.' }[r.kind], 'The check knows nothing about your drawing, clamps or cutter.'] } };
    $('files').hidden = $('pick').hidden = true;
    await open('only');
  });
};

async function open(k) {
  stop();
  const p = shown = job[k];
  $('hint').hidden = true; $('out').hidden = false;
  all('#pick button').forEach(b => b.setAttribute('aria-pressed', b.dataset.k === k));
  const M = p.track.moves, end = M[M.length - 1][4];
  $('sum').textContent = `${job.size}About ${end < 1.5 ? '1 minute' : Math.round(end) + ' minutes'}. ` + (p.errors?.length ? '' : k === 'only' ? 'The motion check passed.' : 'The simulation passed.');
  $('notes').replaceChildren(...[...(p.errors || []).map(t => 'Problem: ' + t), ...p.notes].map(t => Object.assign(document.createElement('li'), { textContent: t })));
  try {
    if (!view) { const { View } = await import('/view3d.js'); view = new View($('view')); }
    view.load(p.track, { kind: p.kind, thickness: job.thickness, material: job.material });
    view.look('machine');
    tell();
  } catch (e) { $('view').textContent = 'This browser cannot show 3D: ' + e.message; view = null; }
  buttons();
}
all('#pick button').forEach(b => b.onclick = () => open(b.dataset.k));
all('.looks button').forEach(b => b.onclick = () => view && view.look(b.dataset.l));

// Time
function tell() {
  if (!view?.at) return;
  const [x, y, z] = view.at;
  $('now').textContent = `${view.t.toFixed(1)} of ${view.end.toFixed(1)} min   X ${x.toFixed(1)}  Y ${y.toFixed(1)}  Z ${z.toFixed(1)} mm`;
  $('time').value = 1000 * view.t / view.end;
}
function stop() { playing = false; $('play').textContent = 'Play'; }
function step(now) {
  if (!playing) return;
  view.seek(view.t + (now - last) / 60000 * (+$('speed').value || view.end * 2)); last = now; tell();
  view.t >= view.end ? stop() : requestAnimationFrame(step);
}
$('play').onclick = () => {
  if (playing || !view) return stop();
  if (view.t >= view.end) view.seek(0);
  playing = true; $('play').textContent = 'Pause'; last = performance.now(); requestAnimationFrame(step);
};
$('time').oninput = () => { stop(); if (view) { view.seek(view.end * $('time').value / 1000); tell(); } };

// Run on the machine
function buttons() {
  if (!shown) return;
  const s = state, going = s.job && ['check', 'run'].includes(s.job.phase), draw = shown.kind === 'draw';
  $('run').textContent = draw ? 'Draw it on the machine' : 'Dry run on the machine';
  const why = shown.errors?.length ? 'This program has a problem, so it cannot run.' : going ? 'A program is running.' : !s.connected ? 'Connect in the Machine panel first.' : !s.homed ? 'Press Home in the Machine panel first.' : s.state !== 'Idle' ? 'The machine is not ready.' : '';
  $('run').hidden = going; $('stop2').hidden = !going;
  $('run').disabled = !!why;
  $('why').textContent = why || (draw ? 'The pen draws at Z0. Spindle locked off.' : 'The same path, 5 mm above Z0. Spindle locked off. Cutting starts only from the command line.');
}
$('run').onclick = () => {
  const draw = shown.kind === 'draw';
  if (!confirm(draw ? 'Spindle unplugged, pen tip just on the paper at Z0, paper taped, hand near the red button?' : 'Spindle unplugged, Z0 set on the plate, path clear of clamps, hand near the red button?')) return;
  stop(); view?.seek(0);
  press({ do: 'run', mode: draw ? 'draw' : 'dry', text: shown.text });
};

// Machine panel
const steps = (id, list, on) => $(id).innerHTML = list.map(v => `<label><input type="radio" name="${id}" value="${v}" ${v === on ? 'checked' : ''}><span>${v} mm</span></label>`).join('');
steps('sxy', [0.1, 1, 10, 50], 1); steps('sz', [0.1, 1, 5, 10], 1);
const val = id => +document.querySelector(`[name=${id}]:checked`).value;
const NAMES = { Idle: 'Ready', Jog: 'Moving', Run: 'Running', Home: 'Homing: wait', Alarm: 'Locked: home first', Hold: 'On hold', Silent: 'No answer', Check: 'The machine reads the program. Nothing moves yet' };
let busy = false, ports = '', told = '';
async function press(q) {
  $('merr').textContent = '';
  try { await ask('/machine', q); } catch (e) { $('merr').textContent = e.message; }
  poll();
}
function show(s) {
  state = s;
  $('off').hidden = s.connected; $('on').hidden = !s.connected;
  const j = s.job, going = j && ['check', 'run'].includes(j.phase);
  $('prog').hidden = !going;
  buttons();
  if (!s.connected) {
    const n = s.ports.map(p => p.name + p.text).join();
    if (n !== ports) { ports = n; $('port').replaceChildren(...s.ports.map(p => new Option(p.text.includes(p.name) ? p.text : p.name + ' ' + p.text, p.name))); const c = s.ports.find(p => /CH340/.test(p.text)); if (c) $('port').value = c.name; }
    $('connect').disabled = !s.ports.length; return;
  }
  const idle = s.state === 'Idle', ready = idle && s.homed;
  if (going) {
    if (j.phase === 'run') $('bar').value = j.done; else $('bar').removeAttribute('value');
    if (j.phase === 'run' && view && shown) { view.seek(j.done * view.end, j.mode === 'draw', s.work); tell(); }
  }
  const word = j && { done: 'Finished.', stopped: 'Stopped. Raise Z before the next move.', failed: 'Stopped by a problem: ' + j.error }[j.phase];
  if (word && told !== j.phase) $('merr').textContent = word;
  told = j ? j.phase : '';
  $('st').textContent = (idle && !s.homed ? 'Home first' : NAMES[s.state] || s.state) + (s.state === 'Run' && j ? ` ${Math.floor(j.done * 100)} %` : '') + (s.switches ? ', switch pressed: ' + s.switches : '');
  const r = document.querySelectorAll('tbody tr');
  [s.work, s.machine].forEach((v, i) => [...r[i].cells].slice(1).forEach((c, k) => c.textContent = v && s.homed ? v[k].toFixed(i ? 1 : 2) : '–'));
  all('.j,.z').forEach(b => b.disabled = !ready);
  $('home').disabled = $('disc').disabled = !(idle || s.state === 'Alarm');
  $('reset').disabled = going || s.state === 'Home' || s.state === 'Jog';
  if (s.error) $('merr').textContent = s.error;
}
async function poll() {
  if (busy) return; busy = true;
  try { show(await (await fetch('/machine')).json()); }
  catch { all('.j,.z,#run').forEach(b => b.disabled = true); $('st').textContent = 'No connection to the program'; }
  busy = false;
}
setInterval(poll, 400); poll();
$('connect').onclick = () => press({ do: 'connect', port: $('port').value });
$('stop').onclick = $('stop2').onclick = () => press({ do: 'stop' });
$('reset').onclick = () => press({ do: 'reset' });
$('disc').onclick = () => press({ do: 'disconnect' });
$('home').onclick = () => confirm('Spindle unplugged, path clear, hand near the red button? The spindle goes up first, then X and the table move.') && press({ do: 'home' });
all('.j').forEach(b => b.onclick = () => { all('.j,.z').forEach(x => x.disabled = true); press({ do: 'jog', axis: b.dataset.a, mm: b.dataset.s * val(b.dataset.a === 'Z' ? 'sz' : 'sxy') }); });
all('.z').forEach(b => b.onclick = () => press({ do: 'zero', axes: b.dataset.z }));
