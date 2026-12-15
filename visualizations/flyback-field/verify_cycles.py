"""Check electrical sign conventions, waveform provenance and all bundled operating points."""
import json
import numpy as np

from engine_bridge import HERE,file_stamp,load_project,project_files,read_json


def verify():
    page=(HERE/"反激能量场.html").read_text(encoding="utf8")
    data=json.loads(page.split('<script id="film-data" type="application/json">',1)[1].split("</script>",1)[0])
    count=0
    modes=set()
    for key,entry in data["projects"].items():
        archive,_=project_files(key)
        spec,source=load_project(str(archive),file_stamp(archive))
        frozen=read_json(archive)
        matrix=np.array(frozen["cases"][0]["result"]["op"]["coupled_model"]["L"])
        for c in entry["cases"]:
            count+=1
            modes.add(c["mode"])
            t=np.array(c["t"]);s={k:np.array(v) for k,v in c["series"].items()}
            assert np.all(np.diff(t)>0) and t[0]==0 and t[-1]==1
            assert all(len(v)==len(t) and np.isfinite(v).all() for v in s.values())
            assert c["source"]["sha256"]==source["sha256"]
            assert 0<c["duty"]<c["transferEnd"]<=1 and abs(c["frequency"]*c["period"]-1)<1e-10
            assert np.allclose(s["id"],s["is"],atol=1e-8)
            assert np.allclose(s["ip"],s["isw"]+s["iclamp"],atol=2e-8)
            assert np.allclose(s["ic"],s["id"]-c["iout"],atol=2e-8)
            winding=np.array([s["ip"],s["is"],s["ia"]])
            ref_b=1e3*(matrix[0]@winding)/(c["turns"][0]*c["area"]*1e-6)
            assert np.allclose(s["b"],ref_b,atol=1e-5)
            # W is sampled from the native solution before display interpolation.
            ref_e=.5*np.einsum("in,ij,jn->n",winding,matrix,winding)*1e3
            assert np.allclose(s["energy"],ref_e,atol=1e-5)
            assert s["isw"][t>c["duty"]+1e-7].max()<1e-6
            if c["mode"]=="CCM":
                assert c["transferEnd"]==1 and min(s["b"])>0
            else:
                idle=t>c["transferEnd"]+1e-7
                assert idle.any() and np.max(np.abs(winding[:,idle]))<1e-7
                assert s["is"][(t<c["duty"]-1e-7)&(t>1e-7)].max()<1e-6
            assert c["energyError"]<.002 and c["chargeError"]<=2e-5
            if c["controls"]["watts"]==spec["outputs"][0]["P_out"]:
                for case in frozen["cases"]:
                    if case["V_in"]!=c["controls"]["vin"]:continue
                    op=case["result"]["op"]
                    assert np.allclose([c["frequency"],c["duty"],c["peaks"]["isw"],c["peaks"]["is"],c["peaks"]["b"]],
                        [op["f_sw"],op["D"],op["I_sw_pk"],op["I_d_pk"],case["result"]["mag"]["transformer"]["B_pk"]*1e3],rtol=2e-6)
    assert modes=={"CCM","DCM","BCM"}
    print(f"{count} 个真实工况通过，含 QR / BCM、CCM、DCM 和四个归档端点。")


if __name__=="__main__":
    verify()
