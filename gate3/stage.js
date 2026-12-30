"use strict";
// Six copies of one computer as six sheets of glass, drawn with plain WebGL.
// The panes follow elements on the page, so they scroll and line up with the text around them.

const stage = (() => {
  const canvas = document.getElementById("stage");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const quiet = {ready: false, scene() {}, hour() {}, lanes() {}, fix() {}, open() {}, focus() {}, turn() { return 0; }, peek() {}, loupe() {}, photo() { return false; }};
  let gl;
  try { gl = canvas.getContext("webgl2", {antialias: false, depth: false, alpha: false, powerPreference: "high-performance"}); } catch { /* The page works without it. */ }
  if (!gl) { canvas.hidden = true; return quiet; }

  /* Skies: top, middle, bottom, light position and light colour */
  const rgb = hex => [1, 3, 5].map(at => parseInt(hex.slice(at, at + 2), 16) / 255);
  const skies = [
    ["#BFD9E6", "#F3E3B5", "#FFF1CF", .18, .30, "#FFFBE8"], ["#9CCBE8", "#D6E9EC", "#FFF0C4", .30, .55, "#FFFDF0"],
    ["#6DB6EA", "#A9D6EF", "#E6F0E4", .45, .78, "#FFFFFF"], ["#58A6E6", "#9CCBEA", "#F0E7CB", .60, .80, "#FFFFFF"],
    ["#7FB1D6", "#F2C98A", "#FFB65C", .76, .52, "#FFF3C9"], ["#F0633A", "#FF8A3D", "#FFC25E", .86, .20, "#FFE9A8"],
    ["#150809", "#2B0D0D", "#6B1B0F", .74, -.10, "#A83A1A"]
  ].map(row => [...rgb(row[0]), ...rgb(row[1]), ...rgb(row[2]), row[3], row[4], ...rgb(row[5])]);

  const common = `#version 300 es
  precision highp float;
  float hash(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y); }`;

  const programs = {
    sky: make(`#version 300 es
      in vec2 at; out vec2 uv; void main(){ uv=at*.5+.5; gl_Position=vec4(at,0.,1.); }`, common + `
      in vec2 uv; out vec4 color; uniform float sky[14]; uniform float ratio,time,ink; uniform sampler2D words; uniform vec4 place;
      float wave(vec2 p){ return sin(p.x*1.7+time*.05)*sin(p.y*2.3-time*.07+p.x)*.5+.5; }
      void main(){
        vec3 a=vec3(sky[0],sky[1],sky[2]),b=vec3(sky[3],sky[4],sky[5]),c=vec3(sky[6],sky[7],sky[8]),l=vec3(sky[11],sky[12],sky[13]);
        float y=uv.y+(wave(uv*vec2(1.5,2.))-.5)*.16;
        vec3 s=mix(c,b,smoothstep(0.,.52,y)); s=mix(s,a,smoothstep(.42,1.05,y));
        vec2 d=(uv-vec2(sky[9],sky[10]))*vec2(ratio,1.); float r=length(d);
        s=mix(s,l,.62*exp(-r*r*7.)); s+=l*.10*exp(-r*1.7);
        vec2 w=(uv-place.xy)/place.zw;
        if(ink>0.&&w.x>0.&&w.y>0.&&w.x<1.&&w.y<1.){ float t=texture(words,vec2(w.x,1.-w.y)).a; s=mix(s,vec3(.086,.035,.02),t*ink); }
        s+=(hash(gl_FragCoord.xy+fract(time))-.5)/90.;
        color=vec4(s,1.); }`),
    glass: make(common + `
      in vec3 spot; in vec2 uv; in vec2 heart; in vec3 normal; in vec2 kind;
      uniform mat4 view,model; uniform float burst; uniform vec2 hit; uniform vec2 size;
      centroid out vec2 tex; out vec3 face; out float edge; out vec3 seen; flat out float piece;
      vec3 spin(vec3 v,vec3 k,float a){ return v*cos(a)+cross(k,v)*sin(a)+k*dot(k,v)*(1.-cos(a)); }
      void main(){
        vec2 off=heart-hit; float far=length(off); float pull=burst*exp(-far*1.5);
        vec2 way=off/max(far,.02); float r=kind.y;
        vec3 k=normalize(vec3(way.y+r-.5,-way.x,.4*r)); float turn=pull*(r-.5)*2.6;
        vec3 local=spot-vec3(heart,0.);
        vec3 p=spin(local*(1.-.10*min(burst,1.)*exp(-far*.6)),k,turn)+vec3(heart,0.);
        p+=vec3(way*pull*(.12+.34*r),pull*(r*1.15-.12));
        tex=uv; face=mat3(model)*spin(normal,k,turn); edge=kind.x; piece=r;
        vec4 w=model*vec4(p*vec3(size,1.),1.); seen=w.xyz; gl_Position=view*w; }`, common + `
      centroid in vec2 tex; in vec3 face; in float edge; in vec3 seen; flat in float piece; out vec4 color;
      uniform sampler2D behind,screen; uniform vec2 pixels; uniform vec3 eye,light,high; uniform float fade,burst,lit,plain,show; uniform vec2 size;
      void main(){
        if(edge>1.5&&edge<2.5&&burst<.004) discard;
        vec2 at=gl_FragCoord.xy/pixels; vec3 n=normalize(face), v=normalize(eye-seen); if(dot(n,v)<0.) n=-n;
        vec2 rim=min(tex,1.-tex)*size; float e=min(rim.x,rim.y);
        vec2 lean=vec2(rim.x<rim.y?sign(tex.x-.5):0.,rim.x<rim.y?0.:sign(tex.y-.5))*smoothstep(.07,0.,e);
        vec2 bend=lean*.034+n.xy*vec2(.012,.03)+(piece-.5)*.03*min(burst*3.,1.); bend*=1.-.75*plain;
        vec3 c; c.r=texture(behind,at-bend*.90).r; c.g=texture(behind,at-bend).g; c.b=texture(behind,at-bend*1.12).b;
        float shine=pow(1.-max(dot(n,v),0.),3.);
        c=mix(c,high,clamp(.07+shine*.5,0.,.6)*(1.-.6*plain));
        float sheen=tex.x*.8+tex.y*.45+eye.x*.35; float room=1.-.6*dot(c,vec3(.3333)); c+=light*room*(.10*smoothstep(.12,0.,abs(sheen-.62))+.05*smoothstep(.05,0.,abs(sheen-.82)));
        c+=light*room*(.7*smoothstep(.012,0.,e)+.14*smoothstep(.07,.0,e));
        if(edge<1.5){ if(plain<.5){ vec4 s=texture(screen,vec2(tex.x,1.-tex.y),-.7); s*=show; c=c*(1.-s.a)+s.rgb*(edge<.5?1.:.6); } }
        else c=mix(c,mix(high,vec3(1.),.6),edge>2.5?.5:.30);
        c+=light*lit*(.10*(1.-plain)+.03+.7*smoothstep(.02,0.,e));
        color=vec4(mix(texture(behind,at).rgb,c,fade),1.); }`),
    lens: make(`#version 300 es
      in vec2 at; uniform vec4 box; uniform vec2 pixels; out vec2 spot;
      void main(){ spot=at*(box.zw+2.); vec2 p=box.xy+spot; gl_Position=vec4(p/pixels*2.-1.,0.,1.); }`, common + `
      in vec2 spot; out vec4 color; uniform sampler2D behind; uniform vec4 box; uniform vec2 pixels,point,press; uniform vec3 tone,light;
      uniform float corner,solid,hover,age,unit,zoom;
      void main(){
        vec2 q=abs(spot)-box.zw+corner; float sd=length(max(q,0.))+min(max(q.x,q.y),0.)-corner;
        float a=smoothstep(.7,-.7,sd); if(a<=0.) discard;
        vec2 n=q.x>0.&&q.y>0.?normalize(q):(q.x>q.y?vec2(1.,0.):vec2(0.,1.)); n*=sign(spot);
        float wide=min(15.*unit,min(box.z,box.w)*.8), t=clamp(1.+sd/wide,0.,1.);
        vec2 frag=box.xy+spot, bend=n*t*t*(26.+hover*12.)*unit;
        vec2 away=frag-press; float far=length(away), ring=far-age*620.*unit;
        bend+=away/max(far,1.)*sin(ring/(9.*unit))*exp(-abs(ring)/(34.*unit))*exp(-age*3.2)*12.*unit;
        vec2 base=frag-spot*zoom;
        vec3 c=vec3(texture(behind,(base-bend*.86)/pixels).r,texture(behind,(base-bend)/pixels).g,texture(behind,(base-bend*1.16)/pixels).b);
        c*=1.-.13*t*t*(1.-solid); c=mix(c,light,.05+.07*hover); c=mix(c,tone,solid*(1.-.30*t*t));
        float near=exp(-dot(frag-point,frag-point)/(15000.*unit*unit));
        float key=pow(max(dot(n,normalize(vec2(-.5,.86))),0.),2.)+.55*pow(max(dot(n,normalize(vec2(.6,-.8))),0.),3.);
        float rim=smoothstep(2.6*unit,0.,-sd);
        c+=light*(rim*(.22+.55*key+1.3*near)+t*t*.13*key+near*.07*(1.-solid)+exp(-abs(ring)/(22.*unit))*exp(-age*4.)*.35);
        color=vec4(c*a,a); }`),
    beam: make(`#version 300 es
      in vec4 spot; out vec2 uv; void main(){ uv=spot.zw; gl_Position=vec4(spot.xy,0.,1.); }`, common + `
      in vec2 uv; out vec4 color; uniform vec3 tint; uniform float time,power,round,dash;
      void main(){ float d=round>.5?length(uv):abs(uv.y);
        float core=exp(-d*d*(round>.5?26.:90.)), halo=exp(-d*d*7.)*(1.-smoothstep(.8,1.,d));
        float run=.86+.14*sin(uv.x*9.-time*9.); if(dash>.5) run*=step(.5,fract(uv.x*2.5-time*.6));
        vec3 c=(tint*halo*.75+vec3(1.)*core)*run*power; color=vec4(c,(core+halo*.35)*power*run); }`)
  };

  function make(vertex, fragment) {
    const program = gl.createProgram();
    for (const [type, text] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, text.trim());
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    ["at", "spot", "uv", "heart", "normal", "kind"].forEach((name, index) => gl.bindAttribLocation(program, Math.max(0, index - 1), name));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program) || "Shader");
    const at = {};
    for (let i = 0; i < gl.getProgramParameter(program, gl.ACTIVE_UNIFORMS); i++) {
      const name = gl.getActiveUniform(program, i).name.replace("[0]", "");
      at[name] = gl.getUniformLocation(program, name);
    }
    return {program, at};
  }

  /* One sheet, already cut into the pieces it will break into. */
  let seed = 7;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const hit = [.04, -.135], thick = .012;
  function sheet() {
    const corners = [[1, 1], [-1, 1], [-1, -1], [1, -1]].map(([x, y]) => Math.atan2(y * .5 - hit[1], x * .5 - hit[0]));
    const angles = [...corners];
    for (let i = 0; i < 15; i++) angles.push(-Math.PI + (i + random() * .7) / 15 * Math.PI * 2);
    angles.sort((a, b) => a - b);
    const rings = [0, .10, .24, .44, .70, 1];
    const grid = rings.map((ring, r) => angles.map(angle => {
      const swing = r && r < 5 ? angle + (random() - .5) * .16 : angle;
      const [x, y] = [Math.cos(swing), Math.sin(swing)];
      const reach = Math.min(x > 0 ? (.5 - hit[0]) / x : x < 0 ? (-.5 - hit[0]) / x : 9, y > 0 ? (.5 - hit[1]) / y : y < 0 ? (-.5 - hit[1]) / y : 9);
      const amount = r && r < 5 ? ring * (.82 + random() * .36) : ring;
      return [hit[0] + x * reach * Math.min(amount, 1), hit[1] + y * reach * Math.min(amount, 1)];
    }));
    const data = [];
    const point = (p, z, heart, normal, kind, piece) => data.push(p[0], p[1], z, p[0] + .5, p[1] + .5, ...heart, ...normal, kind, piece);
    for (let r = 0; r < 5; r++) for (let a = 0; a < angles.length; a++) {
      const next = (a + 1) % angles.length;
      const cell = [grid[r][a], grid[r + 1][a], grid[r + 1][next], grid[r][next]];
      const heart = [0, 1].map(axis => cell.reduce((sum, p) => sum + p[axis], 0) / 4), piece = random();
      for (const [z, n, kind] of [[-thick, -1, 1], [thick, 1, 0]])
        for (const i of [0, 1, 2, 0, 2, 3]) point(cell[i], z, heart, [0, 0, n], kind, piece);
      for (let i = 0; i < 4; i++) {
        const p = cell[i], q = cell[(i + 1) % 4], dx = q[0] - p[0], dy = q[1] - p[1], long = Math.hypot(dx, dy) || 1;
        const normal = [dy / long, -dx / long, 0], kind = r === 4 && i === 1 ? 3 : 2;
        for (const [s, z] of [[p, -thick], [q, -thick], [q, thick], [p, -thick], [q, thick], [p, thick]]) point(s, z, heart, normal, kind, piece);
      }
    }
    return new Float32Array(data);
  }

  function array(data, parts, usage = gl.STATIC_DRAW) {
    const vao = gl.createVertexArray(), buffer = gl.createBuffer();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, usage);
    const stride = parts.reduce((a, b) => a + b) * 4;
    let offset = 0;
    parts.forEach((count, index) => {
      gl.enableVertexAttribArray(index);
      gl.vertexAttribPointer(index, count, gl.FLOAT, false, stride, offset);
      offset += count * 4;
    });
    return {vao, buffer, count: data.length * 4 / stride};
  }
  const screenQuad = array(new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), [2]);
  const glass = array(sheet(), [3, 2, 2, 3, 2]);
  const ribbon = array(new Float32Array(16), [4], gl.DYNAMIC_DRAW);

  function texture(mips) {
    const item = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, item);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mips ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
    return item;
  }
  const sharp = gl.getExtension("EXT_texture_filter_anisotropic");
  function paint(target, image) {
    gl.bindTexture(gl.TEXTURE_2D, target);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
    gl.generateMipmap(gl.TEXTURE_2D);
    if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8);
  }
  const behind = texture(false), words = texture(false);
  // The scene is drawn smooth-edged off screen. Only the part a sheet covers is copied for it to bend.
  const scene = gl.createFramebuffer(), flat = gl.createFramebuffer(), paintBuffer = gl.createRenderbuffer(), depthBuffer = gl.createRenderbuffer();
  function capture(x0, y0, x1, y1) {
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, scene);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, flat);
    gl.blitFramebuffer(x0, y0, x1, y1, x0, y0, x1, y1, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, scene);
  }

  /* What is on each screen */
  const hours = ["09:10", "10:00", "11:30", "13:15", "15:40", "Now"];
  function screenFor(position, day, result) {
    const c = document.createElement("canvas"), g = c.getContext("2d");
    c.width = 1152; c.height = 720;
    const ink = "#160905", paper = "rgba(255,255,255,.93)";
    const font = (size, weight = 600, wide = "") => { g.font = `${weight} ${wide} ${size}px Archivo, sans-serif`; };
    const text = (value, x, y, color = ink, align = "left") => { g.fillStyle = color; g.textAlign = align; g.fillText(value, x, y); };
    const box = (x, y, w, h, color = paper) => { g.fillStyle = color; g.beginPath(); g.roundRect(x, y, w, h, 10); g.fill(); };
    font(168, 800, "extra-condensed");
    text(hours[position - 1], 50, 178, "rgba(255,255,255,.96)");
    const broken = result === "F", unsure = result === "?", closed = result === "-";
    box(50, 226, 620, 444);
    font(34, 700);
    text("Trip Kitty", 84, 282);
    g.fillStyle = "rgba(22,9,5,.14)"; g.fillRect(84, 306, 552, 3);
    if (broken) {
      font(92, 800, "extra-condensed"); text("Settle-up crashed", 84, 412, "#C22A0E");
      font(29, 500); text(day === "tuesday" ? "The currency in the reply was rejected." : "The reply was not what the app expected.", 84, 466);
      for (const [w, y] of [[520, 512], [430, 548], [480, 584]]) { g.fillStyle = "rgba(194,42,14,.24)"; g.fillRect(84, y, w, 14); }
    } else if (closed) {
      for (const [w, y] of [[552, 372], [420, 432], [496, 492], [300, 552]]) { g.fillStyle = "rgba(22,9,5,.13)"; g.fillRect(84, y, w, 26); }
    } else if (unsure) {
      font(92, 800, "extra-condensed"); text("No reply saved", 84, 412);
      font(29, 500); text("There is nothing to replay here.", 84, 466);
    } else {
      font(84, 800, "extra-condensed");
      text("Asha gets", 84, 408); text("41.60", 636, 408, ink, "right");
      g.fillStyle = "rgba(22,9,5,.14)"; g.fillRect(84, 440, 552, 3);
      text("Dev owes", 84, 536); text("41.60", 636, 536, ink, "right");
      font(29, 500); text("Everyone is settled in INR.", 84, 612);
    }
    const things = [["Trip notes", 2], [day === "tuesday" ? "Setting edited" : "Library upgraded", 3], ["Packing note", 4], ["Meetup note", 5]];
    let y = 226;
    for (const [name, from] of things) {
      if (position >= from) { box(700, y, 402, 62); font(31, 650); text(name, 726, y + 42); }
      y += 76;
    }
    if (position === 6) {
      box(700, 530, 190, 140, "#0E5C50"); g.fillStyle = "#FFC25E"; g.beginPath(); g.arc(840, 580, 26, 0, 7); g.fill();
      font(40, 800, "extra-condensed"); text("Poster", 718, 652, "#fff");
      box(912, 530, 190, 140); font(27, 600); text("Expense", 934, 576); font(52, 800, "extra-condensed"); text("27.13", 934, 642);
    }
    return c;
  }

  /* State */
  const panes = Array.from({length: 7}, (_, index) => ({index, position: index + 1, x: 0, y: 0, z: 0, ry: 0, s: 1, fade: 0, burst: 0, lit: 0, show: 1,
    screen: texture(true), key: ""}));
  const beams = Array.from({length: 6}, () => [{result: null, at: 0, wait: 0}, {result: null, at: 0, wait: 0}]);
  const pointer = {x: 0, y: 0, sx: 0, sy: 0};
  let scenes = [], hour = 6, shownHour = 6, mended = false, opened = 0, focused = 0, spin = -.78, peeked = null, clear = 1, lensTime = 0, lenses = [];
  let sky = [...skies[5]], ratio = 1, width = 0, height = 0, density = 1, level = 0, slow = 0, quick = 0, climbs = 0, last = 0, drawn = 0, started = 0, stirred = 0, resting = false, skipped = false, clock = 0, asleep = true, heading, headingKey = "", wordsSize = [1, 1];
  let fontsReady = false, current = null;

  const lerp = (a, b, t) => a + (b - a) * t;
  function multiply(a, b) {
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) out[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k];
    return out;
  }
  const lens = 27 * Math.PI / 180, distance = 6;
  const tall = 2 * distance * Math.tan(lens / 2);

  function camera() {
    const eye = [pointer.sx * .34, pointer.sy * .2, distance];
    const f = 1 / Math.tan(lens / 2), near = .4, far = 40;
    const project = new Float32Array([f / ratio, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0]);
    const long = Math.hypot(...eye), z = eye.map(n => n / long);
    const xl = Math.hypot(z[2], z[0]), x = [z[2] / xl, 0, -z[0] / xl];
    const y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
    const look = new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, 0, 0, -long, 1]);
    return {eye, view: multiply(project, look)};
  }

  /* A page element becomes a place in the scene. */
  function placeOf(element) {
    const box = element.getBoundingClientRect(), scale = tall / height;
    return {x: (box.left + box.width / 2 - width / 2) * scale, y: (height / 2 - box.top - box.height / 2) * scale, w: box.width * scale, h: box.height * scale, box};
  }

  function pickScene() {
    let best = null, nearest = 1;
    for (const item of scenes) {
      const box = item.element.getBoundingClientRect();
      if (!box.width || box.bottom < 0 || box.top > height) continue;
      const away = Math.abs(box.top + box.height / 2 - height / 2) / height;
      if (away < nearest) { nearest = away; best = item; }
    }
    return best;
  }

  const smooth = (a, b, t) => { const x = Math.min(1, Math.max(0, (t - a) / (b - a))); return x * x * (3 - 2 * x); };
  const blank = () => panes.map(() => ({x: 0, y: 0, z: -3, ry: 0, s: 1, fade: 0, burst: 0, lit: 0, show: 1}));

  // The day seen from its newest copy, with the older ones behind it.
  function dayLayout(at, item, time) {
    const goal = blank(), s = Math.min(at.w / 1.72, at.h / 1.3);
    for (let i = 0; i < 6; i++) {
      const back = time - (i + 1), g = goal[i];
      if (back >= -.001) Object.assign(g, {x: at.x - .03 * s + back * .27 * s, y: at.y - .13 * s + back * .235 * s, z: -back * .85, ry: -.34, fade: Math.min(1, 1.25 - back * .13)});
      else Object.assign(g, {x: at.x + back * 1.5 * s, y: at.y + back * .25 * s, z: -back * 1.5, ry: -.34 + back * .5, fade: Math.max(0, 1 + back * 1.35)});
      g.s = s;
      g.show = Math.min(1, Math.max(.16, 1.1 - back * .8));
      g.burst = item.result(i + 1) === "F" && !(mended && i === 5) && Math.abs(back) < .5 ? .26 : 0;
    }
    if (mended) Object.assign(goal[6], {x: at.x - .26 * s, y: at.y - .23 * s, z: .24, ry: -.34, s: s * .62, fade: 1, lit: .8});
    return goal;
  }

  // All six copies side by side, in line with the columns below them.
  function rowLayout(at) {
    const goal = blank(), step = at.w / 6, s = Math.min(step * (width < 700 ? 1.62 : 1.22), at.h * .84);
    for (let i = 0; i < 6; i++) {
      const up = opened === i + 1 || focused === i + 1, x = at.x + (i - 2.5) * step;
      Object.assign(goal[i], {x, y: at.y + (up ? s * .07 : 0), ry: (up ? .42 : .9) - Math.atan2(x, distance), s: s * (up ? 1.08 : 1), z: up ? .25 : 0, fade: 1, lit: opened === i + 1 ? .8 : 0});
      goal[i].burst = beams[i].some(beam => beam.result === "F" && beam.at > .5) ? .2 : 0;
    }
    if (mended) Object.assign(goal[6], {x: at.x + 2.5 * step - step * .47, y: at.y - .1 * s, z: .02, ry: .5, s: s * .52, fade: 1, lit: 1});
    return goal;
  }

  // The closed stack at the end of the page. It can be turned by hand.
  function stackLayout(at) {
    const goal = blank(), s = Math.min(at.w / 1.5, at.h / 1.05), angle = spin + Math.sin(clock * .35) * (still.matches ? 0 : .22);
    for (let i = 0; i < 6; i++) {
      const off = (i - 2.5) * .26 * s;
      Object.assign(goal[i], {x: at.x + Math.sin(angle) * off, y: at.y + (2.5 - i) * .012 * s, z: Math.cos(angle) * off, ry: angle, s, fade: 1, show: i === 5 ? 1 : .12});
    }
    return goal;
  }

  function targets(item) {
    if (!item) return blank();
    if (peeked !== null) return stackLayout(ratio > 1 ? {x: tall * ratio * .22, y: tall * .1, w: tall * ratio * .42, h: tall * .56} : {x: 0, y: -tall * .2, w: tall * ratio * .72, h: tall * .22});
    const at = placeOf(item.element);
    if (item.layout === "day") return dayLayout(at, item, shownHour);
    if (item.layout === "stack") return stackLayout(at);
    if (item.layout === "row") return rowLayout(at);
    // The flight follows the scroll position: back through the day, then round to the side.
    const {hour: time, turn} = item.flight(), from = dayLayout(at, item, time), unit = tall / height;
    if (!turn) return from;
    const to = rowLayout({x: 0, y: .04 * tall, w: width * unit * .93, h: .42 * tall});
    return from.map((goal, index) => {
      const t = smooth(0, 1, Math.min(1, Math.max(0, turn * 1.5 - (5 - index) * .1))), out = {};
      for (const key in goal) out[key] = lerp(goal[key], to[index][key], t);
      out.z += Math.sin(t * Math.PI) * -.5;
      return out;
    });
  }

  /* Four levels of effort: smooth edges go first, then size. The title stays sharp at every level. */
  const levels = [[4, 1], [2, 1], [0, 1], [0, .8]];
  let device = null, samples = -1;
  if (window.ResizeObserver) try {
    new ResizeObserver(([entry]) => { const size = entry.devicePixelContentBoxSize?.[0]; device = size && [size.inlineSize, size.blockSize]; }).observe(canvas, {box: "device-pixel-content-box"});
  } catch { /* Older browsers round instead. */ }
  function resize() {
    // The canvas stops at the scrollbar, so its own size counts, not the window's.
    const wide = canvas.clientWidth, high = canvas.clientHeight, ask = devicePixelRatio || 1, [edges, size] = levels[level];
    const scale = Math.min(1, 2 / ask) * size, full = device && Math.abs(device[0] - wide * ask) < 2 ? device : [Math.round(wide * ask), Math.round(high * ask)];
    const across = Math.max(1, Math.round(full[0] * scale)), down = Math.max(1, Math.round(full[1] * scale));
    if (wide === width && high === height && across === canvas.width && down === canvas.height && edges === samples) return;
    width = wide; height = high; ratio = width / height; density = across / width; samples = edges;
    canvas.width = across; canvas.height = down;
    document.documentElement.classList.toggle("soft", size < 1);
    gl.bindTexture(gl.TEXTURE_2D, behind);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, across, down, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.bindFramebuffer(gl.FRAMEBUFFER, flat);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, behind, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, scene);
    const most = Math.min(edges, gl.getParameter(gl.MAX_SAMPLES));
    for (const [buffer, format, place] of [[paintBuffer, gl.RGBA8, gl.COLOR_ATTACHMENT0], [depthBuffer, gl.DEPTH_COMPONENT16, gl.DEPTH_ATTACHMENT]]) {
      gl.bindRenderbuffer(gl.RENDERBUFFER, buffer);
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, most, format, across, down);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, buffer);
    }
    headingKey = "";
  }

  function drawHeading() {
    if (!heading || !fontsReady || levels[level][1] < 1) return 0;
    const box = heading.getBoundingClientRect();
    if (box.bottom < 0 || box.top > height || !box.width) return 0;
    const style = getComputedStyle(heading), size = parseFloat(style.fontSize), pad = size * .2;
    const left = Math.round((box.left - pad) * density), top = Math.round((box.top - pad) * density);
    const key = [box.width, box.height, box.left, size, density].join();
    if (key !== headingKey) {
      headingKey = key;
      const c = document.createElement("canvas"), g = c.getContext("2d"), scale = Math.min(density, 4096 / (box.width + pad * 2));
      c.width = Math.ceil((box.width + pad * 2) * scale); c.height = Math.ceil((box.height + pad * 2) * scale);
      wordsSize = [c.width / scale * density, c.height / scale * density];
      g.scale(scale, scale);
      g.font = `${style.fontWeight} ${style.fontStretch === "62.5%" ? "extra-condensed" : ""} ${size}px Archivo, sans-serif`;
      g.letterSpacing = style.letterSpacing === "normal" ? "0px" : style.letterSpacing;
      const lines = heading.querySelectorAll("span");
      for (const line of lines) {
        const spot = line.getBoundingClientRect(), m = g.measureText("x");
        g.fillText(line.textContent, spot.left - left / density, spot.top - box.top + pad + (spot.height - m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2 + m.fontBoundingBoxAscent);
      }
      paint(words, c);
    }
    // Whole device pixels keep the letters sharp.
    const w = wordsSize[0] / canvas.width, h = wordsSize[1] / canvas.height;
    gl.uniform4f(programs.sky.at.place, left / canvas.width, 1 - top / canvas.height - h, w, h);
    return 1;
  }

  function ribbonBetween(view, a, b, wide) {
    const put = p => { const v = [0, 1, 3].map(r => view[r] * p[0] + view[4 + r] * p[1] + view[8 + r] * p[2] + view[12 + r]); return [v[0] / v[2], v[1] / v[2]]; };
    const p = put(a), q = put(b), dx = (q[0] - p[0]) * ratio, dy = q[1] - p[1], long = Math.hypot(dx, dy) || 1;
    const ox = -dy / long * wide / ratio, oy = dx / long * wide, run = long * 4;
    gl.bindVertexArray(ribbon.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, ribbon.buffer);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, new Float32Array([p[0] - ox, p[1] - oy, 0, -1, q[0] - ox, q[1] - oy, run, -1, p[0] + ox, p[1] + oy, 0, 1, q[0] + ox, q[1] + oy, run, 1]));
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  function flare(view, a, wide) {
    const v = [0, 1, 3].map(r => view[r] * a[0] + view[4 + r] * a[1] + view[8 + r] * a[2] + view[12 + r]);
    const x = v[0] / v[2], y = v[1] / v[2], w = wide / ratio;
    gl.bindVertexArray(ribbon.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, ribbon.buffer);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, new Float32Array([x - w, y - wide, -1, -1, x + w, y - wide, 1, -1, x - w, y + wide, -1, 1, x + w, y + wide, 1, 1]));
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  const tints = [[.55, .82, 1], [1, .62, .26]];
  function drawBeam(view, index, half, step, power) {
    const pane = panes[index], use = programs.beam;
    gl.useProgram(use.program);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.uniform1f(use.at.time, clock);
    for (let lane = 0; lane < 2; lane++) {
      const beam = beams[index][lane];
      if (!beam.result || !beam.at) continue;
      const y = pane.y + (lane ? -.17 : .17) * pane.s * .62, z = pane.z;
      const from = index ? pane.x - step / 2 : pane.x - step / 2 - 6 * (1 - Math.max(0, .3 - beam.at)), to = index === 5 ? pane.x + 7 : pane.x + step / 2;
      const grown = (a, b, t) => a + (b - a) * Math.min(1, Math.max(0, t));
      gl.uniform3fv(use.at.tint, tints[lane]);
      gl.uniform1f(use.at.power, power);
      gl.uniform1f(use.at.round, 0);
      gl.uniform1f(use.at.dash, beam.result === "?" ? 1 : 0);
      const wide = Math.max(.02, .05 * pane.s);
      if (!half) ribbonBetween(view, [from, y, z], [grown(from, pane.x, beam.at * 2), y, z], wide);
      else {
        if (beam.result === "P" && beam.at > .5) ribbonBetween(view, [pane.x, y, z], [grown(pane.x, to, beam.at * 2 - 1), y, z], wide);
        if (beam.at > .5) {
          gl.uniform1f(use.at.round, 1);
          const glow = beam.result === "F" ? .13 + .16 * Math.max(0, 1 - (clock - beam.landed) * 1.6) : .07;
          flare(view, [pane.x, y, z], glow * pane.s);
        }
      }
    }
    gl.disable(gl.BLEND);
  }

  function frame(now) {
    if (asleep) return;
    // Judge speed once the page has settled, and try the better level again if things calm down.
    const passed = now - last;
    started ||= now;
    if (last && now - started > 2500 && passed < 1000) {
      if (passed > 36) { slow++; quick = 0; } else { slow = Math.max(0, slow - .5); quick++; }
      if (slow > 60 && level < levels.length - 1) { level++; slow = 0; }
      if (quick > 900 && level && climbs < 2) { level--; climbs++; quick = 0; }
    }
    last = now;
    // Nothing is happening: every other frame is enough.
    if (resting && now - stirred > 1200 && drawn && (skipped = !skipped)) return requestAnimationFrame(frame);
    const gap = Math.min(.05, (now - drawn) / 1000 || .016);
    drawn = now;
    clock += gap;
    resize();
    const calm = still.matches, soft = rate => calm ? 1 : 1 - Math.exp(-gap * rate);
    pointer.sx = lerp(pointer.sx, calm ? 0 : pointer.x, soft(3.5));
    pointer.sy = lerp(pointer.sy, calm ? 0 : pointer.y, soft(3.5));
    shownHour = lerp(shownHour, hour, soft(7));
    const next = pickScene();
    const jumped = next && next !== current;
    current = next || current;
    const light = peeked ?? (next ? next.sky === "day" ? shownHour : typeof next.sky === "function" ? next.sky() : next.sky : 7);
    const low = Math.min(6, Math.floor(light)), mix = light - low;
    const aim = skies[low - 1].map((value, index) => lerp(value, skies[low][index], mix));
    stage.light = light;
    clear = lerp(clear, peeked === null ? 1 : 0, soft(9));
    sky = sky.map((value, index) => lerp(value, aim[index], soft(3.2)));

    if (next?.layout === "row") for (const pair of beams) for (const beam of pair) {
      if (!beam.result) continue;
      if (beam.wait > 0) { beam.wait -= calm ? 9 : gap; continue; }
      const before = beam.at;
      beam.at = calm ? 1 : Math.min(1, beam.at + gap * 4.2);
      if (before <= .5 && beam.at > .5) { beam.landed = clock; stage.onland?.(beam.result); }
    }
    resting = !beams.some(pair => pair.some(beam => beam.result && beam.at < 1));
    targets(next).forEach((goal, index) => {
      const pane = panes[index];
      if (["x", "y", "z", "s", "fade", "ry", "burst"].some(key => Math.abs(pane[key] - goal[key]) > .004)) resting = false;
      const quick = soft(jumped && pane.fade < .05 ? 99 : 11);
      for (const key of ["x", "y", "z", "s"]) pane[key] = lerp(pane[key], goal[key], next?.layout !== "flight" && pane.scroll !== scrollY && key === "y" ? 1 : quick);
      pane.scroll = scrollY;
      pane.ry = lerp(pane.ry, goal.ry, soft(8));
      pane.fade = lerp(pane.fade, goal.fade, soft(next ? 7 : 5));
      pane.show = lerp(pane.show, goal.show, soft(9));
      pane.lit = lerp(pane.lit, goal.lit, soft(8));
      // Glass breaks fast and heals slowly.
      pane.burst = lerp(pane.burst, goal.burst, soft(goal.burst > pane.burst ? 13 : 3.4));
      if (!goal.burst && pane.burst < .006) pane.burst = 0;
      if (goal.burst > .1 && !pane.cracked) { pane.cracked = true; if (next && next.layout !== "row") stage.onland?.("F"); }
      if (!goal.burst) pane.cracked = false;
      const position = Math.min(6, index + 1), result = next?.result?.(position) || "P", key = [next?.day?.() || "monday", index === 5 && mended ? "P" : result, fontsReady].join();
      if (index < 6 && next && pane.key !== key) { pane.key = key; const [d, r] = key.split(","); paint(pane.screen, screenFor(position, d, r)); }
    });
    draw(next);
    drawLenses(gap);
    requestAnimationFrame(frame);
  }

  function draw(item) {
    const {eye, view} = camera();
    gl.bindFramebuffer(gl.FRAMEBUFFER, scene);
    gl.viewport(0, 0, canvas.width, canvas.height);
    let use = programs.sky;
    gl.useProgram(use.program);
    gl.activeTexture(gl.TEXTURE0);
    const ink = drawHeading();
    gl.bindTexture(gl.TEXTURE_2D, words);
    gl.uniform1i(use.at.words, 0);
    gl.uniform1fv(use.at.sky, sky);
    gl.uniform1f(use.at.ratio, ratio);
    gl.uniform1f(use.at.time, still.matches ? 1 : clock);
    gl.uniform1f(use.at.ink, ink * clear);
    gl.bindVertexArray(screenQuad.vao);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    const row = item?.layout === "row" && peeked === null, step = row ? item.step || placeOf(item.element).w / 6 : 1;
    const across = panes[3].ry > .3 && item?.layout !== "stack" && peeked === null;
    const order = [...panes].filter(pane => pane.fade > .01).sort((a, b) => across ? a.x - b.x : a.z - b.z);
    for (const pane of order) {
      const {index} = pane, sheetFor = index === 6 ? pane : panes[index];
      if (row && index < 6) drawBeam(view, index, false, step, pane.fade);
      capture(...reach(view, pane));
      gl.bindTexture(gl.TEXTURE_2D, behind);
      use = programs.glass;
      gl.useProgram(use.program);
      const c = Math.cos(pane.ry), s = Math.sin(pane.ry), k = pane.s;
      gl.uniformMatrix4fv(use.at.view, false, view);
      gl.uniformMatrix4fv(use.at.model, false, new Float32Array([c * k, 0, -s * k, 0, 0, k, 0, 0, s * k, 0, c * k, 0, pane.x, pane.y + (still.matches ? 0 : Math.sin(clock * .7 + index) * .008), pane.z, 1]));
      gl.uniform1f(use.at.burst, pane.burst);
      gl.uniform2f(use.at.hit, hit[0], hit[1]);
      gl.uniform2f(use.at.size, index === 6 ? (across ? .62 : 1.18) : 1.248, index === 6 ? (across ? 1.1 : .82) : .78);
      gl.uniform2f(use.at.pixels, canvas.width, canvas.height);
      gl.uniform3fv(use.at.eye, eye);
      gl.uniform3f(use.at.light, sky[11], sky[12], sky[13]);
      gl.uniform3f(use.at.high, lerp(sky[0], 1, .35), lerp(sky[1], 1, .35), lerp(sky[2], 1, .35));
      gl.uniform1f(use.at.fade, Math.min(1, pane.fade));
      gl.uniform1f(use.at.lit, pane.lit);
      gl.uniform1f(use.at.show, pane.show);
      gl.uniform1f(use.at.plain, index === 6 ? 1 : 0);
      gl.uniform1i(use.at.behind, 0);
      gl.uniform1i(use.at.screen, 1);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, sheetFor.screen);
      gl.activeTexture(gl.TEXTURE0);
      gl.enable(gl.DEPTH_TEST);
      gl.clear(gl.DEPTH_BUFFER_BIT);
      gl.bindVertexArray(glass.vao);
      gl.drawArrays(gl.TRIANGLES, 0, glass.count);
      gl.disable(gl.DEPTH_TEST);
      if (row && index < 6) drawBeam(view, index, true, step, pane.fade);
    }
    capture(0, 0, canvas.width, canvas.height);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, flat);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, null);
    gl.blitFramebuffer(0, 0, canvas.width, canvas.height, 0, 0, canvas.width, canvas.height, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  // The part of the canvas a sheet can cover or bend, with room for flying pieces.
  function reach(view, pane) {
    const c = Math.cos(pane.ry) * pane.s, s = Math.sin(pane.ry) * pane.s, grow = .7 + pane.burst * 1.4, edge = [1, 1, -1, -1];
    for (const x of [-grow, grow]) for (const y of [-grow * .75, grow * .75]) for (const z of [-.05, .1 + pane.burst * 1.3]) {
      const p = [pane.x + x * 1.25 * c + z * s, pane.y + y * pane.s, pane.z - x * 1.25 * s + z * c];
      const v = [0, 1, 3].map(row => view[row] * p[0] + view[4 + row] * p[1] + view[8 + row] * p[2] + view[12 + row]);
      if (v[2] < .1) return [0, 0, canvas.width, canvas.height];
      edge[0] = Math.min(edge[0], v[0] / v[2]); edge[1] = Math.min(edge[1], v[1] / v[2]); edge[2] = Math.max(edge[2], v[0] / v[2]); edge[3] = Math.max(edge[3], v[1] / v[2]);
    }
    return edge.map((value, at) => Math.round(Math.min(1, Math.max(0, value / 2 + .5 + (at < 2 ? -.07 : .07))) * (at % 2 ? canvas.height : canvas.width)));
  }

  /* Controls are lenses in the same glass. Each one bends whatever the scene draws behind it. */
  const lensState = new WeakMap(), lensKinds = "[data-lens], main .primary, main .secondary, main .answer, main .choice, main .day-option, main .reply-option";
  function drawLenses(gap) {
    if ((lensTime -= gap) < 0) {
      lensTime = .25;
      lenses = [...document.querySelectorAll(lensKinds)].filter(item => item.checkVisibility ? item.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) : item.offsetParent);
    }
    const use = programs.lens, soft = still.matches ? 1 : 1 - Math.exp(-gap * 13), day = document.body.dataset.sky === "day";
    let begun = false;
    const put = (box, corner, state, tone) => {
      if (!begun) {
        begun = true;
        gl.bindTexture(gl.TEXTURE_2D, behind);
        gl.useProgram(use.program);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.bindVertexArray(screenQuad.vao);
        gl.uniform2f(use.at.pixels, canvas.width, canvas.height);
        gl.uniform2f(use.at.point, (pointer.x + 1) / 2 * canvas.width, (pointer.y + 1) / 2 * canvas.height);
        gl.uniform3f(use.at.light, lerp(sky[11], 1, .55), lerp(sky[12], 1, .55), lerp(sky[13], 1, .55));
        gl.uniform1f(use.at.unit, density);
        gl.uniform1i(use.at.behind, 0);
      }
      gl.uniform4f(use.at.box, (box.left + box.width / 2) * density, canvas.height - (box.top + box.height / 2) * density, box.width / 2 * density, box.height / 2 * density);
      gl.uniform1f(use.at.corner, Math.min(corner, box.height / 2, box.width / 2) * density);
      gl.uniform1f(use.at.solid, state.solid * .9);
      gl.uniform1f(use.at.hover, state.hover);
      gl.uniform1f(use.at.zoom, state.zoom || 0);
      gl.uniform1f(use.at.age, state.pressed === undefined ? 9 : clock - state.pressed);
      gl.uniform2f(use.at.press, (state.px || 0) * density, canvas.height - (state.py || 0) * density);
      gl.uniform3fv(use.at.tone, tone);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    };
    for (const item of lenses) {
      const box = item.getBoundingClientRect();
      if (!box.width || box.bottom < 0 || box.top > height || box.right < 0 || box.left > width) continue;
      let state = lensState.get(item);
      if (!state) lensState.set(item, state = {solid: 0, hover: 0});
      const full = item.matches('.primary, .right, [aria-pressed="true"]:not(.sound), :has(> input:checked)');
      state.solid = lerp(state.solid, full ? 1 : 0, soft);
      state.hover = lerp(state.hover, item.matches(":hover, :focus-visible") && !item.disabled ? 1 : 0, soft);
      put(box, Number(item.dataset.lens) || 12, state, day ? [.086, .035, .02] : [1, .973, .945]);
    }
    if (loupe.on || loupe.size > .5) {
      loupe.size = lerp(loupe.size, loupe.on ? 58 : 0, soft);
      loupe.x = lerp(loupe.x, loupe.tx, still.matches ? 1 : 1 - Math.exp(-gap * 16)); loupe.y = lerp(loupe.y, loupe.ty, still.matches ? 1 : 1 - Math.exp(-gap * 16));
      put({left: loupe.x - loupe.size, top: loupe.y - loupe.size, width: loupe.size * 2, height: loupe.size * 2}, 999, {solid: 0, hover: .4, zoom: .3}, [1, 1, 1]);
    }
    gl.disable(gl.BLEND);
  }
  const loupe = {on: false, size: 0, x: 0, y: 0, tx: 0, ty: 0};
  addEventListener("pointerdown", event => {
    const item = event.target.closest?.(lensKinds);
    const state = item && lensState.get(item);
    if (state) Object.assign(state, {pressed: clock, px: event.clientX, py: event.clientY});
  }, {passive: true});

  function wake() {
    const sleep = document.hidden;
    if (sleep === asleep) return;
    asleep = sleep;
    last = 0;
    if (!asleep) requestAnimationFrame(frame);
  }

  addEventListener("pointermove", event => { pointer.x = event.clientX / (width || 1) * 2 - 1; pointer.y = 1 - event.clientY / (height || 1) * 2; }, {passive: true});
  for (const name of ["pointermove", "pointerdown", "scroll", "keydown", "input"]) addEventListener(name, () => { stirred = performance.now(); }, {passive: true, capture: true});
  document.addEventListener("visibilitychange", wake);
  canvas.addEventListener("webglcontextlost", () => { asleep = true; canvas.hidden = true; document.documentElement.classList.remove("glass", "soft"); });
  document.documentElement.classList.add("glass");
  heading = document.querySelector("[data-glass]");
  Promise.all(["800 extra-condensed 60px Archivo", "600 30px Archivo"].map(font => document.fonts.load(font))).catch(() => {}).then(() => { fontsReady = true; headingKey = ""; });
  requestAnimationFrame(wake);

  return {
    ready: true,
    scene(element, options) { scenes = scenes.filter(item => item.element !== element); scenes.push({element, result: () => "P", ...options}); },
    hour(value, jump) { hour = value; if (jump) shownHour = value; },
    /* Results are one character for each copy. A changed result fires its own beam. */
    lanes(own, today, again) {
      for (let i = 0; i < 6; i++) [own?.[i], today?.[i]].forEach((result, lane) => {
        const beam = beams[i][lane];
        if (beam.result === (result || null) && !again) return;
        Object.assign(beam, {result: result || null, at: 0, wait: again ? i * .15 + lane * .5 : 0});
      });
    },
    fix(value) { mended = value; },
    open(position) { opened = position || 0; },
    focus(position) { focused = position || 0; },
    turn(value) { spin = Math.max(-1.05, Math.min(1.05, value)); return spin; },
    peek(value) { peeked = value; },
    loupe(on, x, y) { if (on && loupe.size < 1) { loupe.x = x; loupe.y = y; } loupe.on = on; if (on) { loupe.tx = x; loupe.ty = y; } },
    /* A picture of the glass as it stands, ready for words. */
    photo(target) {
      const out = target.canvas, cut = Math.min(canvas.width / out.width, canvas.height / out.height), high = tall * cut * out.height / canvas.height;
      const wide = high * out.width / out.height * .92, kept = panes.map(pane => ({...pane})), title = heading;
      rowLayout({x: 0, y: high * .16, w: wide, h: high * .56}).forEach((goal, index) => Object.assign(panes[index], goal));
      heading = null;
      draw({layout: "row", step: wide / 6});
      heading = title;
      target.drawImage(canvas, (canvas.width - cut * out.width) / 2, (canvas.height - cut * out.height) / 2, cut * out.width, cut * out.height, 0, 0, out.width, out.height);
      kept.forEach((pane, index) => Object.assign(panes[index], pane));
      return true;
    }
  };
})();
