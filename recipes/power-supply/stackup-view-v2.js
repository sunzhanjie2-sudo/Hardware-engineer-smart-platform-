(() => {
  "use strict";
  const dataTag = document.currentScript.previousElementSibling;
  const data = JSON.parse(dataTag.textContent);
  const host = dataTag.previousElementSibling;
  if (!window.Path2D || !host.attachShadow) return;
  const root = host.attachShadow({mode:"open"});
  root.innerHTML = '<style>:host{display:block;color:#193736;font:15px/1.5 system-ui,"Microsoft YaHei",sans-serif}' +
    '.view{border:1px solid #c4d5d4;border-radius:8px;overflow:hidden;background:#f6f9f8}' +
    'canvas{display:block;width:100%;height:clamp(268px,42vw,440px);touch-action:none;cursor:grab;background:linear-gradient(#f7fafb,#e7f0f2)}' +
    'canvas:active{cursor:grabbing}.controls,.read{display:flex;align-items:center;flex-wrap:wrap;gap:8px 13px;padding:10px 12px;background:#fff;border-top:1px solid #d3dfde}' +
    '.read{flex-wrap:nowrap;background:#f4f8f8;padding:7px 12px;color:#335151;font-size:13px;min-height:2.3em}' +
    '.read span{overflow-wrap:anywhere}.read select{max-width:9.5em;min-width:6.3em}.read b{color:#07645f}' +
    'label{display:inline-flex;align-items:center;gap:.38em}button,select{font:inherit;color:#174d49;background:white;border:1px solid #92aaa8;border-radius:4px;padding:4px 7px}' +
    'button,select,input{cursor:pointer}input{accent-color:#026f65}input[type=range]{width:clamp(61px,12vw,125px)}output{min-width:3ch;font-variant-numeric:tabular-nums}' +
    'canvas:focus-visible,button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #00766a;outline-offset:-2px}' +
    '.controls span{display:inline-flex;gap:5px}label:has(input:disabled),select:disabled{opacity:.54}label.pop{font-weight:600;color:#06655f}' +
    '.hint{margin:5px 0 0;font-size:.88em;color:#486360}@media(max-width:520px){.controls,.read{padding:8px;gap:7px 10px}.controls{font-size:13px}.read{font-size:12px}}' +
    '@media print{.controls,.hint{display:none}canvas{height:82mm}}</style>' +
    '<div class="view"><canvas tabindex="0" aria-label="PCB 器件与层叠三维视图，方向键旋转，加减键缩放"></canvas>' +
    '<div class="read"><select aria-label="定位器件"><option value="0">定位器件</option></select><span></span></div>' +
    '<div class="controls"><label class="pop"><input class="parts" type="checkbox" checked>显示器件</label>' +
    '<label>层间展开<input class="gap" type="range" min="0" max="100" value="0"><output>0%</output></label>' +
    '<label>显示层<select aria-label="显示层"><option value="-1">全部结构层</option></select></label>' +
    '<label><input class="core" type="checkbox" checked>显示介质</label>' +
    '<span><button class="close" type="button">合板</button><button class="out" type="button" aria-label="缩小">−</button>' +
    '<button class="in" type="button" aria-label="放大">＋</button><button class="reset" type="button">复位</button></span></div></div>' +
    '<p class="hint">拖动旋转，滚轮缩放。点选器件查看位号和型号，切换单层时自动隐藏器件。</p>';
  const $ = s=>root.querySelector(s);
  const canvas = $("canvas"), ctx = canvas.getContext("2d");
  if (!ctx) return;
  const gap = $(".gap"), core = $(".core"), select = $(".controls select"), parts=$(".parts"), find=$(".read select");
  const rows = data.layers.filter(layer=>layer.kind!=="surface");
  const paths = data.paths.map(d=>new Path2D(d)), outline = new Path2D();
  for (const ring of data.outline) {
    ring.forEach(([x,y],i)=>i ? outline.lineTo(x,y) : outline.moveTo(x,y));
    outline.closePath();
  }
  for (const [index,row] of rows.entries()) select.add(new Option(row.name, String(index)));
  const pieces=data.assembly.pieces.slice().sort((a,b)=>a.ref.localeCompare(b.ref,"en",{numeric:true}));
  const linked=pieces.filter(p=>p.source==="kicad").length;
  const legend=linked+" 个 KiCad 模型  ·  "+(pieces.length-linked)+" 个封装示意"+
    (data.assembly.unresolved.length?"  ·  "+data.assembly.unresolved.length+" 个缺模型":"");
  const limit=(n,min,max)=>Math.max(min,Math.min(max,n));
  const [bw,bh]=data.size_mm;
  const source=p=>p.source==="kicad"?"KiCad 模型":"封装示意";
  let yaw,elevation,zoom,pointer,lastX,lastY,dragged,selected=0,show=true,pending=false,pick,pixes,buffer,back,depthBuffer;
  let hi=-1e6, lo=1e6, left=0, right=bw, north=0, south=bh, wantParts=true;
  for(const [index,p] of pieces.entries()){
    find.add(new Option(p.ref,String(index+1)));
    const bytes=Uint8Array.from(atob(p.mesh),ch=>ch.charCodeAt(0));
    const view=new DataView(bytes.buffer);
    p.count=bytes.length/18;
    p.v=new Float32Array(9*p.count);
    p.screen=new Float32Array(7*p.count);
    const bounds=[Infinity,Infinity,Infinity,-Infinity,-Infinity,-Infinity];
    for(let i=0,j=0;i<bytes.length;i+=18,j+=9){
      for(let k=0;k<3;k++){
        const x=view.getFloat32(i+k*4,true);
        p.v[j+k]=x; p.v[j+3+k]=view.getInt8(i+12+k)/127; p.v[j+6+k]=bytes[i+15+k];
        bounds[k]=Math.min(bounds[k],x); bounds[k+3]=Math.max(bounds[k+3],x);
      }
    }
    p.bounds=bounds;
    left=Math.min(left,bounds[0]); north=Math.min(north,bounds[1]);
    right=Math.max(right,bounds[3]); south=Math.max(south,bounds[4]);
    if(p.side==="F")hi=Math.max(hi,bounds[5]);else lo=Math.min(lo,bounds[2]);
  }
  const request=()=>{if(!pending){pending=true;requestAnimationFrame(draw);}};
  function describe(id){
    const p=pieces[id-1], t=$(".read span");
    t.textContent=!show?(select.value==="-1"?"已隐藏器件，保留层叠和钻孔。":"单层查看，返回全部结构层可显示器件。"):
      p?p.ref+"  ·  "+p.value+"  ·  "+source(p):legend;
    t.title=show&&p?p.footprint:"";
  }
  function refresh(){
    const single=select.value!=="-1";
    core.disabled=gap.disabled=parts.disabled=single;
    parts.checked=show=!single&&wantParts;
    find.disabled=!show;
    find.value=String(show?selected:0);
    describe(selected);
    request();
  }
  function reset(){
    yaw=-.31; elevation=.69; zoom=1; selected=0; select.value="-1"; gap.value="0";
    core.checked=wantParts=true; refresh();
  }

  // CPU depth buffer, also works in WebViews with GPU acceleration disabled.
  // Each sample keeps the foremost triangle, its component ID and its board-relative depth.
  // The board is painted between the far and near samples, so legs emerge on the reverse.
  const layer=document.createElement("canvas"), raster=layer.getContext("2d");
  function renderParts(c,s,se,ce,stack,x0,y0,k,W,H){
    const size=W*H;
    if(layer.width!==W || layer.height!==H || !buffer){
      layer.width=W; layer.height=H;
      buffer=raster.createImageData(W,H); back=raster.createImageData(W,H);
      depthBuffer=new Float32Array(size); pick=new Int32Array(size);
    }
    depthBuffer.fill(-Infinity);pick.fill(0);
    const out=buffer.data,rear=back.data;
    out.fill(0);rear.fill(0);
    const flip=se>=0?1:-1;
    const lx=-.49,ly=.39,lz=.78*flip;
    const L=Math.hypot(lx,ly+ce,lz+se),hx=lx/L,hy=(ly+ce)/L,hz=(lz+se)/L;
    for(let ix=0;ix<pieces.length;ix++){
      const p=pieces[ix],v=p.v,t=p.screen;
      const side=p.side==="F"?1:-1, base=side*stack/2;
      const lit=selected===ix+1;
      for(let j=0,a=0;j<v.length;j+=9,a+=7){
        const X=v[j]-bw/2,Y=v[j+1]-bh/2,Z=v[j+2]+base, B=X*s+Y*c;
        t[a]=x0+(X*c-Y*s)*k;
        t[a+1]=y0+(B*se-Z*ce)*k;
        t[a+2]=B*ce+Z*se; t[a+3]=Z*flip;
        const nx=v[j+3]*c-v[j+4]*s, ny=v[j+3]*s+v[j+4]*c, nz=v[j+5];
        const diffuse=Math.max(0,nx*lx+ny*ly+nz*lz);
        const strength=.62+.47*diffuse+.065*nz*flip+.06*Math.max(0,ny*ce+nz*se);
        const spec=45*Math.pow(Math.max(0,nx*hx+ny*hy+nz*hz),27);
        const ambient=.83+.17*limit(v[j+2]*side/2,0,1);
        for(let d=0;d<3;d++){
          let val=(v[j+6+d]*strength+spec+3*d)*ambient;
          if(lit)val=val*.53+[246,174,45][d]*.47;
          t[a+4+d]=val;
        }
      }
      for(let q=0;q<t.length;q+=21){
        const ax=t[q],ay=t[q+1],bx=t[q+7],by=t[q+8],cx=t[q+14],cy=t[q+15];
        const xa=bx-ax,xb=cx-ax,ya=by-ay,yb=cy-ay,det=xa*yb-xb*ya;
        if(Math.abs(det)<.0001)continue;
        const minX=Math.max(0,Math.ceil(Math.min(ax,bx,cx)-.5)),maxX=Math.min(W-1,Math.floor(Math.max(ax,bx,cx)-.5));
        const minY=Math.max(0,Math.ceil(Math.min(ay,by,cy)-.5)),maxY=Math.min(H-1,Math.floor(Math.max(ay,by,cy)-.5));
        if(minX>maxX || minY>maxY)continue;
        const du=yb/det,dv=-ya/det;
        for(let y=minY;y<=maxY;y++){
          let u=(minX+.5-ax)*du-(y+.5-ay)*xb/det,vv=(minX+.5-ax)*dv+(y+.5-ay)*xa/det;
          for(let x=minX,i=y*W+x;x<=maxX;x++,i++,u+=du,vv+=dv){
            if(u<-.000001||vv<-.000001||u+vv>1.000001)continue;
            const r=1-u-vv,dist=t[q+2]*r+t[q+9]*u+t[q+16]*vv;
            if(dist<=depthBuffer[i])continue;
            depthBuffer[i]=dist;
            const visible=t[q+3]*r+t[q+10]*u+t[q+17]*vv>=stack/2-.03;
            const pix=visible?out:rear;
            pick[i]=visible?ix+1:-ix-1;
            const a=i*4;
            (visible?rear:out)[a+3]=0;
            pix[a]=t[q+4]*r+t[q+11]*u+t[q+18]*vv;
            pix[a+1]=t[q+5]*r+t[q+12]*u+t[q+19]*vv;
            pix[a+2]=t[q+6]*r+t[q+13]*u+t[q+20]*vv;
            pix[a+3]=255;
          }
        }
      }
    }
    pixes=W;
  }
  function draw() {
    pending=false;
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if(!w||!h)return;
    const dpr=Math.min(pointer===undefined?Math.max(1.6,window.devicePixelRatio||1):1,2,Math.sqrt(3200000/(w*h)));
    const W=Math.round(w*dpr),H=Math.round(h*dpr);
    if(canvas.width!==W||canvas.height!==H){canvas.width=W;canvas.height=H;}
    ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
    const c=Math.cos(yaw),s=Math.sin(yaw),se=Math.sin(elevation),ce=Math.cos(elevation);
    const separate=Number(gap.value)/100,only=Number(select.value);
    $("output").value=gap.value+"%";
    const extra=Math.max(bw,bh)*.84*separate/Math.max(1,rows.length-1);
    const stack=rows.reduce((sum,row)=>sum+(row.thickness_mm||0),0)+(rows.length-1)*extra;
    const big=show?Math.max(0,hi):0,small=show?Math.min(0,lo):0;
    const width=show?right-left:bw,height=show?south-north:bh;
    const projectedW=Math.abs(c)*width+Math.abs(s)*height;
    const projectedH=(Math.abs(s)*width+Math.abs(c)*height)*Math.abs(se)+(only<0?(stack+big-small)*ce:0);
    const margin=only>=0||separate>.15?(w<480?56:80):0;
    const scale=Math.min((w-margin-28)/projectedW,(h-38)/Math.max(projectedH,1))*zoom;
    let cx=(w-margin)/2,cy=h/2+(big+small)*ce*scale/2;
    if(show){
      const x=(left+right-bw)/2,y=(north+south-bh)/2;
      cx-=(x*c-y*s)*scale;cy-=(x*s+y*c)*se*scale;
    }
    function compose(im){
      raster.putImageData(im,0,0);
      ctx.setTransform(1,0,0,1,0,0);
      ctx.drawImage(layer,0,0);
      ctx.setTransform(dpr,0,0,dpr,0,0);
    }
    if(show){
      renderParts(c,s,se,ce,stack,cx*dpr,cy*dpr,scale*dpr,W,H);
      compose(back);
    }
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
    if(show){
      // Soft contact at the footprint, clipped to the corresponding board face.
      if(core.checked&&Math.abs(se)>.06&&separate<.08){
        const z=Math.sign(se)*stack/2,at=point(0,0,z);
        ctx.save();
        ctx.setTransform(dpr*scale*c,dpr*scale*s*se,-dpr*scale*s,dpr*scale*c*se,dpr*at[0],dpr*at[1]);
        ctx.clip(outline,"evenodd");
        for(const p of pieces){
          if((p.side==="F")!==(se>0))continue;
          const [x,y,,x2,y2]=p.bounds;
          ctx.save();ctx.translate((x+x2)/2+.38,(y+y2)/2+.28);
          ctx.scale((x2-x)*.75+.55,(y2-y)*.75+.55);
          const grad=ctx.createRadialGradient(0,0,0,0,0,1);
          grad.addColorStop(0,"rgba(6,31,33,.45)");grad.addColorStop(.6,"rgba(6,31,33,.24)");grad.addColorStop(1,"rgba(6,31,33,0)");
          ctx.fillStyle=grad;ctx.fillRect(-1,-1,2,2);
          ctx.restore();
        }
        ctx.restore();
      }
      compose(buffer);
      if(selected){
        const p=pieces[selected-1],b=p.bounds;
        const [x,y]=point((b[0]+b[3])/2,(b[1]+b[4])/2,(p.side==="F"?stack/2+b[5]:-stack/2+b[2]));
        ctx.save();ctx.font="bold 13px system-ui";ctx.textAlign="center";
        const length=Math.min(w-20,ctx.measureText(p.ref).width+18);
        const tx=limit(x+23,length/2+7,w-length/2-7),ty=limit(y-38,15,h-14);
        ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(tx,ty);ctx.strokeStyle="#11655a";ctx.lineWidth=1.4;ctx.stroke();
        ctx.beginPath();ctx.arc(x,y,3.4,0,Math.PI*2);ctx.fillStyle="#ffc761";ctx.fill();ctx.stroke();
        ctx.fillStyle="#104e4a";ctx.fillRect(tx-length/2,ty-11,length,22);
        ctx.fillStyle="white";ctx.fillText(p.ref,tx,ty+4,length-6);
        ctx.restore();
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
  select.onchange=refresh;
  parts.onchange=()=>{wantParts=parts.checked;refresh();};
  find.onchange=()=>{selected=Number(find.value);refresh();};
  $(".close").onclick=()=>{gap.value="0";select.value="-1";core.checked=true;refresh();};
  $(".reset").onclick=reset;
  $(".in").onclick=()=>{zoom=limit(zoom*1.25,.55,4);request();};
  $(".out").onclick=()=>{zoom=limit(zoom/1.25,.55,4);request();};
  function hit(e){
    if(!show||!pick)return 0;
    const box=canvas.getBoundingClientRect();
    const x=Math.floor((e.clientX-box.left)*canvas.width/box.width);
    const y=Math.floor((e.clientY-box.top)*canvas.height/box.height);
    return Math.max(0,pick[y*pixes+x]||0);
  }
  canvas.onpointerdown=e=>{
    if(pointer!==undefined)return;
    pointer=e.pointerId;lastX=e.clientX;lastY=e.clientY;dragged=false;canvas.setPointerCapture(pointer);
  };
  canvas.onpointermove=e=>{
    if(pointer===undefined){if(!selected)describe(hit(e));return;}
    if(pointer!==e.pointerId)return;
    const dx=e.clientX-lastX,dy=e.clientY-lastY;
    if(!dragged&&Math.abs(dx)+Math.abs(dy)<3)return;
    dragged=true;
    yaw+=dx*.012;elevation=limit(elevation+dy*.009,-1.54,1.54);
    lastX=e.clientX;lastY=e.clientY;request();
  };
  canvas.onpointerleave=()=>describe(selected);
  canvas.onpointerup=e=>{
    if(e.pointerId!==pointer||dragged)return;
    const n=hit(e);selected=selected===n?0:n;refresh();
  };
  canvas.onlostpointercapture=()=>{pointer=undefined;request();};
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
