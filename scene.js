import * as T from "three";
export function mount(el, config, urls) {
  const r = new T.WebGLRenderer({ antialias: true }),
    scene = new T.Scene(),
    cam = new T.OrthographicCamera(-1, 1, 1, -1, 0.1, 8);
  cam.position.z = 4;
  const geo = new T.PlaneGeometry(2, 2, 120, 120),
    p = geo.attributes.position;
  // Build a facial relief with eye sockets, cheeks, brow, nose and jaw.
  for (let i = 0; i < p.count; i++) {
    let x = p.getX(i),
      y = p.getY(i),
      a = Math.abs(x);
    let bump = (u, v, w, h) =>
      Math.exp(-(((a - u) / w) ** 2 + ((y - v) / h) ** 2));
    p.setZ(
      i,
      0.38 * bump(0, 0.15, 0.57, 0.83) +
        0.13 * bump(0, -0.04, 0.095, 0.22) +
        0.07 * bump(0.31, -0.04, 0.17, 0.15) -
        0.068 * bump(0.26, 0.27, 0.13, 0.08) +
        0.05 * bump(0.24, 0.4, 0.25, 0.08) +
        0.07 * bump(0, -0.29, 0.2, 0.08) +
        0.055 * bump(0, -0.49, 0.19, 0.11),
    );
  }
  let ready = 0,
    loader = new T.TextureLoader(),
    images = urls.map((url) => loader.load(url, () => ready++));
  let uniforms = {
    a: { value: images[0] },
    b: { value: images[1] },
    c: { value: images[2] },
    m: { value: config.current.mode },
    s: { value: -1 },
    t: { value: 0 },
  };
  const mat = new T.ShaderMaterial({
    uniforms,
    vertexShader: `varying vec2 v;void main(){v=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: `uniform sampler2D a,b,c;uniform float m,s,t;varying vec2 v;
 void main(){vec3 base=texture2D(a,v).rgb;vec3 result=texture2D(c,v).rgb;
 vec3 rgb=mix(mix(base,texture2D(b,v).rgb,min(m,1.)),result,max(0.,m-1.));
 float scan=exp(-abs(v.y-fract(t*.125)*1.6+.3)*130.);
 rgb+=vec3(.08,.15,.23)*scan*smoothstep(.46,.6,v.x)*(1.-abs(m-1.));
 if(s>=0.)rgb=gl_FragCoord.x<s?base:result;
 gl_FragColor=vec4(rgb,1.);}`,
  });
  let face = new T.Mesh(geo, mat);
  scene.add(face);
  const pts = [];
  for (let j = 17; j < 98; j += 4)
    for (let i = 61; i < 98; i += 4) {
      let k = j * 121 + i,
        x = p.getX(k),
        y = p.getY(k);
      if ((x / 0.52) ** 2 + ((y - 0.12) / 0.71) ** 2 < 1)
        pts.push(x, y, p.getZ(k) + 0.003);
    }
  const dots = new T.Points(
    new T.BufferGeometry().setAttribute(
      "position",
      new T.Float32BufferAttribute(pts, 3),
    ),
    new T.PointsMaterial({
      size: 2,
      color: 0xe2cdff,
      transparent: true,
      sizeAttenuation: false,
    }),
  );
  face.add(dots);
  const meshGeometry = new T.BufferGeometry();
  meshGeometry.setAttribute("position", p);
  const triangles = [];
  for (let row = 12; row < 99; row += 3) {
    for (let col = 27; col < 94; col += 3) {
      const k = row * 121 + col;
      if ((p.getX(k) / 0.515) ** 2 + ((p.getY(k) - 0.13) / 0.715) ** 2 > 1)
        continue;
      triangles.push(k, k + 363, k + 3, k + 3, k + 363, k + 366);
    }
  }
  meshGeometry.setIndex(triangles);
  let grid = new T.Mesh(
    meshGeometry,
    new T.MeshBasicMaterial({
      wireframe: true,
      transparent: true,
      color: 0xb49aff,
      opacity: 0.32,
      depthTest: false,
    }),
  );
  face.add(grid);
  let x = 0,
    y = 0,
    raf,
    time = 0,
    last = 0,
    visible = false,
    w = 0;
  const move = (e) => {
    if (!visible || document.hidden) return;
    let b = el.getBoundingClientRect();
    x = Math.max(-1, Math.min(1, ((e.clientX - b.left) / b.width) * 2 - 1));
    y = e.clientY / innerHeight - 0.5;
  };
  window.addEventListener("pointermove", move);
  let ob = new IntersectionObserver(
    (entries) => (visible = entries[0].isIntersecting),
  );
  ob.observe(el);
  function draw(now) {
    raf = requestAnimationFrame(draw);
    if (document.hidden || !visible || ready < 3 || now - last < 32) return;
    let { mode, turn, paused, wire, split } = config.current;
    let still =
      matchMedia("(prefers-reduced-motion: reduce)").matches ||
      document.body.classList.contains("reduced");
    if (!paused && !still) time += Math.min(0.05, (now - last) / 1000);
    last = now;
    if (w !== el.clientWidth) {
      w = el.clientWidth;
      let size = Math.min(1280, w * devicePixelRatio);
      r.setSize(size, size, false);
    }
    if (!r.domElement.parentNode) el.append(r.domElement);
    uniforms.t.value = time;
    uniforms.s.value = (split * r.domElement.width) / 100;
    uniforms.m.value += (mode - uniforms.m.value) * (still ? 1 : 0.105);
    dots.visible = split < 0 && Math.abs(mode - 1) < 0.5;
    dots.material.opacity = 0.48 + 0.32 * Math.sin(time * 3);
    grid.visible = wire;
    let yaw = turn + (wire ? 0.26 : 0.048) * x + 0.063 * Math.sin(time * 1.25),
      pitch = y * 0.06 + 0.025 * Math.sin(time * 2);
    face.rotation.y += ((still ? 0 : yaw) - face.rotation.y) * 0.085;
    face.rotation.x += ((still ? 0 : pitch) - face.rotation.x) * 0.085;
    face.scale.setScalar(1.003 + Math.abs(face.rotation.y) * 0.06);
    r.render(scene, cam);
  }
  draw(0);
  return () => {
    cancelAnimationFrame(raf);
    ob.disconnect();
    window.removeEventListener("pointermove", move);
    [
      ...images,
      geo,
      mat,
      dots.geometry,
      dots.material,
      grid.material,
      meshGeometry,
      r,
    ].forEach((o) => o.dispose());
    r.forceContextLoss();
    r.domElement.remove();
  };
}
