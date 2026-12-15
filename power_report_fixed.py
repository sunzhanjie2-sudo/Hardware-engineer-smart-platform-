"""Bind report figures to the approved composition and the engineering evidence that draws them."""
import json
from tempfile import NamedTemporaryFile
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageOps, PngImagePlugin

from product_engine import read


def signature(payload):
    return sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


class FixedFigures:
    def __init__(self,contract,data,paths):
        self.profile=contract["figure_profile"]
        self.data=data
        self.paths=paths
        self.models={}
        self.generated={}

    def reference(self,name):
        if name not in self.paths:raise ValueError("图式引用未登记证据　"+str(name))
        return self.paths[name]

    def model(self,section):
        if section in self.models:return self.models[section]
        key=self.data.get("figure_inputs",{}).get(section)
        if not key:return None
        model=read(self.reference(key))
        if model.get("board_sha256")!=self.data["board_sha256"] or not model.get("case"):
            raise ValueError("图式输入的工况或 PCB 摘要不符　"+key)
        refs=[key,*model.get("sources",[])]
        if not model.get("sources"):raise ValueError("须给出图式原始证据 "+key)
        fields={"layout":("copper","parts","loops"),"heat":("copper","parts","field")}.get(section,())
        refs.extend(model[k] for k in fields)
        for name in refs:self.reference(name)
        self.models[section]=(model,list(dict.fromkeys(refs)))
        return self.models[section]

    def raw(self,section,slot,chart):
        cases=self.data.get("plots",{}).get(section)
        model=self.model(section)
        if not cases and not model: return None
        if cases:
            refs=list(dict.fromkeys(c["evidence"] for c in cases.values()))
        else:
            _,refs=model
        hashes={name:self.data["evidence"][name]["sha256"] for name in refs}
        # Paths can relocate in a native run. Only revision, evidence content and numeric inputs bind the plot.
        token=signature([self.profile["id"],slot,self.data["revision"],self.data["board_sha256"],hashes,cases])
        return token,refs

    def origin(self,section,slot):
        item=self.raw(section,slot,None)
        if item:return item[0]
        archived=self.profile["archived_figures"].get(self.data["board_sha256"],{})
        return archived.get("slots",{}).get(slot)

    def image(self,section,slot,chart=None):
        spec=self.data["sections"].get(section,{}).get("figures",{}).get(slot)
        ref=self.raw(section,slot,chart)
        expected=self.profile["slots"][slot]["size"]
        if spec:
            name=spec["evidence"];raw=self.reference(name).read_bytes()
            archive=self.profile["archived_figures"].get(self.data["board_sha256"],{})
            historic=(self.data["template_version"] in ("1.0","1.1") and not ref and
                      archive.get("revision")==self.data["revision"] and archive.get("slots",{}).get(slot)==sha256(raw).hexdigest())
            with Image.open(BytesIO(raw)) as im:
                if not historic:
                    if not ref or im.format!="PNG" or list(im.size)!=expected or im.info.get("hwflow-figure")!=ref[0]:
                        raise ValueError("图 "+slot+" 与 r08 固定图式或同版数据不符。请填写 figure_inputs / plots 并用平台绘图。")
                    if im.info.get("hwflow-pixels")!=sha256(im.convert("RGB").tobytes()).hexdigest():
                        raise ValueError("图 "+slot+" 像素与平台绘图记录不符。")
                if section=="heat" and self.model(section) and spec.get("coordinates")!=self.model(section)[0].get("coordinates"):
                    raise ValueError("热图缓存的坐标与图式输入不符。")
                size=im.size
                if historic and list(size)!=expected:
                    stream=BytesIO()
                    normalized=ImageOps.pad(im.convert("RGB"),tuple(expected),color="white")
                    meta=PngImagePlugin.PngInfo()
                    meta.add_text("hwflow-figure",sha256(raw).hexdigest())
                    meta.add_text("hwflow-pixels",sha256(normalized.tobytes()).hexdigest())
                    normalized.save(stream,"PNG",pnginfo=meta)
                    raw=stream.getvalue();size=tuple(expected)
                else:im.load()
            return raw,size,spec.get("coordinates",""),spec["case"],spec["caption"],spec["source"]+" · "+name
        if not ref:return None
        if slot not in self.generated:
            from power_report_r08 import STYLE,board_loops,paths_diagram,rc_context,sized,startup,steps,thermal
            with rc_context(STYLE):
                if section in ("electrical","step"):
                    cases=self.data["plots"][section]
                    if section=="electrical" and "command_V" in cases["low"]:
                        from power_report_digital import startup_dc
                        image=startup_dc(cases)
                    else:
                        image=startup(cases) if section=="electrical" else steps(cases,chart[2])
                    images={slot:image}
                else:
                    m,_=self.model(section)
                    def file(field):return self.reference(m[field])
                    def bound(field):
                        item=read(file(field))
                        if item.get("board_sha256")!=self.data["board_sha256"]:raise ValueError("铜层、封装或回路摘要与报告图板不符　"+m[field])
                        return item
                    if section=="design":images={slot:paths_diagram(m)}
                    elif section=="layout":images={slot:board_loops(m,bound("copper"),bound("parts"),bound("loops"))}
                    else:
                        pair=thermal(m,bound("copper"),bound("parts"),file("field"))
                        images=dict(zip(("8-1a","8-1b"),pair))
                for key,img in images.items():
                    normalized=sized(img,self.profile["slots"][key]["size"])
                    info=PngImagePlugin.PngInfo()
                    info.add_text("hwflow-figure",self.raw(section,key,chart)[0])
                    info.add_text("hwflow-pixels",sha256(normalized.tobytes()).hexdigest())
                    stream=BytesIO();normalized.save(stream,"PNG",pnginfo=info)
                    self.generated[key]=stream.getvalue()
        if chart:
            case="低线与高线"; coordinates=""
            if section=="electrical" and "command_V" in self.data["plots"][section]["low"]:
                case="控制器上电就绪，J2 初始无电压"
        else:
            model,_=self.model(section);case=model["case"];coordinates=model.get("coordinates","")
        description=self.profile["slots"][slot]["composition"]
        return self.generated[slot],tuple(expected),coordinates,case,description,"、".join(ref[1])

    def freeze(self,root):
        """Register canonical PNGs for byte-identical offline replay on another Windows installation."""
        from power_report_digital import draw
        root=Path(root)
        for section,slots in (("design",["3-1"]),("layout",["4-1"]),("electrical",["5-1"]),("step",["7-1"]),("heat",["8-1a","8-1b"])):
            plots=self.data.get("plots",{}).get(section)
            chart=draw(section,plots) if plots else None
            for slot in slots:
                if slot in self.data["sections"][section].get("figures",{}):
                    self.image(section,slot,chart)
                    continue
                if not (record:=self.image(section,slot,chart)):continue
                raw,_,coords,case,caption,source=record
                digest=sha256(raw).hexdigest()
                relative=f"图表/r08图式/{slot}-{digest[:12]}.png";file=root/relative
                file.parent.mkdir(parents=True,exist_ok=True)
                if not file.exists():
                    with NamedTemporaryFile(dir=file.parent,delete=False) as tmp:
                        temp=Path(tmp.name)
                    try:
                        temp.write_bytes(raw)
                        temp.replace(file)
                    finally:temp.unlink(missing_ok=True)
                elif sha256(file.read_bytes()).hexdigest()!=digest:raise ValueError("冻结图文件与内容摘要冲突　"+relative)
                key="固定图 "+slot
                self.data["evidence"][key]={"path":relative,"sha256":digest}
                self.paths[key]=file
                self.data["sections"][section].setdefault("figures",{})[slot]=dict(evidence=key,case=case,caption=caption,source=source,coordinates=coords)


def freeze_input(guide,source,target):
    from power_report_data import evidence_paths,validate_shape
    from power_workflow import save_text
    source=Path(source).resolve();target=Path(target).resolve()
    if target.parent!=source.parent or source==target or target.suffix.lower()!=".json":
        raise ValueError("图式冻结输出须为输入同目录下的另一个 JSON 文件。")
    data=read(source)
    validate_shape(guide,data)
    paths=evidence_paths(source.parent,data)
    if target in paths.values():raise ValueError("图式冻结输出与工程证据同名。")
    FixedFigures(guide["report_format"],data,paths).freeze(source.parent)
    save_text(target,json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    return target
