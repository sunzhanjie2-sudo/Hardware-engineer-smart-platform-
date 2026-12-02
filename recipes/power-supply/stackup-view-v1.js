(() => {
  "use strict";
  const dataTag = document.currentScript.previousElementSibling;
  const data = JSON.parse(dataTag.textContent);
  const host = dataTag.previousElementSibling;
  if (!window.Path2D || !host.attachShadow) return;
  const root = host.attachShadow({mode: "open"});
  root.innerHTML = '<style>:host{display:block;color:#193736;font:15px/1.5 system-ui,"Microsoft YaHei",sans-serif}' +
    '.view{border:1px solid #c4d5d4;border-radius:8px;overflow:hidden;background:#f6f9f8}' +
    'canvas{display:block;width:100%;height:clamp(285px,43vw,440px);touch-action:none;cursor:grab;background:#f4f8f7}' +
    'canvas:active{cursor:grabbing}.controls{display:flex;align-items:center;flex-wrap:wrap;gap:8px 16px;padding:10px 14px;background:#fff;border-top:1px solid #d3dfde}' +
    'label{display:inline-flex;align-items:center;gap:.45em}button,select{font:inherit;color:#174d49;background:white;border:1px solid #92aaa8;border-radius:4px;padding:4px 8px}' +
    'button{cursor:pointer}input{accent-color:#026f65}input[type=range]{width:clamp(65px,16vw,145px)}output{min-width:3ch;font-variant-numeric:tabular-nums}' +
    'canvas:focus-visible,button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #00766a;outline-offset:-2px}' +
    '.hint{margin:5px 0 0;font-size:.88em;color:#486360}@media print{.controls,.hint{display:none}canvas{height:82mm}}</style>' +
    '<div class="view"><canvas tabindex="0" aria-label="PCB 层叠三维视图，方向键旋转，加减键缩放"></canvas>' +
    '<div class="controls"><label>层间展开<input class="gap" type="range" min="0" max="100" value="74"><output>74%</output></label>' +
    '<label>显示层<select aria-label="显示层"><option value="-1">全部结构层</option></select></label>' +
    '<label><input class="core" type="checkbox" checked>显示介质</label>' +
    '<button class="close" type="button">合板</button><span><button class="out" type="button" aria-label="缩小">−</button> ' +
    '<button class="in" type="button" aria-label="放大">＋</button></span><button class="reset" type="button">复位</button></div></div>' +
    '<p class="hint">拖动旋转，滚轮缩放。选择单层可查看铜形和钻孔。</p>';
  const canvas = root.querySelector("canvas"), ctx = canvas.getContext("2d");
  if (!ctx) return;
  const gap = root.querySelector(".gap"), core = root.querySelector(".core"), select = root.querySelector("select");
  const rows = data.layers.filter(layer => layer.kind !== "surface");
  const paths = data.paths.map(d => new Path2D(d));
  const outline = new Path2D();
  for (const ring of data.outline) {
    ring.forEach(([x,y],i) => i ? outline.lineTo(x,y) : outline.moveTo(x,y));
    outline.closePath();
  }
  for (const [index,row] of rows.entries()) select.add(new Option(row.name, String(index)));
  let yaw, elevation, zoom, pointer, lastX, lastY, pending = false;
  const [bw,bh] = data.size_mm;
  const limit = (n,min,max) => Math.max(min,Math.min(max,n));
  const request = () => { if (!pending) {pending = true; requestAnimationFrame(draw);} };
  function reset() {
    yaw = -.39; elevation = .53; zoom = 1; select.value = "-1"; gap.value = "74"; core.checked = true;
    request();
  }
  function draw() {
    pending = false;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const dpr = Math.min(window.devicePixelRatio || 1,2);
    const pixels = [Math.round(w*dpr), Math.round(h*dpr)];
    if (canvas.width !== pixels[0] || canvas.height !== pixels[1]) [canvas.width,canvas.height] = pixels;
    ctx.setTransform(dpr,0,0,dpr,0,0); ctx.clearRect(0,0,w,h);
    const c = Math.cos(yaw), s = Math.sin(yaw), se = Math.sin(elevation), ce = Math.cos(elevation);
    const separate = Number(gap.value)/100, only = Number(select.value);
    root.querySelector("output").value = gap.value + "%";
    const extra = Math.max(bw,bh)*.84*separate / Math.max(1,rows.length-1);
    const stack = rows.reduce((sum,row) => sum + (row.thickness_mm || 0),0) + (rows.length-1)*extra;
    const projectedW = Math.abs(c)*bw + Math.abs(s)*bh;
    const projectedH = (Math.abs(s)*bw + Math.abs(c)*bh)*Math.abs(se) + (only < 0 ? stack*ce : 0);
    const margin = w < 480 ? 48 : 94;
    const scale = Math.min((w-margin-32)/projectedW,(h-38)/Math.max(projectedH,1))*zoom;
    const cx = (w-margin)/2+8, cy = h/2;
    function point(x,y,z) {
      x -= bw/2; y -= bh/2;
      return [cx+(x*c-y*s)*scale,cy+((x*s+y*c)*se-z*ce)*scale];
    }
    function face(z,path,fill) {
      const [x,y] = point(0,0,z);
      ctx.setTransform(dpr*scale*c,dpr*scale*s*se,-dpr*scale*s,dpr*scale*c*se,dpr*x,dpr*y);
      ctx.fillStyle=fill; ctx.fill(path,"evenodd");
      ctx.setTransform(dpr,0,0,dpr,0,0);
    }
    let depth = stack/2;
    const faces = rows.map((layer,index) => {
      const t = layer.thickness_mm || 0, z = only < 0 ? depth-t/2 : 0;
      depth -= t+extra;
      return {layer,index,z,t};
    }).filter(p => only >= 0 ? p.index === only : (core.checked || p.layer.kind === "copper"));
    if (elevation >= 0) faces.reverse();
    const labels = [];
    for (const {layer,index,z,t} of faces) {
      const isCopper = layer.kind === "copper";
      const top = z+Math.sign(se)*t/2, bottom=z-Math.sign(se)*t/2;
      if (!isCopper && t) {
        face(bottom,paths[layer.shape],"#91aaa0");
        ctx.fillStyle = "#76978b";
        for (const ring of data.outline) {
          ctx.beginPath();
          ring.forEach(([x,y],i) => {const a=point(x,y,top); i ? ctx.lineTo(...a) : ctx.moveTo(...a);});
          ctx.closePath();
          for(let i=ring.length-1;i>=0;i--) {
            const a=point(ring[i][0],ring[i][1],bottom); i===ring.length-1 ? ctx.moveTo(...a) : ctx.lineTo(...a);
          }
          ctx.closePath(); ctx.fill("evenodd");
        }
      }
      const copperColors=["#a95726","#97582b","#b26529","#92532d"];
      face(top,paths[layer.shape],isCopper ? copperColors[rows.slice(0,index).filter(x => x.kind==="copper").length % 4] :
          (layer.type==="core" ? "#abc6b6" : "#d3dfc9"));
      if (isCopper) {
        const [x,y]=point(0,0,top);
        ctx.setTransform(dpr*scale*c,dpr*scale*s*se,-dpr*scale*s,dpr*scale*c*se,dpr*x,dpr*y);
        ctx.strokeStyle="#798c8799"; ctx.lineWidth=.65/scale;ctx.stroke(outline);ctx.setTransform(dpr,0,0,dpr,0,0);
        const anchor = [[0,0],[bw,0],[bw,bh],[0,bh]].map(([xx,yy])=>point(xx,yy,top)).sort((a,b)=>b[0]-a[0])[0];
        labels.push({name:layer.name, x:anchor[0], y:anchor[1]});
      }
    }
    if (only >= 0 || (separate > .15 && labels.length <= 10)) {
      labels.sort((a,b)=>a.y-b.y);
      let last = 6;
      labels.forEach((label,i)=>{
        const y=limit(Math.max(last+14,label.y),12,h-9-(labels.length-i-1)*14); last=y;
        const x=w-margin+8;
        ctx.strokeStyle="#57726b";ctx.lineWidth=.8;ctx.beginPath();ctx.moveTo(label.x+1,label.y);
        ctx.lineTo(x-4,y);ctx.stroke();ctx.font="12px system-ui";ctx.fillStyle="#344e47";ctx.fillText(label.name,x,y+4);
      });
    }
  }
  gap.addEventListener("input",request);core.addEventListener("change",request);
  select.addEventListener("change",()=>{core.disabled=select.value!=="-1";request();});
  root.querySelector(".close").onclick=()=>{gap.value="0";select.value="-1";core.disabled=false;core.checked=true;request();};
  root.querySelector(".reset").onclick=()=>{core.disabled=false;reset();};
  root.querySelector(".in").onclick=()=>{zoom=limit(zoom*1.25,.55,4);request();};
  root.querySelector(".out").onclick=()=>{zoom=limit(zoom/1.25,.55,4);request();};
  canvas.onpointerdown=e=>{if(pointer!==undefined)return;pointer=e.pointerId;lastX=e.clientX;lastY=e.clientY;canvas.setPointerCapture(pointer);};
  canvas.onpointermove=e=>{if(pointer!==e.pointerId)return;yaw+=(e.clientX-lastX)*.012;
    elevation=limit(elevation+(e.clientY-lastY)*.009,-1.54,1.54);lastX=e.clientX;lastY=e.clientY;request();};
  canvas.onlostpointercapture=()=>{pointer=undefined;};
  canvas.addEventListener("wheel",e=>{e.preventDefault();zoom=limit(zoom*Math.exp(-e.deltaY*.0012),.55,4);request();},{passive:false});
  canvas.onkeydown=e=>{
    if (e.key==="ArrowLeft") yaw-=.12; else if(e.key==="ArrowRight") yaw+=.12;
    else if(e.key==="ArrowUp") elevation=limit(elevation+.1,-1.54,1.54);
    else if(e.key==="ArrowDown") elevation=limit(elevation-.1,-1.54,1.54);
    else if(e.key==="+" || e.key==="=") zoom=limit(zoom*1.15,.55,4);
    else if(e.key==="-") zoom=limit(zoom/1.15,.55,4);else return;
    e.preventDefault();request();
  };
  new ResizeObserver(request).observe(canvas); window.addEventListener("beforeprint",draw);reset();
})();
