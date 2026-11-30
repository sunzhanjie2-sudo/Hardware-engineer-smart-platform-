* Same native circuit as Flyback_N.asc. Optional parts use explicit bypass/enable parameters.
VIN_SOURCE input 0 PWL(0 0 2m {VIN})
* One-way MP6005 internal LDO, bias-current accounting and handover.
B_LDO 0 ldo_i I=limit((V(vin_bus)-5.5)/2,0,1)*limit((8.5-V(vcc))/3,0,.02)
V_LDO_I ldo_i vcc 0
B_LDO_IN vin_bus 0 I=I(V_LDO_I)
C_VCC vcc 0 4.7u Rser=.03
C_VCC_B vcc 0 100n
B_IQ vcc 0 I=800u*limit(V(vcc)/3,0,1)
B_G_I gate_i 0 V=limit(V(gate,sense)/{VG},0,1)
R_G_AV gate_i gate_avg 1k
C_G_AV gate_avg 0 15n
* Restore the charge drawn by the ideal gate output as an averaged supply current.
B_GATE_I vcc 0 I=({FSW}*19n+V(vcc)*V(gate_avg)/10k)*limit((V(vcc)-5.0)/1.0,0,1)
VEN en 0 PULSE(0 1 1e-6 10e-9 10e-9 {2*TSTOP} {3*TSTOP})
R_NUMERICAL_REFERENCE sgnd 0 10Meg
C_INTERWINDING sgnd 0 2p
X_IN input vin_bus 0 ACTIVE_BLOCK
XC_IN1 vin_bus 0 GPWR_CAP C={C_IN1_C} ESR={C_IN1_ESR} ESL={C_IN1_ESL} ACT={C_IN1_EN}
XC_IN2 vin_bus 0 GPWR_CAP C={C_IN2_C} ESR={C_IN2_ESR} ESL={C_IN2_ESL} ACT={C_IN2_EN}
R_PCB_P vin_bus pcb_l 0.020747359
L_PCB_P pcb_l pri_dot 1.7372541e-08
LP pri_dot drain {LP} Rser={RP}
XQ1 drain gate_mos mos_source GPWR_MOS RON={Q_RON} COSS={Q_COSS} CG={Q_CG} VG={VG} CJ={DIODE_CJ}
L_PCB_SRC mos_source sense_l 2.0623418e-09
R_PCB_SRC sense_l sense 0.0023667434
RS1 sense 0 {RSENSE}
L_PCB_CL drain clamp_l 2.3182279e-08
R_PCB_CL clamp_l clamp_d 0.022355092
X_RCD clamp_d clamp STPS_SCREEN VF=.51 RJ=.04
R_SN1 clamp vin_bus 2200
C_SN1 clamp vin_bus 5.6e-08 Rser=0.04
LS1 sgnd s1_ac {LS1} Rser={RS1}
R_PCB_S s1_ac s1_l 0.01548226
L_PCB_S s1_l rect1 2.077239e-08
X_MAIN rect1 cap1 STPS_SCREEN VF=.62 RJ=.025
XC_O1 cap1 sgnd GPWR_CAP C={C_O1_C*1} ESR={C_O1_ESR} ESL={C_O1_ESL} ACT={C_O1_EN}
XC_O1_2 cap1 sgnd GPWR_CAP C={C_O1_2_C*1} ESR={C_O1_2_ESR} ESL={C_O1_2_ESL} ACT={C_O1_2_EN}
X_OUT cap1 out1 sgnd ACTIVE_BLOCK
V_LOAD_I out1 out_load 0
BLOAD1 out_load sgnd I=V(out_load,sgnd)*(0.0666666666667+(0)*limit((time-0.012)/1e-6,0,1))/30
LS2 0 s2_ac {LS2} Rser={RS2}
R_PCB_A s2_ac s2_l 0.036297759
L_PCB_A s2_l rect2 2.9570986e-08
X_AUX rect2 aux_rect_out STPS_SCREEN VF=.40 RJ=.085
R_AUX_DAMP aux_rect_out cap2 2.2
XC_O2 cap2 0 GPWR_CAP C={C_O2_C} ESR={C_O2_ESR} ESL={C_O2_ESL} ACT={C_O2_EN}
XC_O2_2 cap2 0 GPWR_CAP C={C_O2_2_C} ESR={C_O2_2_ESR} ESL={C_O2_2_ESL} ACT={C_O2_2_EN}
D_BIAS cap2 bias_i DBA
V_AUX_I bias_i bias_r 0
R_VCC bias_r vcc 2.2
.model DBA D(Is=6u N=1.05 Rs=.14 Cjo=75p M=.42 Vj=.39 Bv=40 Ibv=100u)
R_DUM1 cap2 dummy_middle 240
R_DUM2 dummy_middle 0 240
XFBSEL cap1 cap2 sgnd sgnd sgnd sgnd sgnd fb 0 GPWR_FEEDBACK SEL={FB_SELECT} H={FB_SCALE}
XU_CTRL fb sense en vcc gate comp ramp ss fault 0 GFLY_CTRL2 FSW={FSW} MODE={MODE} DMAX={DMAX} VM={VM} A_CS={A_CS} SLOPE={SLOPE} CS_LIM={CS_LIM} TBLANK={TBLANK} TONMIN={TONMIN} TPROP={TPROP} VG={VG} RDRV={RDRV} UVLO={UVLO} VSET={VSET} TSS={TSS} TYPE={TYPE} KP={KP*1} FZ1={FZ1} FP1={FP1} FZ2={FZ2} FP2={FP2} CMAX={CMAX} TEN={TEN} SSMODE={SSMODE} SSFRAC={SSFRAC} COFF={COFF} SSCLO={SSCLO} SSCHI={SSCHI} SCMODE={SCMODE} SCP={SCP} SCPBLANK={SCPBLANK} OLPEN={OLPEN} TOLP={TOLP} THOLD={THOLD} TOFF={TOFF} CS_TAU={CS_TAU}

R_GATE_EXT gate gate_mos 3.3
R_GATE_DISCHARGE gate_mos mos_source 10k
C_LOCAL vin_bus 0 5.5e-07 Rser=.015 Lser=1.7n
R_PRI_DAMP drain pri_rc 15
C_PRI_DAMP pri_rc mos_source 2.2e-10
R_SEC_DAMP rect1 sec_rc 33
C_SEC_DAMP sec_rc cap1 2.7e-10
