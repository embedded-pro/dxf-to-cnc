// The machine and the plate in 3D. The cutter removes material from a height map while time passes.
import * as THREE from 'three';
import { OrbitControls } from '/orbit.js';

const SCRAP = 6, TABLE = 12;
const WOOD = [214, 176, 122], METAL = [186, 193, 201], PAPER = [250, 250, 247], DEEP = [72, 60, 46], DARK = [95, 102, 111], INK = [24, 60, 150];

export class View {
  constructor(box) {
    this.box = box;
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    box.append(this.renderer.domElement);
    this.renderer.domElement.setAttribute('role', 'img');
    this.renderer.domElement.setAttribute('aria-label', '3D view of the machine and the plate');
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xdfe5ea);
    this.camera = new THREE.PerspectiveCamera(38, 2, 1, 4000);
    this.orbit = new OrbitControls(this.camera, this.renderer.domElement);
    this.orbit.maxPolarAngle = 1.5;
    this.orbit.addEventListener('change', () => this.draw());
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a94a0, 2.0));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2);
    sun.position.set(-160, 330, 220);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0008;
    sun.shadow.normalBias = 0.6;
    Object.assign(sun.shadow.camera, { left: -280, right: 280, top: 280, bottom: -280, far: 900 });
    this.scene.add(sun);
    this.machine();
    this.look('machine');
    new ResizeObserver(() => this.resize()).observe(box);
    this.resize();
  }

  machine() {
    const mat = (color, metalness = 0.35, roughness = 0.5) => new THREE.MeshStandardMaterial({ color, metalness, roughness });
    const alu = mat(0xb9c0c7), black = mat(0x23272c, 0.1, 0.7), steel = mat(0xd5dade, 0.6, 0.3), red = mat(0xc51f2c, 0, 0.6);
    const add = (g, geo, m, x, y, z, turn) => {
      const o = new THREE.Mesh(geo, m);
      o.position.set(x, y, z);
      if (turn) o.rotation[turn] = Math.PI / 2;
      o.castShadow = o.receiveShadow = true;
      g.add(o);
      return o;
    };
    const B = (x, y, z) => new THREE.BoxGeometry(x, y, z), C = (r, h) => new THREE.CylinderGeometry(r, r, h, 40);
    this.frame = new THREE.Group();
    for (const s of [-1, 1]) {
      add(this.frame, B(20, 40, 430), alu, s * 185, -45, 0);
      add(this.frame, C(5, 420), steel, s * 75, -42, 0, 'x');
      add(this.frame, B(12, 290, 90), alu, s * 201, 75, -95);
    }
    add(this.frame, C(4, 420), steel, 0, -42, 0, 'x');
    for (const s of [-1, 1]) add(this.frame, B(390, 46, 12), alu, 0, -45, s * 215);
    add(this.frame, C(13, 24), black, 0, -45, 232, 'x');
    add(this.frame, B(390, 24, 24), alu, 0, 175, -105);
    add(this.frame, B(390, 24, 24), alu, 0, 95, -105);
    add(this.frame, C(4, 400), steel, 0, 135, -92, 'z');
    add(this.frame, B(46, 46, 46), black, 232, 135, -92);
    add(this.frame, C(10, 8), red, 212, 60, -60, 'z');
    this.scene.add(this.frame);

    this.bed = new THREE.Group();
    this.table = add(this.bed, B(300, TABLE, 200), alu, 0, 0, 0);
    this.scene.add(this.bed);

    this.carriage = new THREE.Group();
    add(this.carriage, B(80, 130, 14), alu, 0, 135, -78);
    this.head = new THREE.Group();
    add(this.head, B(64, 90, 12), alu, 0, 100, -62);
    add(this.head, B(70, 24, 50), alu, 0, 82, -32);
    add(this.head, C(26, 105), steel, 0, 112, 0);
    add(this.head, C(27, 14), black, 0, 168, 0);
    add(this.head, C(10, 22), black, 0, 48, 0);
    this.carriage.add(this.head);
    this.scene.add(this.carriage);
    this.metal = steel;
    this.dark = black;
  }

  load(track, opt) {
    this.M = track.moves;
    this.end = this.M[this.M.length - 1][4];
    this.pen = opt.kind === 'draw';
    this.air = opt.kind === 'air';
    this.r = track.cutter / 2;
    this.thick = this.pen ? 3 : opt.thickness;
    this.top = this.pen ? PAPER : opt.material === 'aluminium' ? METAL : WOOD;
    let [x0, x1, y0, y1] = [1e9, -1e9, 1e9, -1e9];
    for (const m of this.M) { x0 = Math.min(x0, m[1]); x1 = Math.max(x1, m[1]); y0 = Math.min(y0, m[2]); y1 = Math.max(y1, m[2]); }
    const edge = this.pen ? 15 : this.r * 2 + 10;
    Object.assign(this, { x0: x0 - edge, y0: y0 - edge, w: x1 - x0 + 2 * edge, h: y1 - y0 + 2 * edge });
    this.cell = Math.max(0.2, this.r / 6, Math.max(this.w, this.h) / 440);
    this.nx = Math.ceil(this.w / this.cell) + 1;
    this.ny = Math.ceil(this.h / this.cell) + 1;
    for (const o of this.plate || []) { this.bed.remove(o); o.geometry.dispose(); }
    const geo = new THREE.BufferGeometry(), n = this.nx * this.ny;
    const pos = this.pos = new Float32Array(n * 3);
    this.col = new Uint8Array(n * 3);
    for (let j = 0, k = 0; j < this.ny; j++) for (let i = 0; i < this.nx; i++, k += 3) {
      pos[k] = this.x0 + i * this.cell; pos[k + 2] = -(this.y0 + j * this.cell);
    }
    const index = new Uint32Array((this.nx - 1) * (this.ny - 1) * 6);
    for (let j = 0, k = 0; j < this.ny - 1; j++) for (let i = 0; i < this.nx - 1; i++) {
      const a = j * this.nx + i, b = a + this.nx;
      index.set([a, a + 1, b + 1, a, b + 1, b], k); k += 6;
    }
    geo.setIndex(new THREE.BufferAttribute(index, 1));
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('color', new THREE.BufferAttribute(this.col, 3, true));
    const metal = !this.pen && opt.material === 'aluminium';
    const top = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, flatShading: true, metalness: metal ? 0.3 : 0, roughness: metal ? 0.45 : 0.85 }));
    top.frustumCulled = false;
    top.receiveShadow = true;
    const scrap = new THREE.Mesh(new THREE.BoxGeometry(this.w + 16, SCRAP, this.h + 16), new THREE.MeshStandardMaterial({ color: 0x9c8465, roughness: 0.9 }));
    scrap.position.set(this.x0 + this.w / 2, -this.thick - SCRAP / 2 - 0.45, -(this.y0 + this.h / 2));
    scrap.receiveShadow = true;
    this.plate = [top, scrap];
    this.bed.add(top, scrap);
    this.table.position.y = -this.thick - SCRAP - TABLE / 2 - 0.5;
    this.frame.position.y = this.table.position.y + 12;
    this.fitTool();
    this.fresh();
    this.seek(0);
  }

  fitTool() {
    if (this.tool) { this.head.remove(this.tool); this.tool.traverse(o => o.geometry && o.geometry.dispose()); }
    const t = this.tool = new THREE.Group();
    const part = (geo, m, y) => { const o = new THREE.Mesh(geo, m); o.position.y = y; o.castShadow = true; t.add(o); };
    if (this.pen) {
      part(new THREE.CylinderGeometry(3.5, 0.4, 9, 24), this.metal, 4.5);
      part(new THREE.CylinderGeometry(3.5, 3.5, 34, 24), new THREE.MeshStandardMaterial({ color: 0x2456b8, roughness: 0.5 }), 26);
    } else {
      part(new THREE.CylinderGeometry(this.r, this.r, 18, 24), this.metal, 9);
      part(new THREE.CylinderGeometry(Math.max(this.r, 1.6), Math.max(this.r, 1.6), 22, 24), this.metal, 28);
    }
    this.head.add(t);
  }

  fresh() {
    for (let k = 0; k < this.pos.length; k += 3) { this.pos[k + 1] = 0; this.col.set(this.top, k); }
    const side = k => { this.pos[k * 3 + 1] = -this.thick; };
    for (let i = 0; i < this.nx; i++) { side(i); side((this.ny - 1) * this.nx + i); }
    for (let j = 0; j < this.ny; j++) { side(j * this.nx); side(j * this.nx + this.nx - 1); }
    this.done = 1;
    this.part = 0;
    this.t = 0;
  }

  // The cutter stands at x, y, z: lower every cell below it.
  stamp(x, y, z) {
    if (this.pen ? z > 0.01 : z >= 0) return;
    const c = this.cell, r = this.pen ? Math.max(this.r, c * 0.8) : this.r, floor = -this.thick - 0.3;
    const u = (x - this.x0) / c, v = (y - this.y0) / c, q = r / c;
    const i0 = Math.max(1, Math.ceil(u - q)), i1 = Math.min(this.nx - 2, Math.floor(u + q));
    const j0 = Math.max(1, Math.ceil(v - q)), j1 = Math.min(this.ny - 2, Math.floor(v + q));
    const d = Math.max(z, floor), mix = Math.min(1, -d / this.thick);
    const through = z <= -this.thick, a = this.top === METAL ? DARK : DEEP;
    for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) {
      if ((i - u) ** 2 + (j - v) ** 2 > q * q) continue;
      const k = (j * this.nx + i) * 3;
      if (this.pen) { this.col.set(INK, k); continue; }
      if (d >= this.pos[k + 1]) continue;
      this.pos[k + 1] = d;
      for (let n = 0; n < 3; n++) this.col[k + n] = through ? [156, 132, 101][n] * 0.6 : this.top[n] + (a[n] - this.top[n]) * (0.25 + 0.55 * mix);
    }
  }

  // Cut from part f to part g (0..1) of one move.
  cut(a, b, f, g) {
    const L = Math.hypot(b[1] - a[1], b[2] - a[2]), n = Math.max(1, Math.ceil(L * (g - f) / (this.cell * 0.8)));
    for (let s = 0; s <= n; s++) {
      const e = f + (g - f) * s / n;
      this.stamp(a[1] + (b[1] - a[1]) * e, a[2] + (b[2] - a[2]) * e, a[3] + (b[3] - a[3]) * e);
    }
  }

  seek(t, carve = true, place = null) {
    if (!this.M) return;
    t = Math.max(0, Math.min(t, this.end));
    if (t < this.t) this.fresh();
    this.t = t;
    const M = this.M;
    while (this.done < M.length && M[this.done][4] <= t) {
      if (carve) this.cut(M[this.done - 1], M[this.done], this.part, 1);
      this.part = 0;
      this.done++;
    }
    const a = M[this.done - 1], b = M[Math.min(this.done, M.length - 1)];
    const f = b[4] > a[4] ? (t - a[4]) / (b[4] - a[4]) : 0;
    if (carve && f > this.part) this.cut(a, b, this.part, f);
    this.part = f;
    this.at = place || [1, 2, 3].map(i => a[i] + (b[i] - a[i]) * f);
    for (const n of ['position', 'color']) this.plate[0].geometry.attributes[n].needsUpdate = true;
    this.carriage.position.x = this.at[0];
    this.head.position.y = this.at[2];
    this.bed.position.z = this.at[1];
    this.draw();
  }

  look(from) {
    const close = Math.max(90, (this.w || 60) * 1.5, (this.h || 60) * 1.5);
    const [p, t] = {
      machine: [[330, 330, 560], [0, 30, 0]],
      plate: [[close * 0.5, close * 0.75, close * 0.95], [0, 0, 0]],
      top: [[0, close * 1.9, 0.1], [0, 0, 0]],
    }[from];
    this.camera.position.set(...p);
    this.orbit.target.set(...t);
    // From above, the machine would hide the plate.
    this.frame.visible = from !== 'top';
    this.carriage.children.forEach(o => { o.visible = from !== 'top' || o === this.head; });
    this.head.children.forEach(o => { o.visible = from !== 'top' || o === this.tool; });
    this.orbit.update();
    this.draw();
  }

  resize() {
    const w = this.box.clientWidth, h = this.box.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.draw();
  }

  draw() {
    if (this.waiting) return;
    this.waiting = true;
    requestAnimationFrame(() => { this.waiting = false; this.renderer.render(this.scene, this.camera); });
  }
}
