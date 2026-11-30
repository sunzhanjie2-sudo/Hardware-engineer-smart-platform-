
* Nominal LM74700 forward regulation, pump enabling, and MOS intrinsic path.
* The reverse comparator/open-channel action is an equivalent model.
.subckt ACTIVE_BLOCK A K G
D_BODY A K D_PORT_BODY
.model D_PORT_BODY D(Is=8n N=1.30 Rs=.017 Cjo=300p M=.45 Vj=.7 Bv=100 Ibv=1m)
B_POWER pump_dr G V=limit((V(A,G)-3.2)/.15,0,1)
R_CHARGE pump_dr pump_hold 15k
C_CHARGE pump_hold G 100n
B_CHANNEL A K I=limit((V(pump_hold,G)-.68)/.25,0,1)*max((V(A,K)-.020)/.012,0)
B_BIAS A G I=80u*V(pump_dr,G)
.ends ACTIVE_BLOCK
* Equivalent STPS10200SF conduction and voltage-dependent junction capacitance.
.subckt STPS_SCREEN A K params: VF=.62 RJ=.025 CJ=360p
D_POWER A K DSCH
.model DSCH D(Ron={RJ} Roff=1e8 Vfwd={VF} epsilon=.025)
D_CJ A K DCAP
.model DCAP D(Is=1e-16 N=2 Cjo={CJ} M=.5 Vj=.8 Fc=.5 Rs=.045 Bv=200 Ibv=1m)
.ends STPS_SCREEN
