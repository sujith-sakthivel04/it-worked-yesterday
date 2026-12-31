"use strict";
// Six copies of one computer as six sheets of glass, drawn with plain WebGL.
// The panes follow elements on the page, so they scroll and line up with the text around them.

const stage = (() => {
  const canvas = document.getElementById("stage");
  const still = matchMedia("(prefers-reduced-motion: reduce)"), mouse = matchMedia("(hover: hover)");
  const quiet = {ready: false, scene() {}, hour() {}, lanes() {}, fix() {}, open() {}, focus() {}, turn() { return 0; }, peek() {}, mood() {}, loupe() {}, photo() { return false; }};
  let main;
  try { main = canvas.getContext("webgl2", {antialias: false, depth: false, powerPreference: "high-performance"}); } catch { /* The page works without it. */ }
  if (!main) { canvas.hidden = true; return quiet; }
  const gl = main;

  const chip = (() => { try { const more = gl.getExtension("WEBGL_debug_renderer_info"); return String(gl.getParameter(more ? more.UNMASKED_RENDERER_WEBGL : gl.RENDERER)); } catch { return ""; } })();
  const software = /swiftshader|llvmpipe|basic render|software/i.test(chip);
  /* Pocket: how phones, tablets and most laptops draw the page. Only a separate graphics card gets the full picture.
     The sky is one small picture that never moves, the glass sits in the page like any image, and the page's own styles draw the buttons.
     So scrolling needs no script at all, and nothing can shake or fall behind. */
  const touch = matchMedia("(hover: none) and (pointer: coarse)").matches, shared = /intel|uhd|iris|vega|radeon\(tm\) graphics|mali|adreno/i.test(chip);
  let pocket = software || touch || shared;
  try { const look = localStorage.getItem("iwy.look"); if (look) pocket = look === "pocket"; } catch { /* Optional. */ }
  /* Moods: top, middle, bottom, light position, light colour, ink colour, then how much sea, curtain and streak.
     The first six are the hours of the day. The rest belong to one chapter each. */
  const rgb = hex => [1, 3, 5].map(at => parseInt(hex.slice(at, at + 2), 16) / 255);
  const skies = [
    ["#8FB7E8", "#F6C6D9", "#FFE9C2", .18, .36, "#FFF6E0", "#C8A6FF", 1, 0, 0], ["#7CC6F2", "#C9EBDD", "#FFF0B8", .30, .55, "#FFFDF0", "#6FE0C0", 1, 0, 0],
    ["#4AA3F0", "#8AD4F5", "#E4F7D8", .45, .78, "#FFFFFF", "#53F0D8", 1, 0, 0], ["#3D93EA", "#7CD0E0", "#FFE9A3", .60, .80, "#FFFFFF", "#FFDD55", 1, 0, 0],
    ["#7FA6E0", "#F7B98F", "#FFB347", .76, .52, "#FFF3C9", "#FF6FA0", 1, 0, 0], ["#EE5148", "#FF7F3A", "#FFC94F", .86, .30, "#FFE9A8", "#FF4F9A", 1, 0, 0],
    ["#0E0B2E", "#24124F", "#6A1F4E", .78, .02, "#D9563A", "#FF6A3D", 0, .5, 0], ["#04161B", "#06343A", "#0A5A4C", .3, 1.05, "#2FA98A", "#58FFB0", 0, 1, 0],
    ["#FFB3C7", "#FFA68A", "#FFE08A", .2, .75, "#FFF4D8", "#B388FF", 0, 0, 0], ["#060B26", "#0B1B52", "#17348C", .5, .5, "#4D7FE0", "#FFB347", 0, 0, 1],
    ["#BFF2D0", "#E2F59A", "#FFF2A8", .8, .85, "#FFFFFF", "#3FCFC8", 0, 0, 0], ["#1C0624", "#430C48", "#8C1950", .15, .05, "#D9483F", "#FFB03A", 0, .35, .25],
    ["#150809", "#2B0D0D", "#6B1B0F", .74, -.10, "#A83A1A", "#FF7A35", 0, .25, 0]
  ].map(row => [...rgb(row[0]), ...rgb(row[1]), ...rgb(row[2]), row[3], row[4], ...rgb(row[5]), ...rgb(row[6]), row[7], row[8], row[9]]);

  const common = `#version 300 es
  precision highp float; precision highp int;
  // Whole numbers give every graphics chip the same answer. Rounded fractions left hard seams on some phones.
  float hash(vec2 p){ uvec2 q=uvec2(ivec2(floor(p)))*uvec2(1597334673u,3812015801u); uint n=(q.x^q.y)*1597334673u; return float(n>>8)/16777216.; }`;

  const skyShader = [`#version 300 es
      in vec2 at; out vec2 uv; void main(){ uv=at*.5+.5; gl_Position=vec4(at,0.,1.); }`, common + `
      in vec2 uv; out vec4 color; uniform float before[20],after[20]; uniform float ratio,time,pour,from; uniform sampler2D flow;
      float value(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f); return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+1.),f.x),f.y); }
      float cloud(vec2 p){ return value(p)*.55+value(p*2.03+7.1)*.29+value(p*4.1+3.7)*.16; }
      vec3 paintSky(float m[20],vec3 push,vec2 warp,float n,float fold){
        vec3 a=vec3(m[0],m[1],m[2]),b=vec3(m[3],m[4],m[5]),c=vec3(m[6],m[7],m[8]),l=vec3(m[11],m[12],m[13]),k=vec3(m[14],m[15],m[16]);
        float y=uv.y+(n-.5)*.42+push.y*.12;
        vec3 s=mix(c,b,smoothstep(.02,.5,y)); s=mix(s,a,smoothstep(.45,1.02,y));
        // Silk folds carry the accent colour through the sky.
        s=mix(s,k,.46*fold*smoothstep(.35,.85,warp.y)); s=mix(s,l,.20*pow(1.-abs(fold*2.-1.),6.)*smoothstep(.4,.8,warp.x));
        vec2 d=(uv-vec2(m[9],m[10]))*vec2(ratio,1.)+push.xy*.08; float r2=length(d);
        s=mix(s,l,.55*exp(-r2*r2*8.)); s+=l*.08*exp(-r2*1.8);
        if(m[17]>.01){ // A sea under the light.
          float shore=.30-uv.y; if(shore>0.){ float far=1./(shore+.035); vec2 w=vec2((uv.x-m[9])*ratio*far*.9,far*2.2+time*.5)+push.xy*3.;
            float wave=value(w*vec2(1.,3.))*.6+value(w*vec2(2.3,7.)+time*.4)*.4;
            float path=exp(-pow((uv.x-m[9])*ratio*(1.6+shore*1.5),2.)*2.2);
            s=mix(s,mix(mix(a,b,.45),l,smoothstep(.50,.78,wave)*(.25+.75*path)),m[17]*.42*smoothstep(0.,.03,shore)*smoothstep(.36,.12,shore)); } }
        if(m[18]>.01){ // Curtains of light.
          float x=uv.x*ratio*1.3+warp.x*1.5+push.x*.6, lift=uv.y-.42-.22*value(vec2(x*1.1,time*.07));
          float ray=.55+.45*value(vec2(x*13.,time*.35)), veil=smoothstep(0.,.05,lift)*exp(-lift*4.2)*ray*smoothstep(.3,.75,value(vec2(x*1.7-time*.05,2.)));
          s+=mix(k,l,smoothstep(0.,.35,lift))*veil*m[18]*.42; }
        if(m[19]>.01){ // Time rushing past.
          vec2 o=(uv-vec2(.62,.62))*vec2(ratio,1.)+push.xy*.1; float turn=atan(o.y,o.x)*28., id=floor(turn), run=fract(hash(vec2(id,3.))+log(length(o)+.02)*.5-time*(.05+.09*hash(vec2(id,9.))));
          float line=smoothstep(.5,.1,abs(fract(turn)-.5))*smoothstep(.75,1.,run)*step(.45,hash(vec2(id,5.)))*smoothstep(.12,.7,length(o));
          s+=mix(l,k,step(.75,hash(vec2(id,1.))))*line*.55*m[19]; }
        return mix(s,mix(k,l,push.z*.3),clamp(push.z*1.25,0.,1.)*.72); }
      void main(){
        vec3 push=texture(flow,uv).xyz; vec2 p=(uv-.5)*vec2(ratio,1.)-push.xy*.22; float t=time*.045;
        vec2 warp=vec2(cloud(p*1.5+vec2(t,-t)),cloud(p*1.5+vec2(5.2-t,1.3+t*.7)));
        float n=cloud(p*1.3+warp*1.9+t*.5), fold=sin((p.x*.8+p.y*1.5+warp.x*2.4+n*1.6)*4.2+t*2.)*.5+.5;
        vec3 s=paintSky(after,push,warp,n,fold);
        if(pour<1.){ float edge=pour*1.75-(from>0.?uv.y:1.-uv.y)-(n-.2)*.75, wet=smoothstep(0.,.05,edge);
          s=mix(paintSky(before,push,warp,n,fold),s,wet); s+=vec3(after[11],after[12],after[13])*.35*exp(-edge*edge*500.); }
        color=vec4(s,1.); }`];
  const programs = {
    /* The sky is painted small and soft. Two moods can be on it at once while one pours over the other. */
    sky: make(...skyShader),
    /* A small map of where the air is moving. The pointer, the scroll and every press stir it. */
    flow: make(`#version 300 es
      in vec2 at; out vec2 uv; void main(){ uv=at*.5+.5; gl_Position=vec4(at,0.,1.); }`, common + `
      in vec2 uv; out vec4 color; uniform sampler2D flow; uniform vec4 stir; uniform vec2 was; uniform vec3 press; uniform float ratio,gap,rush;
      void main(){ vec3 v=texture(flow,uv).xyz; v=texture(flow,uv-v.xy*vec2(1./ratio,1.)*gap*.9).xyz;
        v=v*.985+(texture(flow,uv+vec2(.012,0)).xyz+texture(flow,uv-vec2(.012,0)).xyz+texture(flow,uv+vec2(0,.02)).xyz+texture(flow,uv-vec2(0,.02)).xyz-4.*v)*.035;
        v*=exp(-gap*vec3(.8,.8,.55));
        vec2 d=(uv-stir.xy)*vec2(ratio,1.), l=(was-stir.xy)*vec2(ratio,1.); d-=l*clamp(dot(d,l)/max(dot(l,l),1e-6),0.,1.); float near=exp(-dot(d,d)*150.); v.xy+=stir.zw*near; v.z+=min(length(stir.zw)*3.,.4)*near;
        vec2 e=(uv-press.xy)*vec2(ratio,1.); float hit=exp(-dot(e,e)*26.)*press.z; v.xy+=normalize(e+1e-4)*hit*.5; v.z+=hit*.5;
        v.y+=rush*(.6+.4*sin(uv.x*17.)); color=vec4(clamp(v,vec3(-1.5,-1.5,0.),vec3(1.5,1.5,1.)),1.); }`),
    back: make(`#version 300 es
      in vec2 at; out vec2 uv; void main(){ uv=at*.5+.5; gl_Position=vec4(at,0.,1.); }`, common + `
      in vec2 uv; out vec4 color; uniform sampler2D air,words; uniform vec4 place,look; uniform float ink,time;
      void main(){ vec3 s=texture(air,look.xy+uv*look.zw).rgb; vec2 w=(uv-place.xy)/place.zw;
        if(ink>0.&&w.x>0.&&w.y>0.&&w.x<1.&&w.y<1.) s=mix(s,vec3(.086,.035,.02),texture(words,vec2(w.x,1.-w.y)).a*ink);
        s+=(hash(gl_FragCoord.xy+floor(fract(time)*997.))-.5)/70.; color=vec4(s,1.); }`),
    /* Pieces of the replies themselves drift past, and the moving air carries them. */
    bits: make(`#version 300 es
      in vec4 spot; uniform sampler2D flow; uniform float drift,ratio,unit; uniform vec2 pixels; out float shown; out vec2 mark; flat out float sign_; flat out float lane;
      void main(){ float deep=.25+.75*spot.z*spot.z; vec2 p=vec2(fract(spot.x+drift*(.010+.03*deep)*(fract(spot.w*7.)>.5?1.:-1.))*1.16-.08,spot.y);
        p.y+=sin(p.x*7.+spot.w*40.+drift*.12)*.025; vec3 v=textureLod(flow,p,0.).xyz; p+=v.xy*vec2(1./ratio,1.)*.16*deep;
        mark=vec2(gl_VertexID%2,gl_VertexID/2); vec2 size=(44.+84.*deep)*unit/pixels*vec2(1.,.3); gl_Position=vec4((p+(mark-.5)*size)*2.-1.,0.,1.); mark.y=.65-mark.y*.3; lane=fract(spot.w*7.); sign_=floor(fract(spot.w*13.7)*8.)+(lane>.5?8.:0.);
        shown=(.12+.26*deep)*(1.+min(v.z*2.5,1.8))*smoothstep(-.06,.04,p.x)*smoothstep(1.06,.96,p.x); }`, common + `
      in float shown; in vec2 mark; flat in float sign_; flat in float lane; out vec4 color; uniform sampler2D signs,words; uniform vec3 light,ink; uniform vec4 place; uniform vec2 pixels; uniform float hide,power;
      void main(){ vec2 g=vec2(mod(sign_,4.),floor(sign_/4.)); float a=texture(signs,(g+mark)/4.).a*shown*power; if(a<.01) discard;
        vec2 w=(gl_FragCoord.xy/pixels-place.xy)/place.zw; if(hide>0.&&w.x>0.&&w.y>0.&&w.x<1.&&w.y<1.) a*=1.-texture(words,vec2(w.x,1.-w.y)).a*hide;
        color=vec4(mix(light,ink,step(.5,lane)*.7)*a,a); }`),
    glass: make(common + `
      in vec3 spot; in vec2 uv; in vec2 heart; in vec3 normal; in vec4 kind;
      uniform mat4 view,model; uniform float burst,time; uniform vec2 hit; uniform vec2 size;
      centroid out vec2 tex; out vec3 face; out float edge; out vec3 seen; out vec2 cell; flat out float piece;
      vec3 spin(vec3 v,vec3 k,float a){ return v*cos(a)+cross(k,v)*sin(a)+k*dot(k,v)*(1.-cos(a)); }
      void main(){
        vec2 off=heart-hit; float far=length(off); float pull=burst*exp(-far*1.5);
        vec2 way=off/max(far,.02); float r=kind.y;
        vec3 k=normalize(vec3(way.y+r-.5,-way.x,.4*r)); float turn=pull*(r-.5)*2.6+sin(time*(.7+r)+r*40.)*.16*pull;
        vec3 local=spot-vec3(heart,0.);
        vec3 p=spin(local*(1.-.10*min(burst,1.)*exp(-far*.6)),k,turn)+vec3(heart,0.);
        p+=vec3(way*pull*(.12+.34*r),pull*(r*1.15-.12));
        tex=uv; face=mat3(model)*spin(normal,k,turn); edge=kind.x; piece=r; cell=kind.zw;
        vec4 w=model*vec4(p*vec3(size,1.),1.); seen=w.xyz; gl_Position=view*w; }`, common + `
      centroid in vec2 tex; in vec3 face; in float edge; in vec3 seen; in vec2 cell; flat in float piece; out vec4 color;
      uniform sampler2D behind,screen; uniform vec2 pixels; uniform vec3 eye,light,high; uniform float fade,burst,lit,plain,show,alone; uniform vec2 size;
      void main(){
        vec2 at=gl_FragCoord.xy/pixels; vec3 n=normalize(face), v=normalize(eye-seen); if(dot(n,v)<0.) n=-n;
        vec2 rim=min(tex,1.-tex)*size; float e=min(rim.x,rim.y);
        vec2 lean=vec2(rim.x<rim.y?sign(tex.x-.5):0.,rim.x<rim.y?0.:sign(tex.y-.5))*smoothstep(.07,0.,e);
        vec2 bend=lean*.034+n.xy*vec2(.012,.03)+(piece-.5)*.03*min(burst*3.,1.); bend*=1.-.75*plain;
        // Broken glass splits colours more, and every piece catches the light on its own.
        float torn=min(burst*5.,1.);
        vec3 c; c.r=texture(behind,at-bend*(.90-.22*torn)).r; c.g=texture(behind,at-bend).g; c.b=texture(behind,at-bend*(1.12+.26*torn)).b;
        float shine=pow(1.-max(dot(n,v),0.),3.);
        c=mix(c,high,clamp(.07+shine*.5,0.,.6)*(1.-.6*plain));
        float sheen=tex.x*.8+tex.y*.45+eye.x*.35; float room=1.-.6*dot(c,vec3(.3333)); c+=light*room*(.10*smoothstep(.12,0.,abs(sheen-.62))+.05*smoothstep(.05,0.,abs(sheen-.82)));
        c+=light*room*(.7*smoothstep(.012,0.,e)+.14*smoothstep(.07,.0,e));
        if(edge<1.5){ if(plain<.5){ vec4 s=texture(screen,vec2(tex.x,1.-tex.y),-.7); s*=show; c=c*(1.-s.a)+s.rgb*(edge<.5?1.:.6); } }
        else c=mix(c,mix(high,vec3(1.),.6),edge>2.5?.5:.30);
        c+=light*lit*(.10*(1.-plain)+.03+.7*smoothstep(.02,0.,e));
        if(torn>0.&&plain<.5){
          c*=1.+(piece-.5)*.34*torn;
          vec2 gone=min(cell,1.-cell)/max(fwidth(cell),1e-4); float cut=smoothstep(2.1,.3,min(gone.x,gone.y));
          float glint=pow(max(dot(n,normalize(v+vec3(-.42,.66,.5))),0.),42.);
          c+=mix(light,vec3(1.),.55)*torn*(edge<1.5?cut*(.22+.6*piece):.12); c+=light*glint*torn*(.25+.75*piece); }
        color=alone>.5?vec4(c*fade,fade):vec4(mix(texture(behind,at).rgb,c,fade),1.); }`),
    /* Lays the smoothed sheets over the page's picture. */
    lay: make(`#version 300 es
      in vec2 at; uniform vec4 part; void main(){ gl_Position=vec4(mix(part.xy,part.zw,at*.5+.5)*2.-1.,0.,1.); }`, common + `
      out vec4 color; uniform sampler2D sheets; void main(){ color=texelFetch(sheets,ivec2(gl_FragCoord.xy),0); }`),
    /* Controls: a box of glass, a drop that melts into it, liquid inside, and cracks that heal. */
    lens: make(`#version 300 es
      in vec2 at; uniform vec4 box; uniform vec2 pixels; uniform float extra; out vec2 spot;
      void main(){ spot=at*(box.zw+2.+extra); vec2 p=box.xy+spot; gl_Position=vec4(p/pixels*2.-1.,0.,1.); }`, common + `
      in vec2 spot; out vec4 color; uniform sampler2D behind; uniform vec4 box; uniform vec2 pixels,point,press; uniform vec3 tone,light,drop;
      uniform float corner,fill,tilt,stirred,hover,age,unit,zoom,time;
      float shape(vec2 p){ vec2 q=abs(p)-box.zw+corner; float d=length(max(q,0.))+min(max(q.x,q.y),0.)-corner;
        if(drop.z>.5){ float e=length(p-drop.xy)-drop.z,k=30.*unit,h=max(k-abs(d-e),0.)/k; d=min(d,e)-h*h*k*.25; } return d; }
      float slipLevel(float f){ return f*14.*unit; }
      void main(){
        float sd=shape(spot), a=smoothstep(.7,-.7,sd); if(a<=0.) discard;
        vec2 n=normalize(vec2(shape(spot+vec2(1.5,0.))-shape(spot-vec2(1.5,0.)),shape(spot+vec2(0.,1.5))-shape(spot-vec2(0.,1.5)))+1e-5);
        float wide=min(15.*unit,min(box.z,box.w)*.8), t=clamp(1.+sd/wide,0.,1.);
        vec2 frag=box.xy+spot, bend=n*t*t*(26.+hover*12.)*unit;
        vec2 away=frag-press; float far=length(away), ring=far-age*620.*unit, crack=0., facet=0.;
        bend+=away/max(far,1.)*sin(ring/(9.*unit))*exp(-abs(ring)/(34.*unit))*exp(-age*3.2)*12.*unit;
        if(age<1.9){ // Pieces are smaller near the press. They slip, then close from the outside in.
          // Long shards run out from the press, crossed by a few rings.
          float lg=far/unit; vec2 g=vec2(atan(away.y,away.x)*1.75070,log2(lg/16.+1.)*1.15), cell=floor(g), part=fract(g), mine=vec2(0.); float one=9.,two=9.;
          for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++){ vec2 o=vec2(x,y),id=cell+o; id.x=mod(id.x+22.,11.); vec2 c=o+.12+.76*vec2(hash(id+.37),hash(id+4.1))-part; float d=dot(c,c); if(d<one){ two=one; one=d; mine=id; } else if(d<two) two=d; }
          float live=smoothstep(1.9,.15,age+lg*.0016)*smoothstep(0.,.03,age-lg*.0004); vec2 slip=vec2(hash(mine+1.7),hash(mine+8.3))-.5;
          bend+=slip*30.*unit*live; facet=(slip.x+slip.y)*live; crack=smoothstep(1.6*unit/max(far,6.*unit)+.022,0.,sqrt(two)-sqrt(one))*live; }
        vec2 base=frag-spot*zoom;
        vec3 c=vec3(texture(behind,(base-bend*.86)/pixels).r,texture(behind,(base-bend)/pixels).g,texture(behind,(base-bend*1.16)/pixels).b);
        float wave=(sin(spot.x/(17.*unit)+time*5.2)*2.6+sin(spot.x/(29.*unit)-time*3.7)*2.2)*unit*stirred+tilt*spot.x+slipLevel(facet);
        float top=-box.w+2.*box.w*fill*1.06-spot.y+wave, wet=fill>.995&&stirred<.02?1.:smoothstep(-1.*unit,1.*unit,top)*step(.004,fill);
        c*=1.-.13*t*t*(1.-wet); c=mix(c,light,.05+.07*hover); c=mix(c,tone,wet*(.93-.30*t*t));
        c+=light*exp(-abs(top)/(1.6*unit))*.5*step(.004,fill)*(1.-step(.995,fill)*step(stirred,.02));
        float near=exp(-dot(frag-point,frag-point)/(15000.*unit*unit));
        float key=pow(max(dot(n,normalize(vec2(-.5,.86))),0.),2.)+.55*pow(max(dot(n,normalize(vec2(.6,-.8))),0.),3.);
        float rim=smoothstep(2.6*unit,0.,-sd);
        c+=light*(rim*(.22+.55*key+1.3*near)+t*t*.13*key+near*.07*(1.-wet)+exp(-abs(ring)/(22.*unit))*exp(-age*4.)*.35+facet*.22);
        c=mix(c,mix(light,vec3(1.),.4),crack*.75);
        color=vec4(c*a,a); }`),
    beam: make(`#version 300 es
      in vec4 spot; out vec2 uv; void main(){ uv=spot.zw; gl_Position=vec4(spot.xy,0.,1.); }`, common + `
      in vec2 uv; out vec4 color; uniform vec3 tint; uniform float time,power,round,dash,head,born,age,broke;
      float grain(float x){ float i=floor(x),f=fract(x); f=f*f*(3.-2.*f); return mix(hash(vec2(i,3.)),hash(vec2(i+1.,3.)),f); }
      void main(){
        if(round<.5){ // A white-hot thread inside a wide soft glow, with light running along it.
          float d=abs(uv.y), soft=(1.-d*d)*(1.-d*d);
          float flow=.72+.38*grain(uv.x*2.2-time*7.)+.2*grain(uv.x*6.-time*15.), pulse=exp(-pow((fract(uv.x*.16-time*.42)-.5)*9.,2.));
          float tip=exp(-pow(max(head-uv.x,0.)*3.2,2.));
          float thread=exp(-d*d*(900.-420.*max(pulse,tip))), body=exp(-d*d*70.), halo=soft/(1.+d*d*42.);
          float on=smoothstep(0.,.5,uv.x-born); on*=dash>.5?smoothstep(.42,.5,abs(fract(uv.x*1.6-time*.5)-.5)+.18):1.;
          vec3 c=(vec3(1.)*thread*(1.+.5*pulse)+tint*body*(.85*flow+.4*pulse)+tint*tint*halo*(.42*flow+.34*pulse+.6*tip))*power*on;
          color=vec4(c,min(1.,thread*.9+body*.25)*power*on); return; }
        // Where it lands: a flash, a ring, and sparks if the glass gave way.
        float r=length(uv), edge=1.-smoothstep(.72,1.,r), hit=exp(-age*5.);
        float glow=exp(-r*r*260.)+exp(-r*11.)*(.16+.9*hit), star=exp(-abs(uv.y)*46.)*exp(-abs(uv.x)*5.)*(.30+.8*hit)+exp(-abs(uv.x)*70.)*exp(-abs(uv.y)*9.)*(.16+.5*hit);
        float ring=exp(-pow((r-.08-age*1.5)*17.,2.))*exp(-age*5.);
        vec3 c=vec3(1.)*glow*.6+tint*(star+glow+ring*.7);
        if(broke>.5&&age<2.6) for(int k=0;k<2;k++){ // Sparks slow down, sink and go out.
          float turn=(atan(uv.y+age*age*.05,uv.x)/6.28319+.5)*(k==0?26.:17.), id=floor(turn)+float(k)*40.; float h=hash(vec2(id,2.)), go=(1.-exp(-age*(2.2+2.*h)))*(.22+.72*hash(vec2(id,8.)));
          float across=abs(fract(turn)-.3-.4*h)*6.28319*r/(k==0?26.:17.);
          c+=mix(tint,vec3(1.),.6)*smoothstep(.011,.002,across)*smoothstep(.13*exp(-age*2.)+.02,0.,abs(r-go))*exp(-age*(1.4+1.6*h))*1.5; }
        color=vec4(c*edge*power,min(1.,glow)*.5*edge*power); }`)
  };

  function make(vertex, fragment, gl = main) {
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
  let whole = 0;
  function sheet() {
    const corners = [[1, 1], [-1, 1], [-1, -1], [1, -1]].map(([x, y]) => Math.atan2(y * .5 - hit[1], x * .5 - hit[0]));
    const angles = [...corners];
    for (let i = 0; i < 19; i++) angles.push(-Math.PI + (i + random() * .7) / 19 * Math.PI * 2);
    angles.sort((a, b) => a - b);
    const rings = [0, .07, .17, .31, .5, .74, 1], last = rings.length - 1;
    const grid = rings.map((ring, r) => angles.map(angle => {
      const swing = r && r < last ? angle + (random() - .5) * .16 : angle;
      const [x, y] = [Math.cos(swing), Math.sin(swing)];
      const reach = Math.min(x > 0 ? (.5 - hit[0]) / x : x < 0 ? (-.5 - hit[0]) / x : 9, y > 0 ? (.5 - hit[1]) / y : y < 0 ? (-.5 - hit[1]) / y : 9);
      const amount = r && r < last ? ring * (.82 + random() * .36) : ring;
      return [hit[0] + x * reach * Math.min(amount, 1), hit[1] + y * reach * Math.min(amount, 1)];
    }));
    // Faces first, then the outer rim: a whole sheet needs nothing else. The inside only shows once it breaks.
    const faces = [], rim = [], inside = [], corner = [[0, 0], [1, 0], [1, 1], [0, 1]];
    const point = (list, p, z, heart, normal, kind, piece, at = [.5, .5]) => list.push(p[0], p[1], z, p[0] + .5, p[1] + .5, ...heart, ...normal, kind, piece, ...at);
    for (let r = 0; r < last; r++) for (let a = 0; a < angles.length; a++) {
      const next = (a + 1) % angles.length;
      const cell = [grid[r][a], grid[r + 1][a], grid[r + 1][next], grid[r][next]];
      const heart = [0, 1].map(axis => cell.reduce((sum, p) => sum + p[axis], 0) / 4), piece = random();
      for (const i of [0, 1, 2, 0, 2, 3]) point(faces, cell[i], thick, heart, [0, 0, 1], 0, piece, corner[i]);
      for (const i of [0, 1, 2, 0, 2, 3]) point(inside, cell[i], -thick, heart, [0, 0, -1], 1, piece, corner[i]);
      for (let i = 0; i < 4; i++) {
        const p = cell[i], q = cell[(i + 1) % 4], dx = q[0] - p[0], dy = q[1] - p[1], long = Math.hypot(dx, dy) || 1;
        const normal = [dy / long, -dx / long, 0], outer = r === last - 1 && i === 1;
        for (const [s, z] of [[p, -thick], [q, -thick], [q, thick], [p, -thick], [q, thick], [p, thick]]) point(outer ? rim : inside, s, z, heart, normal, outer ? 3 : 2, piece);
      }
    }
    whole = (faces.length + rim.length) / 14;
    return new Float32Array([...faces, ...rim, ...inside]);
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
  const glass = array(sheet(), [3, 2, 2, 3, 4]);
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
    if (sharp && !software) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 4);
  }
  const behind = texture(false), words = texture(false);
  /* Air: two small maps that take turns, and a half-size painting of the sky. */
  const canFlow = gl.getExtension("EXT_color_buffer_float") || gl.getExtension("EXT_color_buffer_half_float");
  const target = (wide, high, format, kind) => {
    const image = texture(false), frame = gl.createFramebuffer();
    gl.texImage2D(gl.TEXTURE_2D, 0, format, wide, high, 0, gl.RGBA, kind, null);
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, image, 0);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    return {image, frame, wide, high};
  };
  let airs = [0, 1].map(() => canFlow ? target(128, 72, gl.RGBA16F, gl.HALF_FLOAT) : target(1, 1, gl.RGBA8, gl.UNSIGNED_BYTE));
  const paintings = [[480, 270], [270, 480]].map(([wide, high]) => target(wide, high, gl.RGBA8, gl.UNSIGNED_BYTE));
  const bits = array(new Float32Array(Array.from({length: 120 * 4}, random)), [4]);
  gl.vertexAttribDivisor(0, 1);
  const signs = texture(true);
  /* The page's picture is drawn straight to the screen, once. Only the sheets go through a smoothing buffer,
     and only the part a sheet or a control covers is copied for it to bend. */
  const smoothing = gl.createFramebuffer(), flat = gl.createFramebuffer(), paintBuffer = gl.createRenderbuffer(), depthBuffer = gl.createRenderbuffer(), sheets = texture(false);
  /* In pocket the canvas itself holds nothing but glass, so what the glass bends is kept in a picture of its own. */
  const whole_ = texture(false), wholeFrame = gl.createFramebuffer();
  const places = () => pocket ? [wholeFrame, null] : [null];
  function capture([x0, y0, x1, y1]) {
    if (x1 <= x0 || y1 <= y0) return;
    gl.bindFramebuffer(gl.FRAMEBUFFER, places()[0]);
    gl.bindTexture(gl.TEXTURE_2D, behind);
    gl.copyTexSubImage2D(gl.TEXTURE_2D, 0, x0, y0, x0, y0, x1 - x0, y1 - y0);
  }

  /* What is on each screen */
  const hours = ["09:10", "10:00", "11:30", "13:15", "15:40", "Now"];
  function screenFor(position, day, result) {
    const c = document.createElement("canvas"), g = c.getContext("2d");
    c.width = 864; c.height = 540; g.scale(.75, .75);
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
  let scenes = [], hour = 6, shownHour = 6, mended = false, opened = 0, focused = 0, spin = -.78, peeked = null, mood = null, before = skies[5], after = skies[5], pour = 1, from = 1, toned = 6, drift = 0, seenScroll = scrollY, rush = 0, stir = [.5, .5, 0, 0], was = [.5, .5], press = [0, 0, 0], clear = 1, loose = 1, lensTime = 0, lenses = [];
  let sky = [...skies[5]], ratio = 1, width = 0, height = 0, density = 1, level = 0, last = 0, drawn = 0, started = 0, stirred = 0, resting = false, clock = 0, asleep = true, heading, headingKey = "", wordsSize = [1, 1], headingPlace = [0, 0, 1, 1];
  let spotSeen = "", scrolled = 0;
  let plainTitle = false, coarse = false, busy = false, turnFor = 0, fontsReady = false, current = null;

  const lerp = (a, b, t) => a + (b - a) * t;
  function multiply(a, b) {
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) out[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k];
    return out;
  }
  const lens = 27 * Math.PI / 180, distance = 6;
  const tall = 2 * distance * Math.tan(lens / 2);

  // How much of a full picture this one shows, from top to bottom.
  const zoom = () => screenHigh() / height;
  function camera() {
    const eye = [pointer.sx * .34, pointer.sy * .2, distance];
    const f = 1 / Math.tan(lens / 2) * zoom(), near = .4, far = 40;
    const project = new Float32Array([f / ratio, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0]);
    const long = Math.hypot(...eye), z = eye.map(n => n / long);
    const xl = Math.hypot(z[2], z[0]), x = [z[2] / xl, 0, -z[0] / xl];
    const y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
    const look = new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, 0, 0, -long, 1]);
    return {eye, view: multiply(project, look)};
  }

  /* The picture is a little taller than the window and rides along with the page, so what is on it can't lag behind the words.
     Every place is measured from the top of the picture. */
  const spare = 64;
  const origin = {x: 0, y: -spare};
  const boxOf = element => { const {left, right, top, bottom, width: w, height: h} = element.getBoundingClientRect(); return {left: left - origin.x, right: right - origin.x, top: top - origin.y, bottom: bottom - origin.y, width: w, height: h}; };
  /* In pocket the picture is only as big as the part of the page that has glass in it. The glass keeps the size it would have in a full picture. */
  const haze = document.createElement("canvas"), home = canvas.parentElement;
  haze.className = "haze"; haze.hidden = true; home.prepend(haze);
  let window_ = 0, spot = "";
  const screenHigh = () => pocket ? window_ || innerHeight : height;
  function settle(item) {
    let area, into = home;
    const wide = document.documentElement.clientWidth;
    window_ = haze.clientHeight || innerHeight;
    if (peeked !== null) {
      const [x, y, w, h] = menuPlace(), high = innerHeight;
      area = {fixed: true, left: Math.max(0, x - w * .85), top: Math.max(0, y - h * .8), right: Math.min(wide, x + w * .85), bottom: Math.min(high, y + h * .8)};
    } else {
      if (!item) return false;
      const box = item.element.getBoundingClientRect(), more = Math.max(24, box.height * (item.layout === "row" ? .2 : .32));
      if (item.layout === "flight" || item.layout === "stack") {
        into = item.element.parentElement;
        const base = into.getBoundingClientRect();
        area = item.layout === "flight" ? {left: 0, top: 0, right: base.width, bottom: base.height} :
          {left: 0, top: Math.max(0, box.top - base.top - more), right: base.width, bottom: Math.min(base.height, box.bottom - base.top + more)};
      } else area = {left: 0, top: Math.max(0, box.top + scrollY - more), right: wide, bottom: box.bottom + scrollY + more};
    }
    const w = Math.round(area.right - area.left), h = Math.round(area.bottom - area.top);
    const key = [area.fixed, Math.round(area.left), Math.round(area.top), w, h].join();
    if (canvas.parentElement !== into) { into.prepend(canvas); spot = ""; }
    if (key !== spot) {
      spot = key;
      Object.assign(canvas.style, {transform: "none", position: area.fixed ? "fixed" : "absolute", left: Math.round(area.left) + "px", top: Math.round(area.top) + "px", width: w + "px", height: h + "px"});
    }
    const now = canvas.getBoundingClientRect();
    origin.x = now.left; origin.y = now.top;
    return true;
  }
  // Where the closed stack stands beside the menu: its middle and its size.
  const menuPlace = () => innerWidth > innerHeight ? innerHeight < 480 ? [.82, .40, .22, .36] .map((v, at) => v * (at % 2 ? innerHeight : innerWidth)) : [.72, .40, .42, .56].map((v, at) => v * (at % 2 ? innerHeight : innerWidth)) :
    [.82, .36, .3, .3].map((v, at) => v * (at % 2 ? innerHeight : innerWidth));
  function follow(item) {
    if (pocket) return;
    ride(item);
  }
  let held = null;
  function ride(item) {
    // Parts that stay put while the page scrolls need a picture that stays put too.
    const stays = item && (item.layout === "flight" || item.layout === "stack") && getComputedStyle(item.element.parentElement).position === "sticky" &&
      Math.abs(item.element.parentElement.getBoundingClientRect().top) < 1;
    if (stays !== held) { held = stays; canvas.classList.toggle("held", Boolean(stays)); }
    canvas.style.transform = stays ? "none" : `translate3d(0, ${scrollY - spare}px, 0)`;
  }
  /* A page element becomes a place in the scene. */
  function placeOf(element) {
    const box = boxOf(element), scale = tall / screenHigh();
    return {x: (box.left + box.width / 2 - width / 2) * scale, y: (height / 2 - box.top - box.height / 2) * scale, w: box.width * scale, h: box.height * scale, box};
  }

  function pickScene() {
    let best = null, nearest = 1;
    const high = pocket ? innerHeight : height;
    for (const item of scenes) {
      const box = pocket ? item.element.getBoundingClientRect() : boxOf(item.element);
      if (!box.width || box.bottom < 0 || box.top > high) continue;
      const away = Math.abs(box.top + box.height / 2 - high / 2) / high;
      if (away < nearest) { nearest = away; best = item; }
    }
    return best;
  }

  const smooth = (a, b, t) => { const x = Math.min(1, Math.max(0, (t - a) / (b - a))); return x * x * (3 - 2 * x); };
  const blank = () => panes.map(() => ({x: 0, y: 0, z: -3, ry: 0, s: 1, fade: 0, burst: 0, lit: 0, show: 1}));

  // The day seen from its newest copy, with the older ones behind it.
  function dayLayout(at, item, time) {
    // A narrow screen keeps the older copies close, and lets a dropped copy fade before it reaches the side.
    const goal = blank(), s = Math.min(at.w / 1.72, at.h / 1.3), narrow = innerWidth < innerHeight, fan = narrow ? .07 : .27;
    for (let i = 0; i < 6; i++) {
      const back = time - (i + 1), g = goal[i];
      if (back >= -.001) Object.assign(g, {x: at.x - .03 * s + back * fan * s, y: at.y - .13 * s + back * (narrow ? .12 : .235) * s, z: -back * .85, ry: -.34, fade: Math.min(1, 1.25 - back * .13)});
      else Object.assign(g, {x: at.x + back * (narrow ? .3 : 1.5) * s, y: at.y + back * .25 * s, z: -back * (narrow ? .7 : 1.5), ry: -.34 + back * .5, fade: Math.max(0, 1 + back * (narrow ? 2.4 : 1.35))});
      g.s = s;
      g.show = Math.min(1, Math.max(.16, 1.1 - back * .8));
      g.burst = item.result(i + 1) === "F" && !(mended && i === 5) && Math.abs(back) < .5 ? .26 : 0;
    }
    if (mended) Object.assign(goal[6], {x: at.x - .26 * s, y: at.y - .23 * s, z: .24, ry: -.34, s: s * .62, fade: 1, lit: .8});
    return goal;
  }

  // All six copies side by side, in line with the columns below them.
  function rowLayout(at) {
    const goal = blank(), step = at.w / 6, s = Math.min(step * (width < 700 ? 1.45 : 1.22), at.h * .84);
    for (let i = 0; i < 6; i++) {
      const up = opened === i + 1 || focused === i + 1, x = at.x + (i - 2.5) * step;
      Object.assign(goal[i], {x, y: at.y + (up ? s * .07 : 0), ry: (up ? .42 : .9) - Math.atan2(x, distance), s: s * (up ? 1.08 : 1), z: up ? .25 : 0, fade: 1, lit: opened === i + 1 ? .8 : 0});
      // The hit throws the pieces out, then they settle into a hanging crack.
      goal[i].burst = Math.max(0, ...beams[i].map(beam => beam.result === "F" && beam.at > .5 ? .2 + (still.matches ? 0 : .3 * Math.exp(-(clock - beam.landed) * 3.2)) : 0));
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
    if (peeked !== null && pocket) {
      const [x, y, w, h] = menuPlace(), unit = tall / screenHigh();
      return stackLayout({x: (x - origin.x - width / 2) * unit, y: (height / 2 - y + origin.y) * unit, w: w * unit, h: h * unit});
    }
    if (peeked !== null) return stackLayout(ratio > 1 ? innerHeight < 480 ? {x: tall * ratio * .32, y: tall * .1, w: tall * ratio * .22, h: tall * .36} : {x: tall * ratio * .22, y: tall * .1, w: tall * ratio * .42, h: tall * .56} : {x: tall * ratio * .32, y: tall * .14, w: tall * ratio * .3, h: tall * .3});
    const at = placeOf(item.element);
    if (item.layout === "day") return dayLayout(at, item, shownHour);
    if (item.layout === "stack") return stackLayout(at);
    if (item.layout === "row") return rowLayout(at);
    // The flight follows the scroll position: back through the day, then round to the side.
    const {hour: time, turn} = item.flight(), from = dayLayout(at, item, time), unit = tall / screenHigh();
    if (!turn) return from;
    const to = rowLayout({x: 0, y: .04 * tall, w: width * unit * .93, h: .42 * tall});
    return from.map((goal, index) => {
      const t = smooth(0, 1, Math.min(1, Math.max(0, turn * 1.5 - (5 - index) * .1))), out = {};
      for (const key in goal) out[key] = lerp(goal[key], to[index][key], t);
      out.z += Math.sin(t * Math.PI) * -.5;
      return out;
    });
  }

  /* Levels of effort: how smooth the edges are, and the most dots drawn for each dot of the page.
     The page times its own frames, steps down within a second when they are late, and remembers what worked. */
  const full = [[4, 2], [4, 1.5], [2, 1.15], [2, .9], [0, .8], [0, .62]];
  // In pocket the second number is the most dots in the whole picture.
  const small = touch ? [[4, 9e5], [4, 6e5], [2, 4e5], [0, 2.4e5]] : [[4, 1.6e6], [4, 1.1e6], [2, 6e5], [0, 3e5]];
  let levels = pocket ? small : full;
  const speed = {times: [], tried: [], locked: false, calmFor: 0, climbs: 0, mean: 0};
  function setLevel(value) {
    level = Math.max(0, Math.min(levels.length - 1, value));
    speed.times = []; speed.calmFor = 0; headingKey = "";
    // Blurring what passes under the floating controls is costly while the whole scene moves.
    document.documentElement.classList.toggle("lite", pocket || level > 1);
    try { localStorage.setItem("iwy.pace", level + (pocket ? "p" : " ") + chip); } catch { /* Optional. */ }
  }
  let known = NaN;
  // What worked for one graphics chip says nothing about another, or about drawing without one.
  try { const kept = localStorage.getItem("iwy.pace") || ""; if (kept.slice(1) === (pocket ? "p" : " ") + chip) known = parseInt(kept, 10); } catch { /* Optional. */ }
  setLevel(known >= 0 ? known : pocket ? software ? 3 : 1 : 0);
  function judge(passed) {
    speed.times.push(passed);
    if (speed.times.length < 40) return;
    const sorted = speed.times.splice(0).sort((a, b) => a - b), mean = speed.mean = sorted.slice(4, 36).reduce((sum, value) => sum + value) / 32;
    if (speed.locked) return;
    if (mean > (software ? 48 : 20.5)) {
      speed.calmFor = 0;
      // A step up that did not hold is not tried again.
      if (speed.climbs) speed.climbs = 9;
      speed.tried.push([level, mean]);
      // Some browsers hold every page to 30 frames to save power. Drawing less cannot help there.
      const [first, now] = [speed.tried[0], speed.tried.at(-1)];
      if (speed.tried.length > 2 && now[0] > first[0] && now[1] > first[1] * .92) { speed.locked = true; setLevel(first[0]); }
      else if (level < levels.length - 1) setLevel(level + 1);
      else if (!pocket) goSmall();
    } else if (mean < 17.4 && level > 1 && speed.climbs < 3 && ++speed.calmFor > 9) { speed.climbs++; speed.tried = []; setLevel(level - 1); }
  }
  // A computer that can't keep up even with the smallest full picture gets the pocket one.
  function goSmall() {
    pocket = true; levels = small; speed.tried = []; speed.climbs = 9; width = 0; toned = 0;
    canvas.classList.remove("held");
    try { localStorage.setItem("iwy.look", "pocket"); } catch { /* Optional. */ }
    setLevel(2); dress();
  }
  function dress() {
    document.documentElement.classList.toggle("pocket", pocket);
    haze.hidden = !pocket;
    if (pocket) openHaze();
  }
  let device = null, samples = -1;
  if (window.ResizeObserver) try {
    new ResizeObserver(([entry]) => { const size = entry.devicePixelContentBoxSize?.[0]; device = size && [size.inlineSize, size.blockSize]; }).observe(canvas, {box: "device-pixel-content-box"});
  } catch { /* Older browsers round instead. */ }
  function resize() {
    // The canvas stops at the scrollbar, so its own size counts, not the window's.
    const wide = canvas.clientWidth, high = canvas.clientHeight, ask = devicePixelRatio || 1, [edges, limit] = levels[level];
    const most = pocket ? Math.min(2.25, Math.sqrt(limit / Math.max(1, wide * high))) : limit;
    const scale = Math.min(1, most / ask), full = device && Math.abs(device[0] - wide * ask) < 2 ? device : [Math.round(wide * ask), Math.round(high * ask)];
    const across = Math.max(1, Math.round(full[0] * scale)), down = Math.max(1, Math.round(full[1] * scale));
    if (wide === width && high === height && across === canvas.width && down === canvas.height && edges === samples) return;
    width = wide; height = high; ratio = width / height; density = across / width; samples = edges;
    document.documentElement.classList.toggle("soft", coarse = pocket || plainTitle || density < Math.min(ask, 1.12));
    allocate(across, down, edges);
  }
  function allocate(across, down, edges) {
    canvas.width = across; canvas.height = down;
    for (const [image, format, kind] of [[behind, gl.RGB8, gl.RGB], [sheets, gl.RGBA8, gl.RGBA], ...pocket ? [[whole_, gl.RGB8, gl.RGB]] : []]) {
      gl.bindTexture(gl.TEXTURE_2D, image);
      gl.texImage2D(gl.TEXTURE_2D, 0, format, across, down, 0, kind, gl.UNSIGNED_BYTE, null);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, flat);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, sheets, 0);
    if (pocket) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, wholeFrame);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, whole_, 0);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, smoothing);
    const samplesHere = Math.min(edges, gl.getParameter(gl.MAX_SAMPLES));
    for (const [buffer, format, place] of [[paintBuffer, gl.RGBA8, gl.COLOR_ATTACHMENT0], [depthBuffer, gl.DEPTH_COMPONENT16, gl.DEPTH_ATTACHMENT]]) {
      gl.bindRenderbuffer(gl.RENDERBUFFER, buffer);
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samplesHere, format, across, down);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, buffer);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    headingKey = "";
  }

  function drawHeading() {
    if (!heading || !fontsReady || coarse) return 0;
    const box = boxOf(heading);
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
      // Safari's canvas ignores the font's width. The page's own letters are right there, so use those instead.
      if ([...lines].some(line => Math.abs(g.measureText(line.textContent).width / line.getBoundingClientRect().width - 1) > .06)) {
        plainTitle = coarse = true;
        document.documentElement.classList.add("soft");
        return 0;
      }
      for (const line of lines) {
        const spot = boxOf(line), m = g.measureText("x");
        g.fillText(line.textContent, spot.left - left / density, spot.top - box.top + pad + (spot.height - m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2 + m.fontBoundingBoxAscent);
      }
      paint(words, c);
    }
    // Whole device pixels keep the letters sharp.
    const w = wordsSize[0] / canvas.width, h = wordsSize[1] / canvas.height;
    headingPlace = [left / canvas.width, 1 - top / canvas.height - h, w, h];
    return 1;
  }

  function ribbonBetween(view, a, b, wide, growing, fresh) {
    const put = p => { const v = [0, 1, 3].map(r => view[r] * p[0] + view[4 + r] * p[1] + view[8 + r] * p[2] + view[12 + r]); return [v[0] / v[2], v[1] / v[2]]; };
    wide *= zoom();
    const p = put(a), q = put(b), dx = (q[0] - p[0]) * ratio, dy = q[1] - p[1], long = Math.hypot(dx, dy) || 1;
    const ox = -dy / long * wide / ratio, oy = dx / long * wide, start = p[0] * ratio * 4, run = start + long * 4;
    gl.bindVertexArray(ribbon.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, ribbon.buffer);
    gl.uniform1f(programs.beam.at.head, growing ? run : 1e4);
    gl.uniform1f(programs.beam.at.born, fresh ? start : -1e4);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, new Float32Array([p[0] - ox, p[1] - oy, start, -1, q[0] - ox, q[1] - oy, run, -1, p[0] + ox, p[1] + oy, start, 1, q[0] + ox, q[1] + oy, run, 1]));
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  function flare(view, a, wide) {
    const v = [0, 1, 3].map(r => view[r] * a[0] + view[4 + r] * a[1] + view[8 + r] * a[2] + view[12 + r]);
    wide *= zoom();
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
      const wide = Math.max(.05, .15 * pane.s), age = Math.max(0, clock - (beam.landed ?? -99));
      if (!half) ribbonBetween(view, [from, y, z], [grown(from, pane.x, beam.at * 2), y, z], wide, beam.at < .5, index && beams[index - 1][lane].result !== "P");
      else {
        if (beam.result === "P" && beam.at > .5) ribbonBetween(view, [pane.x, y, z], [grown(pane.x, to, beam.at * 2 - 1), y, z], wide, beam.at < 1);
        if (beam.at > .5) {
          gl.uniform1f(use.at.round, 1);
          gl.uniform1f(use.at.age, still.matches ? 9 : age);
          gl.uniform1f(use.at.broke, beam.result === "F" ? 1 : 0);
          flare(view, [pane.x, y, z], (beam.result === "F" ? .62 : .3) * pane.s);
        }
      }
    }
    gl.disable(gl.BLEND);
  }

  function frame(now) {
    if (asleep) return;
    // Sixty pictures a second at most, and thirty while only the sky is moving. That keeps a laptop cool enough to stay fast.
    // Without a graphics chip it is half of that. The page still scrolls smoothly, because the picture rides along with it.
    const passed = now - last, active = !resting || pour < 1 || now - stirred < 1200;
    if (last && passed < (software ? active ? 28 : 90 : active ? pocket ? 14 : 11 : 30)) return requestAnimationFrame(frame);
    // Judge speed once the page has settled, and try the better level again if things calm down.
    started ||= now;
    if (last && active && busy && now - started > 700 && passed < 400) judge(passed);
    busy = active;
    last = now;
    const gap = Math.min(.05, (now - drawn) / 1000 || .016);
    drawn = now;
    clock += gap;
    const calm = still.matches, soft = rate => calm ? 1 : 1 - Math.exp(-gap * rate);
    pointer.sx = lerp(pointer.sx, calm || touch ? 0 : pointer.x, soft(3.5));
    pointer.sy = lerp(pointer.sy, calm || touch ? 0 : pointer.y, soft(3.5));
    shownHour = lerp(shownHour, hour, soft(7));
    const next = pickScene();
    const jumped = next && next !== current;
    current = next || current;
    const shown = pocket ? settle(next) : true, moved = pocket && (jumped || spotSeen !== spot);
    spotSeen = spot;
    if (shown) resize();
    // The picture is somewhere else now, so the sheets start there instead of flying across.
    if (moved) for (const pane of panes) { pane.away = true; if (jumped) pane.fade = 0; }
    const light = peeked ?? mood ?? shownHour, low = Math.min(skies.length, Math.floor(light)), mix = light - low;
    const aim = mix ? skies[low - 1].map((value, index) => lerp(value, skies[low][index], mix)) : skies[low - 1];
    if (light !== toned) document.documentElement.style.backgroundColor = `rgb(${[3, 4, 5].map(at => Math.round((aim[at] * .5 + aim[at + 3] * .5) * 255)).join()})`;
    if (light !== toned && (light > 6 || toned > 6 || Math.abs(light - toned) > 1.2)) {
      // A new chapter pours over the old one from the side you are coming from.
      before = pour > .5 ? after : before;
      pour = calm ? 1 : 0;
      from = peeked === null && scrollY < seenScroll ? -1 : 1;
    }
    toned = light;
    after = aim;
    // The menu's words change colour at once, so its sky has to be quick too.
    pour = Math.min(1, pour + gap / (peeked === null ? 1.15 : .4));
    rush = lerp(rush, Math.max(-1, Math.min(1, (scrollY - seenScroll) / height * 6)), soft(9));
    seenScroll = scrollY;
    drift += gap * (1 + Math.abs(rush) * 9);
    loose = lerp(loose, light === skies.length ? 0 : 1, soft(4));
    clear = lerp(clear, peeked === null ? 1 : 0, soft(9));
    sky = sky.map((value, index) => lerp(value, aim[index], soft(3.2)));
    if (!calm && !pocket) blow(gap);

    if (next?.layout === "row") for (const pair of beams) for (const beam of pair) {
      if (!beam.result) continue;
      if (beam.wait > 0) { beam.wait -= calm ? 9 : gap; continue; }
      const before = beam.at;
      beam.at = calm ? 1 : Math.min(1, beam.at + gap * 4.2);
      if (before <= .5 && beam.at > .5) { beam.landed = clock; stage.onland?.(beam.result); }
    }
    resting = !beams.some(pair => pair.some(beam => beam.result && beam.at < 1));
    // Painting a screen takes a moment, so a change to several is spread over several frames.
    let painted = 0;
    const drawnOnce = panes[5].key;
    targets(next).forEach((goal, index) => {
      const pane = panes[index];
      if (["x", "y", "z", "s", "fade", "ry", "burst"].some(key => Math.abs(pane[key] - goal[key]) > .004)) resting = false;
      const quick = pane.away ? 1 : soft(jumped && pane.fade < .05 ? 99 : 11);
      pane.away = false;
      for (const key of ["x", "y", "z", "s"]) pane[key] = lerp(pane[key], goal[key], next?.layout !== "flight" && pane.scroll !== scrollY && key === "y" ? 1 : quick);
      pane.scroll = scrollY;
      pane.ry = lerp(pane.ry, goal.ry, soft(8));
      pane.fade = lerp(pane.fade, goal.fade, soft(next ? 7 : 16));
      pane.show = lerp(pane.show, goal.show, soft(9));
      pane.lit = lerp(pane.lit, goal.lit, soft(8));
      // Glass breaks fast and heals slowly.
      pane.burst = lerp(pane.burst, goal.burst, soft(goal.burst > pane.burst ? 13 : 3.4));
      if (!goal.burst && pane.burst < .006) pane.burst = 0;
      if (goal.burst > .1 && !pane.cracked) { pane.cracked = true; if (next && next.layout !== "row") stage.onland?.("F"); }
      if (!goal.burst) pane.cracked = false;
      const position = Math.min(6, index + 1), result = next?.result?.(position) || "P", key = [next?.day?.() || "monday", index === 5 && mended ? "P" : result, fontsReady].join();
      if (index < 6 && next && pane.key !== key && (painted++ < 1 || !drawnOnce)) { pane.key = key; const [d, r] = key.split(","); paint(pane.screen, screenFor(position, d, r)); }
    });
    if (pocket) {
      drawHaze(now);
      // At rest the glass only sways a little, so it can wait while the page moves.
      if (shown && (moved || !resting || next?.layout === "flight" || peeked !== null || now - scrolled > 160)) draw(next);
    } else {
      follow(next);
      draw(next);
      drawLenses(gap);
    }
    requestAnimationFrame(frame);
    stage.pace = {level, mean: speed.mean, chip, locked: speed.locked};
  }

  // Move the air on by one step.
  function blow(gap) {
    if (!canFlow) return;
    const [old, next] = airs, use = programs.flow;
    gl.bindFramebuffer(gl.FRAMEBUFFER, next.frame);
    gl.viewport(0, 0, next.wide, next.high);
    gl.useProgram(use.program);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, old.image);
    gl.uniform1i(use.at.flow, 0);
    gl.uniform4fv(use.at.stir, stir);
    gl.uniform2fv(use.at.was, was);
    was = [stir[0], stir[1]];
    gl.uniform3fv(use.at.press, press);
    gl.uniform1f(use.at.ratio, ratio);
    gl.uniform1f(use.at.gap, gap);
    gl.uniform1f(use.at.rush, rush * gap * 1.6);
    gl.bindVertexArray(screenQuad.vao);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    airs = [next, old];
    stir[2] *= .5; stir[3] *= .5; press[2] = 0;
  }

  function paintAir(painting, wide, time) {
    const use = programs.sky;
    gl.activeTexture(gl.TEXTURE0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, painting.frame);
    gl.viewport(0, 0, painting.wide, painting.high);
    gl.useProgram(use.program);
    gl.bindTexture(gl.TEXTURE_2D, airs[0].image);
    gl.uniform1i(use.at.flow, 0);
    gl.uniform1fv(use.at.before, before);
    gl.uniform1fv(use.at.after, after);
    gl.uniform1f(use.at.ratio, wide);
    gl.uniform1f(use.at.time, time);
    gl.uniform1f(use.at.pour, pour);
    gl.uniform1f(use.at.from, from);
    gl.bindVertexArray(screenQuad.vao);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  // The part of the painted sky that one picture covers.
  function lookThrough(painting, part, ink, time) {
    const use = programs.back;
    gl.useProgram(use.program);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, painting.image);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, words);
    gl.uniform1i(use.at.air, 0);
    gl.uniform1i(use.at.words, 1);
    gl.uniform4fv(use.at.look, part);
    gl.uniform4fv(use.at.place, headingPlace);
    gl.uniform1f(use.at.ink, ink);
    gl.uniform1f(use.at.time, time);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /* The sky has a small canvas of its own that never moves. The glass keeps a copy, because it bends what is behind it. */
  const hazes = [[320, 180], [180, 320]].map(([wide, high]) => target(wide, high, gl.RGBA8, gl.UNSIGNED_BYTE));
  let air = hazes[0], hazed = 0, hazeGl = null, hazeUse = null;
  function openHaze() {
    if (hazeGl) return;
    hazeGl = haze.getContext("webgl2", {antialias: false, depth: false, alpha: false});
    if (!hazeGl) return;
    hazeUse = make(...skyShader, hazeGl);
    hazeGl.useProgram(hazeUse.program);
    hazeGl.bindBuffer(hazeGl.ARRAY_BUFFER, hazeGl.createBuffer());
    hazeGl.bufferData(hazeGl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), hazeGl.STATIC_DRAW);
    hazeGl.enableVertexAttribArray(0);
    hazeGl.vertexAttribPointer(0, 2, hazeGl.FLOAT, false, 0, 0);
    // Still air: a single dot that pushes nothing.
    hazeGl.bindTexture(hazeGl.TEXTURE_2D, hazeGl.createTexture());
    hazeGl.texImage2D(hazeGl.TEXTURE_2D, 0, hazeGl.RGBA, 1, 1, 0, hazeGl.RGBA, hazeGl.UNSIGNED_BYTE, new Uint8Array([0, 0, 0, 255]));
    hazeGl.texParameteri(hazeGl.TEXTURE_2D, hazeGl.TEXTURE_MIN_FILTER, hazeGl.NEAREST);
  }
  function drawHaze(now) {
    // A change of mood needs more pictures than a slow drift.
    if (now - hazed < (pour < 1 ? software ? 60 : 30 : still.matches ? 400 : software ? 220 : touch ? 90 : 60)) return;
    hazed = now;
    const wide = haze.clientWidth || innerWidth, high = haze.clientHeight || innerHeight, time = still.matches ? 20 : clock;
    air = hazes[wide < high ? 1 : 0];
    paintAir(air, wide / high, time);
    if (!hazeUse) return;
    if (haze.width !== air.wide || haze.height !== air.high) { haze.width = air.wide; haze.height = air.high; hazeGl.viewport(0, 0, air.wide, air.high); }
    const at = hazeUse.at;
    hazeGl.uniform1fv(at.before, before); hazeGl.uniform1fv(at.after, after);
    for (const [name, value] of [["ratio", wide / high], ["time", time], ["pour", pour], ["from", from]]) hazeGl.uniform1f(at[name], value);
    hazeGl.drawArrays(hazeGl.TRIANGLE_STRIP, 0, 4);
  }
  // What the glass can bend, then an empty canvas for the glass itself.
  function drawBase() {
    const wide = haze.clientWidth || innerWidth, high = haze.clientHeight || innerHeight;
    gl.bindVertexArray(screenQuad.vao);
    gl.bindFramebuffer(gl.FRAMEBUFFER, wholeFrame);
    gl.viewport(0, 0, canvas.width, canvas.height);
    lookThrough(air, [origin.x / wide, 1 - (origin.y + height) / high, width / wide, height / high], 0, clock);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
  }

  function drawSky() {
    const time = still.matches ? 20 : clock;
    gl.activeTexture(gl.TEXTURE0);
    const ink = drawHeading() * clear, place = headingPlace;
    const painting = paintings[ratio < 1 ? 1 : 0];
    if (level < 2 || pour < 1 || (turnFor ^= 1)) paintAir(painting, ratio, time);

    gl.bindVertexArray(screenQuad.vao);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, canvas.width, canvas.height);
    let use = programs.back;
    lookThrough(painting, [0, 0, 1, 1], ink, time);

    if (!fontsReady) { gl.activeTexture(gl.TEXTURE0); return; }
    use = programs.bits;
    gl.useProgram(use.program);
    gl.uniform1i(use.at.words, 1);
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, airs[0].image);
    gl.uniform1i(use.at.flow, 2);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, signs);
    gl.uniform1i(use.at.signs, 0);
    gl.uniform1f(use.at.drift, drift);
    gl.uniform1f(use.at.ratio, ratio);
    gl.uniform1f(use.at.unit, density);
    gl.uniform1f(use.at.hide, ink);
    // Loose values stay out of a real case, where they could be read as results.
    gl.uniform1f(use.at.power, (width < 700 ? .7 : 1) * loose);
    gl.uniform4fv(use.at.place, place);
    gl.uniform2f(use.at.pixels, canvas.width, canvas.height);
    gl.uniform3f(use.at.light, lerp(sky[11], 1, .3), lerp(sky[12], 1, .3), lerp(sky[13], 1, .3));
    gl.uniform3f(use.at.ink, sky[14], sky[15], sky[16]);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(bits.vao);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, width < 700 ? 28 : level > 2 ? 50 : level ? 80 : 120);
    gl.disable(gl.BLEND);
  }

  function draw(item) {
    const {eye, view} = camera();
    if (pocket) drawBase(); else drawSky();
    const row = item?.layout === "row" && peeked === null, step = row ? item.step || placeOf(item.element).w / 6 : 1;
    const across = panes[3].ry > .3 && item?.layout !== "stack" && peeked === null;
    const order = [...panes].filter(pane => pane.fade > .01).sort((a, b) => across ? a.x - b.x : a.z - b.z);
    const together = row ? order.filter(pane => pane.index < 6) : [];
    const beamsOf = half => { if (row) for (const place of places()) { gl.bindFramebuffer(gl.FRAMEBUFFER, place); for (const pane of together) drawBeam(view, pane.index, half, step, pane.fade); } };
    beamsOf(false);
    // Sheets in a row barely overlap, so they share one copy of the picture. Stacked ones each bend the sheets behind them.
    if (together.length) drawSheets(together, view, eye, across);
    for (const pane of order) if (!together.includes(pane)) drawSheets([pane], view, eye, across);
    beamsOf(true);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  function drawSheets(list, view, eye, across) {
    const part = list.map(pane => reach(view, pane)).reduce((a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);
    const wide = part[2] - part[0], high = part[3] - part[1];
    if (wide < 1 || high < 1) return;
    capture(part);
    gl.bindFramebuffer(gl.FRAMEBUFFER, smoothing);
    gl.enable(gl.SCISSOR_TEST);
    gl.scissor(part[0], part[1], wide, high);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    let use = programs.glass;
    gl.useProgram(use.program);
    gl.uniformMatrix4fv(use.at.view, false, view);
    gl.uniform2f(use.at.hit, hit[0], hit[1]);
    gl.uniform2f(use.at.pixels, canvas.width, canvas.height);
    gl.uniform3fv(use.at.eye, eye);
    gl.uniform3f(use.at.light, sky[11], sky[12], sky[13]);
    gl.uniform3f(use.at.high, lerp(sky[0], 1, .35), lerp(sky[1], 1, .35), lerp(sky[2], 1, .35));
    gl.uniform1f(use.at.time, still.matches ? 0 : clock);
    gl.uniform1i(use.at.behind, 0);
    gl.uniform1i(use.at.screen, 1);
    gl.uniform1f(use.at.alone, pocket ? 1 : 0);
    gl.bindVertexArray(glass.vao);
    for (const pane of list) {
      const {index} = pane, c = Math.cos(pane.ry), s = Math.sin(pane.ry), k = pane.s;
      gl.uniformMatrix4fv(use.at.model, false, new Float32Array([c * k, 0, -s * k, 0, 0, k, 0, 0, s * k, 0, c * k, 0, pane.x, pane.y + (still.matches ? 0 : Math.sin(clock * .7 + index) * .008), pane.z, 1]));
      gl.uniform1f(use.at.burst, pane.burst);
      gl.uniform2f(use.at.size, index === 6 ? (across ? .62 : 1.18) : 1.248, index === 6 ? (across ? 1.1 : .82) : .78);
      gl.uniform1f(use.at.fade, Math.min(1, pane.fade));
      gl.uniform1f(use.at.lit, pane.lit);
      gl.uniform1f(use.at.show, pane.show);
      gl.uniform1f(use.at.plain, index === 6 ? 1 : 0);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, pane.screen);
      gl.activeTexture(gl.TEXTURE0);
      gl.drawArrays(gl.TRIANGLES, 0, pane.burst > .001 ? glass.count : whole);
    }
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.SCISSOR_TEST);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, smoothing);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, flat);
    gl.blitFramebuffer(...part, ...part, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    use = programs.lay;
    gl.useProgram(use.program);
    gl.uniform4f(use.at.part, part[0] / canvas.width, part[1] / canvas.height, part[2] / canvas.width, part[3] / canvas.height);
    gl.uniform1i(use.at.sheets, 0);
    gl.bindTexture(gl.TEXTURE_2D, sheets);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(screenQuad.vao);
    for (const place of places()) { gl.bindFramebuffer(gl.FRAMEBUFFER, place); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); }
    gl.disable(gl.BLEND);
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
        gl.uniform1f(use.at.time, clock);
        gl.uniform1i(use.at.behind, 0);
      }
      gl.uniform4f(use.at.box, (box.left + box.width / 2) * density, canvas.height - (box.top + box.height / 2) * density, box.width / 2 * density, box.height / 2 * density);
      gl.uniform1f(use.at.corner, Math.min(corner, box.height / 2, box.width / 2) * density);
      const melt = state.drop > .5;
      gl.uniform1f(use.at.fill, state.fill);
      gl.uniform1f(use.at.tilt, state.tilt || 0);
      gl.uniform1f(use.at.stirred, state.stirred || 0);
      gl.uniform1f(use.at.extra, melt ? 90 * density : 0);
      gl.uniform3f(use.at.drop, (drop.x - box.left - box.width / 2) * density, (box.top + box.height / 2 - drop.y) * density, melt ? state.drop * density : 0);
      gl.uniform1f(use.at.hover, state.hover);
      gl.uniform1f(use.at.zoom, state.zoom || 0);
      gl.uniform1f(use.at.age, state.pressed === undefined ? 9 : clock - state.pressed);
      gl.uniform2f(use.at.press, (state.px || 0) * density, canvas.height - (state.py || 0) * density);
      gl.uniform3fv(use.at.tone, tone);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    };
    const quick = still.matches ? 1 : 1 - Math.exp(-gap * 11);
    drop.x = lerp(drop.x, drop.tx, quick); drop.y = lerp(drop.y, drop.ty, quick);
    // The nearest control pulls a drop of glass out towards the pointer.
    let nearest = null, reach = 78;
    const seen = [];
    for (const item of lenses) {
      const box = boxOf(item);
      if (!box.width || box.bottom < 0 || box.top > height || box.right < 0 || box.left > width) continue;
      seen.push([item, box]);
      if (!drop.on || still.matches || item.id === "menu-lens" || item.id === "tour") continue;
      const away = Math.hypot(Math.max(box.left - drop.tx, 0, drop.tx - box.right), Math.max(box.top - drop.ty, 0, drop.ty - box.bottom));
      if (away < reach) { reach = away; nearest = item; }
    }
    // Copy what is under each control before any of them is drawn.
    const under = (box, more) => capture([box.left - more, height - box.bottom - more, box.right + more, height - box.top + more].map((value, at) => Math.round(Math.min(at % 2 ? canvas.height : canvas.width, Math.max(0, value * density)))));
    for (const [, box] of seen) under(box, 46);
    if (loupe.size > .5) under({left: loupe.x - loupe.size, right: loupe.x + loupe.size, top: loupe.y - loupe.size, bottom: loupe.y + loupe.size}, 46);
    for (const [item, box] of seen) {
      let state = lensState.get(item);
      const over = item.matches(mouse.matches ? ":hover, :focus-visible" : ":focus-visible") && !item.disabled, full = item.matches('.primary, .right, [aria-pressed="true"]:not(.sound), :has(> input:checked)');
      if (!state) lensState.set(item, state = {fill: full ? 1 : 0, hover: 0, drop: 0, tilt: 0, lean: 0, stirred: 0});
      const pours = item.matches(".secondary, .answer, .choice, .menu-close"), goal = full || over && pours ? 1 : 0;
      if (Math.abs(goal - state.fill) > .02) state.stirred = Math.max(state.stirred, .9);
      state.fill = still.matches ? goal : state.fill + Math.sign(goal - state.fill) * Math.min(Math.abs(goal - state.fill), gap * (goal ? 3.6 : 2.8));
      if (over && !state.hover && full) state.stirred = 1.6;
      state.hover = over ? Math.max(.01, lerp(state.hover, 1, soft)) : state.hover < .01 ? 0 : lerp(state.hover, 0, soft);
      if (over) { state.lean += drop.speed * .00016; state.stirred = Math.max(state.stirred, Math.min(1.8, Math.abs(drop.speed) * .04)); }
      // The liquid swings back like a weight on a spring.
      state.lean += (-state.tilt * 60 - state.lean * 3.2) * gap;
      state.tilt = still.matches ? 0 : Math.max(-.3, Math.min(.3, state.tilt + state.lean * gap * 9));
      state.stirred = Math.max(0, lerp(state.stirred, 0, 1 - Math.exp(-gap * 1.5)) - gap * .02);
      state.drop = lerp(state.drop, item === nearest ? 13 + 5 * (1 - reach / 78) : 0, 1 - Math.exp(-gap * 9));
      put(box, Number(item.dataset.lens) || 12, state, day ? [.086, .035, .02] : [1, .973, .945]);
    }
    drop.speed *= .8;
    if (loupe.on || loupe.size > .5) {
      loupe.size = lerp(loupe.size, loupe.on ? 58 : 0, soft);
      loupe.x = lerp(loupe.x, loupe.tx, still.matches ? 1 : 1 - Math.exp(-gap * 16)); loupe.y = lerp(loupe.y, loupe.ty, still.matches ? 1 : 1 - Math.exp(-gap * 16));
      put({left: loupe.x - loupe.size, top: loupe.y - loupe.size, width: loupe.size * 2, height: loupe.size * 2}, 999, {fill: 0, hover: .4, zoom: .3}, [1, 1, 1]);
    }
    gl.disable(gl.BLEND);
  }
  const drop = {on: false, x: 0, y: 0, tx: 0, ty: 0, speed: 0};
  const loupe = {on: false, size: 0, x: 0, y: 0, tx: 0, ty: 0};
  addEventListener("pointerdown", event => {
    const item = event.target.closest?.(lensKinds);
    const state = item && lensState.get(item);
    if (state) Object.assign(state, {pressed: clock, px: event.clientX, py: event.clientY + spare});
  }, {passive: true});

  function wake() {
    const sleep = document.hidden;
    if (sleep === asleep) return;
    asleep = sleep;
    last = 0;
    if (!asleep) requestAnimationFrame(frame);
  }

  addEventListener("pointermove", event => {
    const mouse = event.pointerType === "mouse", high = event.clientY + spare, dx = event.clientX - drop.tx, dy = high - drop.ty;
    if (!drop.on) { drop.x = event.clientX; drop.y = high; was = [event.clientX / width, 1 - high / height]; }
    else {
      stir = [event.clientX / width, 1 - high / height, Math.max(-.25, Math.min(.25, stir[2] + dx / width * 3.2)), Math.max(-.25, Math.min(.25, stir[3] - dy / height * 2.4))];
      if (event.buttons && !event.target.closest?.("input, button, textarea")) press = [stir[0], stir[1], .12];
      drop.speed += dx;
    }
    Object.assign(drop, {tx: event.clientX, ty: high, on: mouse});
  }, {passive: true});
  addEventListener("pointerdown", event => { press = [event.clientX / width, 1 - (event.clientY + spare) / height, .9]; }, {passive: true});
  document.documentElement.addEventListener("pointerleave", () => { drop.on = false; });
  addEventListener("pointermove", event => { pointer.x = event.clientX / (width || 1) * 2 - 1; pointer.y = 1 - (event.clientY + spare) / (height || 1) * 2; }, {passive: true});
  for (const name of ["pointermove", "pointerdown", "scroll", "keydown", "input"]) addEventListener(name, () => { stirred = performance.now(); }, {passive: true, capture: true});
  addEventListener("scroll", () => { scrolled = performance.now(); }, {passive: true});
  document.addEventListener("visibilitychange", wake);
  canvas.addEventListener("webglcontextlost", () => { asleep = true; canvas.hidden = haze.hidden = true; document.documentElement.classList.remove("glass", "soft", "pocket"); });
  document.documentElement.classList.add("glass");
  dress();
  heading = document.querySelector("[data-glass]");
  Promise.all(["800 extra-condensed 60px Archivo", "600 30px Archivo"].map(font => document.fonts.load(font))).catch(() => {}).then(() => {
    fontsReady = true; headingKey = "";
    const c = document.createElement("canvas"), g = c.getContext("2d");
    // The first eight came yesterday, the last eight came today.
    c.width = c.height = 1024;
    g.font = "600 58px ui-monospace, Consolas, monospace"; g.textAlign = "center"; g.textBaseline = "middle";
    ['"1042"', '"rate"', "83.2", '"INR"', "{ }", '"1042"', '"currency"', "41.60", "1042", '"price"', "83.2", "null", "{ }", "1042", '"A12"', "10.5"].forEach((sign, at) => {
      g.save(); g.translate(at % 4 * 256 + 128, Math.floor(at / 4) * 256 + 128);
      const wide = g.measureText(sign).width; if (wide > 236) g.scale(236 / wide, 236 / wide);
      g.fillText(sign, 0, 0); g.restore();
    });
    paint(signs, c);
  });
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
    /* A chapter's mood, or null while the hour of the day decides. */
    mood(value) { mood = value; },
    loupe(on, x, y) { y += spare; if (on && loupe.size < 1) { loupe.x = x; loupe.y = y; } loupe.on = on; if (on) { loupe.tx = x; loupe.ty = y; } },
    /* A picture of the glass as it stands, ready for words. */
    photo(target, slot) {
      const out = target.canvas, was_ = pocket, size = [width, height, ratio, density];
      if (was_) {
        // The saved picture shows the whole scene, so it needs a full canvas for a moment.
        pocket = false; width = out.width; height = out.height; ratio = width / height; density = 1;
        allocate(width, height, 4);
      }
      const cut = Math.min(canvas.width / out.width, canvas.height / out.height), high = tall * cut * out.height / canvas.height;
      const wide = high * out.width / out.height * .92, kept = panes.map(pane => ({...pane})), title = heading;
      for (const pair of beams) for (const beam of pair) if (beam.result && beam.at < 1) Object.assign(beam, {at: 1, wait: 0, landed: clock - 9});
      rowLayout({x: 0, y: high * .16, w: wide, h: high * .56}).forEach((goal, index) => Object.assign(panes[index], goal));
      // A picture taken just after a jump shows the finished sky and the finished screens.
      const flowing = pour, shownBy = scenes.find(item => item.element === slot) || pickScene() || current;
      for (let index = 0; index < 6; index++) {
        const day = shownBy?.day?.() || "monday", result = index === 5 && mended ? "P" : shownBy?.result?.(index + 1) || "P", key = [day, result, fontsReady].join();
        // The beams may have gone, because their part of the page is off the screen. A broken copy stays broken.
        panes[index].burst = result === "F" ? Math.max(.2, panes[index].burst) : 0;
        if (panes[index].key !== key) { kept[index].key = panes[index].key = key; paint(panes[index].screen, screenFor(index + 1, day, result)); }
      }
      heading = null; pour = 1; turnFor = 0;
      draw({layout: "row", step: wide / 6});
      heading = title; pour = flowing;
      target.drawImage(canvas, (canvas.width - cut * out.width) / 2, (canvas.height - cut * out.height) / 2, cut * out.width, cut * out.height, 0, 0, out.width, out.height);
      kept.forEach((pane, index) => Object.assign(panes[index], pane));
      if (was_) { pocket = true; [width, height, ratio, density] = size; width = 0; }
      return true;
    }
  };
})();
