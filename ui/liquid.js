"use strict";
// Sesli sohbetteki 3B sıvı küre (WebGL2). Açılamazsa ready false kalır, 2B küre görünmeye devam eder.
window.miraLiquid = (() => {
  const VS = `#version 300 es
in vec2 q;out vec2 u;void main(){u=q;gl_Position=vec4(q,0,1);}`;
  const FS = `#version 300 es
precision highp float;in vec2 u;out vec4 o;uniform float t,lv,amp,rot;
float h1(vec3 p){p=fract(p*.3183099+.1);p*=17.;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float ns(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(h1(i),h1(i+vec3(1,0,0)),f.x),mix(h1(i+vec3(0,1,0)),h1(i+vec3(1,1,0)),f.x),f.y),mix(mix(h1(i+vec3(0,0,1)),h1(i+vec3(1,0,1)),f.x),mix(h1(i+vec3(0,1,1)),h1(i+vec3(1,1,1)),f.x),f.y),f.z);}
float fbm(vec3 p){return .5*ns(p)+.25*ns(p*2.03)+.125*ns(p*4.1)+.0625*ns(p*8.2);}
mat2 r2(float a){return mat2(cos(a),-sin(a),sin(a),cos(a));}
float map(vec3 p){vec3 d=normalize(p);d.xz*=r2(rot);
 float w=sin(3.1*d.x+t*1.7)*sin(2.7*d.y-t*1.3)*sin(2.9*d.z+t*1.1);
 w+=.22*sin(4.3*d.x-t*2.1+2.*d.y)*sin(3.9*d.y+t*1.9)*sin(4.1*d.z-t*1.6);
 w+=lv*.22*sin(6.*d.y+t*8.)*sin(5.*d.x-t*6.);
 return length(p)-(1.+amp*w);}
vec3 env(vec3 r){r.xy*=r2(.5);float a=smoothstep(.55,.75,r.y)*smoothstep(.75,.2,abs(r.x));float b=smoothstep(.06,.0,abs(r.x+.55))*smoothstep(-.7,.4,r.y);float d=smoothstep(-.3,-1.,r.y);
 return vec3(1.,.93,1.)*a*2.6+vec3(.75,.7,1.)*b*2.2+vec3(.9,.25,.75)*d*.9+vec3(.10,.06,.24)*(.5+.5*r.y);}
void main(){vec2 d=u*2.;float L=length(d),edge=smoothstep(1.95,1.15,L);
 vec3 col=mix(vec3(.45,.25,1.),vec3(.85,.4,1.),exp(-L*1.2));float al=(.55+.5*lv)*exp(-L*1.5)*edge;
 if(L<1.75){vec3 ro=vec3(d,3.),rd=vec3(0,0,-1);float s=0.,hit=0.,md=9.;
  for(int i=0;i<56;i++){float k=map(ro+rd*s);md=min(md,k);if(k<.002){hit=1.;break;}s+=k*.62;if(s>5.)break;}
  if(hit>.5){vec3 P=ro+rd*s;vec2 e=vec2(.004,0);float k=map(P);vec3 N=normalize(vec3(map(P+e.xyy),map(P+e.yxy),map(P+e.yyx))-k);
   float f=pow(1.-max(0.,N.z),2.6);vec3 q=P*1.15;q.xz*=r2(rot*.6);float a=fbm(q+vec3(0,t*.22,0)),b=fbm(q*1.6+a*2.4-vec3(t*.18));
   vec3 base=mix(vec3(.05,.03,.50),vec3(.30,.035,.55),smoothstep(.28,.56,a+.18*N.x));base=mix(base,vec3(.95,.20,.72),smoothstep(.36,.64,b+.22*N.y));
   float dif=.45+.55*max(0.,dot(N,normalize(vec3(-.4,.8,.6))));
   vec3 c=(base*dif*.85+base*lv*.45+env(reflect(rd,N))*(.07+.55*f)+f*mix(vec3(.22,.16,1.1),vec3(1.1,.25,.8),.5+.5*N.x)*.8)*.95;
   c=(c*(2.51*c+.03))/(c*(2.43*c+.59)+.14);c=pow(clamp(c,0.,1.),vec3(.488));col=mix(c,c*c*(3.-2.*c),.75);al=1.;}
  else{float h=exp(-md*26.);col=mix(col,vec3(.93,.62,1.),h);al=max(al,h*.9);}}
 o=vec4(col*al,al);}`;
  const cv = document.getElementById("orb3d"), MAX = 640;
  let g = null, loc = {}, ready = false, phase = 0;

  function build() {
    g = cv.getContext("webgl2", { alpha: true, antialias: false, failIfMajorPerformanceCaveat: true });
    if (!g) return;
    const p = g.createProgram();
    for (const [type, src] of [[g.VERTEX_SHADER, VS], [g.FRAGMENT_SHADER, FS]]) {
      const s = g.createShader(type); g.shaderSource(s, src); g.compileShader(s); g.attachShader(p, s);
    }
    g.bindAttribLocation(p, 0, "q"); g.linkProgram(p);
    if (!g.getProgramParameter(p, g.LINK_STATUS)) return console.warn("3B küre açılamadı:", g.getProgramInfoLog(p));
    g.useProgram(p);
    g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer());
    g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW);
    g.enableVertexAttribArray(0); g.vertexAttribPointer(0, 2, g.FLOAT, false, 0, 0);
    for (const n of ["t", "lv", "amp", "rot"]) loc[n] = g.getUniformLocation(p, n);
    ready = true;
  }
  cv.addEventListener("webglcontextlost", e => { e.preventDefault(); ready = false; cv.style.opacity = 0; });
  cv.addEventListener("webglcontextrestored", build);
  setTimeout(build, 800);

  // (cx, cy) merkez, r yarıçap (px), a görünürlük 0-1, flow akış hızı, wob dalgalanma, level ses düzeyi
  function draw(cx, cy, r, a, dt, flow, wob, level) {
    if (!ready || a <= 0) { if (cv.style.opacity !== "0") cv.style.opacity = 0; return; }
    const size = r * 4, px = Math.min(MAX, Math.round(size * (devicePixelRatio || 1) / 32) * 32);
    if (cv.width !== px) { cv.width = cv.height = px; }
    cv.style.width = cv.style.height = size + "px";
    cv.style.transform = `translate(${cx - size / 2}px, ${cy - size / 2}px)`;
    cv.style.opacity = a;
    phase += dt * (.55 + .45 * flow);
    g.viewport(0, 0, px, px);
    g.uniform1f(loc.t, phase); g.uniform1f(loc.rot, phase * .5);
    g.uniform1f(loc.lv, level); g.uniform1f(loc.amp, .06 + .04 * wob + .07 * level);
    g.drawArrays(g.TRIANGLES, 0, 3);
  }
  return { draw, get ready() { return ready; } };
})();
