.options threads=2 method=gear reltol=.003 abstol=2e-9 vntol=30u plotwinsize=0
.tran 0 0.085 0 0.5u
.save V(hv_input) V(hv_bus) V(drain) V(drain_in) V(drainclamp) V(gate) V(source) V(sense) V(cs) V(gd) V(vcc) V(active) V(xu1:q) V(xu1:fault) V(zcd) V(aux_ac) V(aux_rect) V(clamp) V(rect_main) V(v60_pre) V(out60) V(sgnd) V(bias12) V(comp) V(tl_k) V(boot3) I(VIN) I(VQ) I(VTP) I(VTS) I(VTA) I(VS_D1) I(VS_D2) I(VS_D3) I(VS_D4) I(VS_D5) I(VS_D7) I(VS_D9) I(VS_IC) I(VS_LED) I(R1) I(R5) I(R6) I(R9) I(R19) I(R23) I(R12) I(LPCB_GATE) I(LPCB_CLAMP) I(C1) I(C2) I(C4) I(C5) I(C6) I(C10)

.options itl4=300
