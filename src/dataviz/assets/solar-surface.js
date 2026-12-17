// A rotating, procedural photosphere, independent of the dated NOAA markers.
// Orthographic sphere, solar north up. The background has no measured features.
function createSolarSurface(canvas) {
  const fallback = { draw() {}, destroy() {} };
  const gl = canvas.getContext("webgl2", { alpha: true, antialias: false });
  if (!gl) return fallback; // The CSS disk and all observations still work.
  const program = gl.createProgram();
  function shader(kind, code) {
    const s = gl.createShader(kind);
    gl.shaderSource(s, code);
    gl.compileShader(s);
    gl.attachShader(program, s);
    gl.deleteShader(s);
  }
  shader(gl.VERTEX_SHADER, `#version 300 es
    out vec2 xy;
    void main() {
      xy = vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.);
      gl_Position = vec4(xy, 0., 1.);
    }`);
  shader(gl.FRAGMENT_SHADER, `#version 300 es
    precision highp float;
    in vec2 xy;
    out vec4 color;
    uniform float days;
    float hash(vec3 p) {
      p = fract(p * vec3(.1031, .1137, .1379));
      p += dot(p, p.yxz + 33.33);
      return fract((p.x + p.y) * p.z);
    }
    float noise(vec3 p) {
      vec3 v = floor(p), f = fract(p);
      f = f * f * (3. - 2. * f);
      vec3 x = vec3(1,0,0), y = x.zxy, z = x.yzx;
      return mix(mix(mix(hash(v),hash(v+x),f.x),
                     mix(hash(v+y),hash(v+x+y),f.x),f.y),
                 mix(mix(hash(v+z),hash(v+x+z),f.x),
                     mix(hash(v+y+z),hash(v+x+y+z),f.x),f.y),f.z);
    }
    void main() {
      float z = sqrt(max(0., 1. - dot(xy, xy)));
      float a = radians(days * (13.39 - 2.7 * xy.y * xy.y));
      vec3 n = vec3(xy.x * cos(a) - z * sin(a), xy.y, xy.x * sin(a) + z * cos(a));
      float patches = noise(n * 6.) + .62 * noise(n * 18.);
      float grain = .48 * noise(n * 42.) + .58 * noise(n * 104.) + noise(n * 216.);
      float light = .54 * z + .16 * patches + .35 * (grain - 1.);
      vec3 plasma = mix(vec3(.93,.23,.035),vec3(1.1,.89,.48),light);
      color = vec4(plasma + vec3(.18,.31,.095)*pow(1.-z, 5.), 1.);
    }`);
  gl.linkProgram(program);
  function destroy() {
    gl.deleteProgram(program);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  }
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    destroy();
    return fallback;
  }
  gl.useProgram(program);
  const time = gl.getUniformLocation(program, "days");
  canvas.width = canvas.height = 768;
  gl.viewport(0, 0, canvas.width, canvas.height);
  let last = -Infinity;
  return {
    draw(days) {
      if (Math.abs(last - days) < .002) return;
      last = days;
      gl.uniform1f(time, days);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    },
    destroy,
  };
}
