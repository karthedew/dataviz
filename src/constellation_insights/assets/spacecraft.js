// Representative mission silhouettes. Model coordinates use +Z for the imaging
// face and X for the solar array drive. The root's transform belongs to the viewer.
function createSpacecraft(sat) {
  const T = THREE;
  const model = new T.Group();
  model.name = sat.name;
  const shape = sat.model || {};
  const twin = shape.wings === 2;
  const boom = shape.deck === "boom";
  const halfTurn = Math.PI,
    quarter = halfTurn / 2;
  const white = 0xf2f4f3,
    silver = 0xb6c6d6,
    graphite = 0x364253;
  const black = 0x101724,
    bronze = 0xd18b31,
    gold = 0xffc053;

  // Collect static parts into three indexed meshes. Even the individual array
  // cells and the feed struts share a draw call with the rest of their finish.
  function finish(name, metalness, roughness) {
    return { name, metalness, roughness, positions: [], normals: [], colors: [], indices: [] };
  }
  const chassis = finish("Structure", 0.24, 0.47);
  const insulation = finish("Thermal blanket", 0.47, 0.38);
  const glass = finish("Photovoltaics and optics", 0.18, 0.24);
  function add(geometry, color, surface = chassis) {
    const first = surface.positions.length / 3;
    const rgb = new T.Color(color);
    const { position, normal } = geometry.attributes;
    for (let i = 0; i < position.count; i++) {
      surface.positions.push(position.getX(i), position.getY(i), position.getZ(i));
      surface.normals.push(normal.getX(i), normal.getY(i), normal.getZ(i));
      surface.colors.push(rgb.r, rgb.g, rgb.b);
    }
    for (const i of geometry.index.array) surface.indices.push(first + i);
  }
  function box(x, y, z, w, h, d, color, surface) {
    add(new T.BoxGeometry(w, h, d).translate(x, y, z), color, surface);
  }
  function barrel(x, y, z, radius, depth, color, surface, rear = radius) {
    const cylinder = new T.CylinderGeometry(radius, rear, depth, 24);
    add(cylinder.rotateX(quarter).translate(x, y, z), color, surface);
  }
  function strut(a, b, radius, color = silver) {
    const from = new T.Vector3(...a),
      to = new T.Vector3(...b);
    const midpoint = from.clone().lerp(to, 0.5);
    const rod = new T.CylinderGeometry(radius, radius, from.distanceTo(to), 6);
    const q = new T.Quaternion().setFromUnitVectors(new T.Vector3(0, 1, 0), to.sub(from).normalize());
    add(rod.applyQuaternion(q).translate(...midpoint.toArray()), color);
  }
  function blanket(x, y, z, w, h, yaw = 0) {
    // Small, repeatable creases give the foil moving highlights during approach.
    const sheet = new T.PlaneGeometry(w, h, 12, 10);
    const p = sheet.attributes.position;
    for (let i = 0; i < p.count; i++) {
      p.setZ(i, 0.035 * Math.sin(i * 1.63) + 0.024 * Math.cos(i * i * 0.735));
    }
    sheet.computeVertexNormals();
    add(sheet.rotateY(yaw).translate(x, y, z), gold, insulation);
  }
  function imager(x, y, z, r) {
    barrel(x, y, z + 0.22, r, 0.48, white, chassis, r * 1.12);
    barrel(x, y, z + 0.46, r * 1.07, 0.09, silver);
    barrel(x, y, z + 0.51, r * 0.89, 0.06, black);
    barrel(x, y, z + 0.55, r * 0.67, 0.035, 0x294765, glass);
    barrel(x, y, z + 0.57, r * 0.51, 0.025, 0x08182d, glass);
    barrel(x - 0.22 * r, y + 0.24 * r, z + 0.59, r * 0.11, 0.015, 0x92dafa, glass);
  }
  function reflector(x, y, z, r) {
    // Offset dish tilted up from the imaging face. All dimensions are local
    // to its rim so the tripod and receiver follow the reflector's angle.
    const tilt = -0.58;
    const transform = new T.Matrix4().makeRotationX(tilt).setPosition(x, y, z);
    const point = (a, b, c) => new T.Vector3(a * r, b * r, c * r).applyMatrix4(transform).toArray();
    const profile = [0, 0.25, 0.5, 0.75, 1].map((t) => new T.Vector2(r * t, r * t * t * 0.28));
    profile.push(new T.Vector2(r, r * 0.21), new T.Vector2(0, -r * 0.12));
    // Wind from the back to the rim and inward so the bowl faces +Z.
    add(new T.LatheGeometry(profile.reverse(), 24).rotateX(quarter).applyMatrix4(transform), white);
    add(
      new T.TorusGeometry(r, r * 0.036, 5, 24).translate(0, 0, r * 0.28).applyMatrix4(transform),
      silver,
    );
    const feed = point(0, 0, 1.02);
    for (let i = 0; i < 3; i++) {
      const a = 0.45 + (2 * i * halfTurn) / 3;
      strut(point(Math.cos(a), Math.sin(a), 0.28), feed, 0.022, graphite);
    }
    add(
      new T.CylinderGeometry(0.13 * r, 0.17 * r, 0.3 * r, 10)
        .rotateX(quarter)
        .translate(0, 0, r)
        .applyMatrix4(transform),
      bronze,
      insulation,
    );
  }

  const w = shape.width ?? 2.2;
  const h = shape.height ?? 2.12;
  const d = shape.depth ?? 1.86;
  const face = d / 2;
  function wing(sign, panels) {
    const span = twin ? 1.24 : 1.19;
    const height = shape.panel_height ?? (twin ? 1.53 : 1.85);
    const start = w / 2 + 0.79;
    const tilt = sign * (boom ? 0.23 : -0.26);
    const cellColors = [0x174887, 0x2259a5, 0x1c4c96, 0x183c76, 0x315a9c];
    strut([(sign * w) / 2, 0, 0], [sign * start, 0, 0], 0.085, graphite);
    for (const side of [-1, 1]) {
      strut(
        [sign * (start - 0.57), 0, 0],
        [sign * start, side * height * 0.36 * Math.cos(tilt), side * height * 0.36 * Math.sin(tilt)],
        0.037,
        gold,
      );
    }
    for (let i = 0; i < panels; i++) {
      const x = sign * (start + span * (i + 0.5));
      const panel = (shape, color, surface) => {
        add(shape.rotateX(tilt).translate(x, 0, 0), color, surface);
      };
      panel(new T.BoxGeometry(span - 0.04, height, 0.086), silver);
      panel(new T.BoxGeometry(span - 0.11, height - 0.07, 0.095), 0x537fc2, glass);
      const cw = (span - 0.13) / 4,
        ch = (height - 0.11) / 6;
      for (let col = 0; col < 4; col++) {
        for (let row = 0; row < 6; row++) {
          const cell = new T.PlaneGeometry(cw - 0.024, ch - 0.022);
          cell.translate((col - 1.5) * cw, (row - 2.5) * ch, 0.051);
          panel(cell, cellColors[(row + col * 3 + i) % cellColors.length], glass);
        }
      }
      if (i) {
        for (const side of [-1, 1]) {
          panel(
            new T.BoxGeometry(0.14, 0.19, 0.13).translate((-sign * span) / 2, side * height * 0.32, 0),
            bronze,
          );
        }
      }
    }
    return start + span * panels;
  }
  const tip = wing(1, shape.panels ?? 4);
  if (twin) wing(-1, shape.panels ?? 4);

  // Instrument deck, blankets, corner longerons, radiators and rear adapter.
  box(0, 0, 0, w, h, d, shape.dark_body ? graphite : bronze);
  blanket(0, 0, face + 0.06, w - 0.1, h - 0.12);
  blanket(0, 0, -face - 0.06, w - 0.1, h - 0.12, halfTurn);
  for (const side of [-1, 1]) {
    const x = (side * w) / 2;
    blanket(x + side * 0.06, 0, 0, d - 0.09, h - 0.16, side * quarter);
    box(0, (side * h) / 2, 0, w + 0.11, 0.12, d + 0.11, silver);
    box(x, 0, face, 0.09, h, 0.13, white);
    box(x, 0, -face, 0.09, h, 0.13, silver);
    box(x + side * 0.12, -0.04 * h, -0.4, 0.095, 0.65 * h, 0.77, white);
    for (let i = -3; i <= 3; i++) {
      box(x + side * 0.17, i * h * 0.077 - 0.04 * h, -0.4, 0.018, 0.034, 0.66, graphite);
    }
  }
  barrel(0, 0, -face - 0.17, 0.74, 0.12, graphite);
  barrel(0, 0, -face - 0.26, 0.61, 0.11, silver);
  barrel(0, 0, -face - 0.33, 0.49, 0.06, black);
  box(0, 0, face + 0.12, w + 0.15, 0.085, 0.09, silver);
  box(0.59 * (w / 2), 0.6, face + 0.23, 0.49, 0.54, 0.29, white);
  for (let i = -1; i <= 1; i++)
    box(0.59 * (w / 2), 0.6 + i * 0.11, face + 0.38, 0.39, 0.052, 0.03, graphite);
  box(0.57 * (w / 2), -0.62, face + 0.16, 0.66, 0.48, 0.21, graphite);
  for (let i = -1; i <= 1; i++)
    barrel(0.57 * (w / 2) + i * 0.19, -0.62, face + 0.31, 0.077, 0.1, silver);
  strut([0.44, h / 2, -0.25], [0.58, h / 2 + 0.69, -0.32], 0.027);
  box(0.58, h / 2 + 0.69, -0.32, 0.14, 0.16, 0.14, white);

  if (boom) {
    // Sunward wing with an instrument platform at the tip,
    // antenna deck on the opposite side and an extended sensor boom.
    imager(-0.37, 0.34, face + 0.12, 0.55);
    imager(-0.17, -0.59, face + 0.12, 0.26);
    box(-1.78, 0.41, 0.12, 1.39, 0.14, 1.32, white);
    strut([-1.12, -0.56, 0.24], [-2.42, 0.41, 0.24], 0.045);
    reflector(-2.08, 0.56, 0.52, 0.72);
    reflector(-1.69, 0.54, -0.47, 0.44);
    const end = [-4.03, -1.9, -0.33];
    strut([-1.05, -0.4, -0.33], end, 0.055, gold);
    box(...end, 0.25, 0.22, 0.22, white);
    box(-3.3, -1.53, -0.33, 0.2, 0.19, 0.2, graphite);
    box(tip + 0.15, 0, 0, 0.45, 0.84, 0.52, gold, insulation);
    imager(tip + 0.16, 0.08, 0.25, 0.21);
  } else if (shape.deck === "radar") {
    box(-0.55, -0.13, face + 0.27, 1.38, 1.7, 0.28, white);
    for (let i = 0; i < 8; i++) box(-0.55, -0.79 + i * 0.19, face + 0.43, 1.21, 0.105, 0.06, silver);
    barrel(0.64, 0.4, face + 0.36, 0.45, 0.65, gold, insulation);
    reflector(0.64, 0.52, face + 0.69, 0.83);
  } else {
    const radius = shape.primary_radius ?? 0.42;
    imager(-0.32, 0.31, face + 0.12, radius);
    imager(-0.39, -0.64, face + 0.11, shape.secondary_radius ?? 0.27);
    box(-0.42, h / 2 + 0.15, 0, 0.82, 0.27, 0.79, white);
    reflector(-0.42, h / 2 + 0.31, 0.09, shape.dish_radius ?? 0.52);
    if (shape.side_sensor) {
      box(-w / 2 - 0.31, 0.19, 0.33, 0.56, h * 0.63, 1.1, white);
      barrel(-w / 2 - 0.31, 0.39, 0.96, 0.245, 0.19, graphite);
      barrel(-w / 2 - 0.31, 0.39, 1.08, 0.185, 0.08, 0x31506c, glass);
    }
  }

  const bounds = new T.Box3();
  for (const batch of [chassis, insulation, glass]) {
    const geometry = new T.BufferGeometry();
    geometry.setAttribute("position", new T.Float32BufferAttribute(batch.positions, 3));
    geometry.setAttribute("normal", new T.Float32BufferAttribute(batch.normals, 3));
    geometry.setAttribute("color", new T.Float32BufferAttribute(batch.colors, 3));
    geometry.setIndex(batch.indices);
    geometry.computeBoundingBox();
    bounds.union(geometry.boundingBox);
    const material = new T.MeshStandardMaterial({
      vertexColors: true,
      metalness: batch.metalness,
      roughness: batch.roughness,
    });
    const mesh = new T.Mesh(geometry, material);
    mesh.name = batch.name;
    model.add(mesh);
  }
  const center = bounds.getCenter(new T.Vector3());
  const extent = bounds.getSize(new T.Vector3());
  const scale = 1 / Math.max(extent.x, extent.y, extent.z);
  for (const { geometry } of model.children) {
    geometry.translate(-center.x, -center.y, -center.z).scale(scale, scale, scale);
  }
  return model;
}
