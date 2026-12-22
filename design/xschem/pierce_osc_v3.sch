v {xschem version=3.4.7 file_version=1.2}
G {}
K {}
V {}
S {}
E {}
B 20 -300 6520 720 {}
C {devices/ipin.sym} 100 -200 0 0 {name=pVDD lab=VDD}
C {devices/ipin.sym} 300 -200 0 0 {name=pVSS lab=VSS}
C {devices/ipin.sym} 500 -200 0 0 {name=pXIN lab=XIN}
C {devices/ipin.sym} 700 -200 0 0 {name=pXOUT lab=XOUT}
C {devices/ipin.sym} 900 -200 0 0 {name=pEN lab=EN}
C {devices/opin.sym} 1100 -200 0 0 {name=pCLKOUT lab=CLKOUT}
T {Enable inverter (enb)} 140 120 0 0 0.4 0.4 {layer=15}
C {symbols/pfet_03v3.sym} 200 200 0 0 {name=MENP L=0.5u W=4u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 200 320 0 0 {name=MENN L=0.5u W=2u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 220 230 220 290 {}
N 220 260 280 260 {}
C {devices/lab_wire.sym} 280 260 0 0 {name=l11 lab=enb}
N 220 170 220 140 {}
C {devices/lab_wire.sym} 220 140 0 0 {name=l13 lab=VDD}
N 220 200 260 200 {}
C {devices/lab_wire.sym} 260 200 0 0 {name=l15 lab=VDD}
N 220 350 220 380 {}
C {devices/lab_wire.sym} 220 380 0 0 {name=l17 lab=VSS}
N 220 320 260 320 {}
C {devices/lab_wire.sym} 260 320 0 0 {name=l19 lab=VSS}
N 180 200 140 200 {}
C {devices/lab_wire.sym} 140 200 0 0 {name=l21 lab=EN}
N 180 320 140 320 {}
C {devices/lab_wire.sym} 140 320 0 0 {name=l23 lab=EN}
T {Constant-gm reference} 540 120 0 0 0.4 0.4 {layer=15}
C {symbols/pfet_03v3.sym} 600 200 0 0 {name=MP1 L=1u W=2u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 600 320 0 0 {name=MN1 L=0.5u W=24u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 620 230 620 290 {}
N 620 260 680 260 {}
C {devices/lab_wire.sym} 680 260 0 0 {name=l29 lab=n1}
N 620 170 620 140 {}
C {devices/lab_wire.sym} 620 140 0 0 {name=l31 lab=VDD}
N 620 200 660 200 {}
C {devices/lab_wire.sym} 660 200 0 0 {name=l33 lab=VDD}
N 620 350 620 380 {}
C {devices/lab_wire.sym} 620 380 0 0 {name=l35 lab=VSS}
N 620 320 660 320 {}
C {devices/lab_wire.sym} 660 320 0 0 {name=l37 lab=VSS}
N 580 200 540 200 {}
C {devices/lab_wire.sym} 540 200 0 0 {name=l39 lab=pg}
N 580 320 540 320 {}
C {devices/lab_wire.sym} 540 320 0 0 {name=l41 lab=n1}
C {symbols/pfet_03v3.sym} 800 200 0 0 {name=MSTART L=40u W=0.5u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 820 230 820 260 {}
C {devices/lab_wire.sym} 820 260 0 0 {name=l44 lab=n1}
N 820 170 820 140 {}
C {devices/lab_wire.sym} 820 140 0 0 {name=l46 lab=VDD}
N 820 200 860 200 {}
C {devices/lab_wire.sym} 860 200 0 0 {name=l48 lab=VDD}
N 780 200 740 200 {}
C {devices/lab_wire.sym} 740 200 0 0 {name=l50 lab=enb}
C {symbols/pfet_03v3.sym} 1000 200 0 0 {name=MP2 L=1u W=2u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 1000 320 0 0 {name=MN2 L=0.5u W=96u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 1020 230 1020 290 {}
N 1020 260 1080 260 {}
C {devices/lab_wire.sym} 1080 260 0 0 {name=l55 lab=pg}
N 1020 170 1020 140 {}
C {devices/lab_wire.sym} 1020 140 0 0 {name=l57 lab=VDD}
N 1020 200 1060 200 {}
C {devices/lab_wire.sym} 1060 200 0 0 {name=l59 lab=VDD}
N 1020 320 1060 320 {}
C {devices/lab_wire.sym} 1060 320 0 0 {name=l61 lab=VSS}
N 980 200 940 200 {}
C {devices/lab_wire.sym} 940 200 0 0 {name=l63 lab=pg}
N 980 320 940 320 {}
C {devices/lab_wire.sym} 940 320 0 0 {name=l65 lab=n1}
C {symbols/ppolyf_u_1k.sym} 1020 440 0 0 {name=XRS W=2u L=12u model=ppolyf_u_1k m=1 format="@name @@P @@M @@B @model r_length=@L r_width=@W m=@m"}
N 1020 350 1020 410 {}
C {devices/lab_wire.sym} 1020 380 0 0 {name=l68 lab=ns}
N 1020 470 1020 500 {}
C {devices/lab_wire.sym} 1020 500 0 0 {name=l70 lab=VSS}
N 1000 440 960 440 {}
C {devices/lab_wire.sym} 960 440 0 0 {name=l72 lab=VSS}
C {symbols/pfet_03v3.sym} 1200 200 0 0 {name=MRESET L=0.5u W=2u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 1220 230 1220 260 {}
C {devices/lab_wire.sym} 1220 260 0 0 {name=l75 lab=pg}
N 1220 170 1220 140 {}
C {devices/lab_wire.sym} 1220 140 0 0 {name=l77 lab=VDD}
N 1220 200 1260 200 {}
C {devices/lab_wire.sym} 1260 200 0 0 {name=l79 lab=VDD}
N 1180 200 1140 200 {}
C {devices/lab_wire.sym} 1140 200 0 0 {name=l81 lab=EN}
T {Amplitude regulator} 1540 120 0 0 0.4 0.4 {layer=15}
C {symbols/ppolyf_u_1k.sym} 1600 200 0 0 {name=XRD W=1u L=200u model=ppolyf_u_1k m=1 format="@name @@P @@M @@B @model r_length=@L r_width=@W m=@m"}
N 1600 170 1600 140 {}
C {devices/lab_wire.sym} 1600 140 0 0 {name=l85 lab=n1}
N 1580 200 1540 200 {}
C {devices/lab_wire.sym} 1540 200 0 0 {name=l87 lab=VSS}
C {symbols/cap_mim_2f0fF.sym} 1600 300 0 0 {name=XCD W=16u L=16u model=cap_mim_2f0_m4m5_noshield m=1 format="@name @@G @@B @model c_length=@L c_width=@W m=@m"}
N 1600 230 1600 270 {}
C {devices/lab_wire.sym} 1600 250 0 0 {name=l90 lab=gd}
N 1600 330 1600 360 {}
C {devices/lab_wire.sym} 1600 360 0 0 {name=l92 lab=VSS}
C {symbols/cap_mim_2f0fF.sym} 1800 200 0 0 {name=XCA W=11u L=11u model=cap_mim_2f0_m4m5_noshield m=1 format="@name @@G @@B @model c_length=@L c_width=@W m=@m"}
N 1800 170 1800 140 {}
C {devices/lab_wire.sym} 1800 140 0 0 {name=l95 lab=XIN}
N 1800 230 1800 260 {}
C {devices/lab_wire.sym} 1800 260 0 0 {name=l97 lab=gd}
C {symbols/pfet_03v3.sym} 2000 200 0 0 {name=MPF L=1u W=3u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 2000 320 0 0 {name=MN4 L=0.5u W=24u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 2020 230 2020 290 {}
N 2020 260 2080 260 {}
C {devices/lab_wire.sym} 2080 260 0 0 {name=l102 lab=q}
N 2020 170 2020 140 {}
C {devices/lab_wire.sym} 2020 140 0 0 {name=l104 lab=VDD}
N 2020 200 2060 200 {}
C {devices/lab_wire.sym} 2060 200 0 0 {name=l106 lab=VDD}
N 2020 350 2020 380 {}
C {devices/lab_wire.sym} 2020 380 0 0 {name=l108 lab=VSS}
N 2020 320 2060 320 {}
C {devices/lab_wire.sym} 2060 320 0 0 {name=l110 lab=VSS}
N 1980 200 1940 200 {}
C {devices/lab_wire.sym} 1940 200 0 0 {name=l112 lab=pg}
N 1980 320 1940 320 {}
C {devices/lab_wire.sym} 1940 320 0 0 {name=l114 lab=q}
C {symbols/nfet_03v3.sym} 2200 320 0 0 {name=MDET L=0.5u W=12u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 2220 290 2220 260 {}
C {devices/lab_wire.sym} 2220 260 0 0 {name=l117 lab=q}
N 2220 350 2220 380 {}
C {devices/lab_wire.sym} 2220 380 0 0 {name=l119 lab=VSS}
N 2220 320 2260 320 {}
C {devices/lab_wire.sym} 2260 320 0 0 {name=l121 lab=VSS}
N 2180 320 2140 320 {}
C {devices/lab_wire.sym} 2140 320 0 0 {name=l123 lab=gd}
C {symbols/ppolyf_u_1k.sym} 2400 200 0 0 {name=XRQ W=1u L=200u model=ppolyf_u_1k m=1 format="@name @@P @@M @@B @model r_length=@L r_width=@W m=@m"}
N 2400 170 2400 140 {}
C {devices/lab_wire.sym} 2400 140 0 0 {name=l126 lab=q}
N 2380 200 2340 200 {}
C {devices/lab_wire.sym} 2340 200 0 0 {name=l128 lab=VSS}
C {symbols/cap_mim_2f0fF.sym} 2400 300 0 0 {name=XCQ W=22u L=22u model=cap_mim_2f0_m4m5_noshield m=1 format="@name @@G @@B @model c_length=@L c_width=@W m=@m"}
N 2400 230 2400 270 {}
C {devices/lab_wire.sym} 2400 250 0 0 {name=l131 lab=gq}
N 2400 330 2400 360 {}
C {devices/lab_wire.sym} 2400 360 0 0 {name=l133 lab=VSS}
C {symbols/pfet_03v3.sym} 2600 200 0 0 {name=MPG L=1u W=2u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 2600 320 0 0 {name=MN5 L=0.5u W=24u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 2620 230 2620 290 {}
N 2620 260 2680 260 {}
C {devices/lab_wire.sym} 2680 260 0 0 {name=l138 lab=pgg}
N 2620 170 2620 140 {}
C {devices/lab_wire.sym} 2620 140 0 0 {name=l140 lab=VDD}
N 2620 200 2660 200 {}
C {devices/lab_wire.sym} 2660 200 0 0 {name=l142 lab=VDD}
N 2620 350 2620 380 {}
C {devices/lab_wire.sym} 2620 380 0 0 {name=l144 lab=VSS}
N 2620 320 2660 320 {}
C {devices/lab_wire.sym} 2660 320 0 0 {name=l146 lab=VSS}
N 2580 200 2540 200 {}
C {devices/lab_wire.sym} 2540 200 0 0 {name=l148 lab=pgg}
N 2580 320 2540 320 {}
C {devices/lab_wire.sym} 2540 320 0 0 {name=l150 lab=gq}
C {symbols/pfet_03v3.sym} 2800 200 0 0 {name=MRESETG L=0.5u W=2u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 2820 230 2820 260 {}
C {devices/lab_wire.sym} 2820 260 0 0 {name=l153 lab=pgg}
N 2820 170 2820 140 {}
C {devices/lab_wire.sym} 2820 140 0 0 {name=l155 lab=VDD}
N 2820 200 2860 200 {}
C {devices/lab_wire.sym} 2860 200 0 0 {name=l157 lab=VDD}
N 2780 200 2740 200 {}
C {devices/lab_wire.sym} 2740 200 0 0 {name=l159 lab=EN}
T {Gain stage, limiter, clamps} 3140 120 0 0 0.4 0.4 {layer=15}
C {symbols/pfet_03v3.sym} 3200 200 0 0 {name=MGAINP L=1u W=80u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 3200 320 0 0 {name=MGAINN L=0.5u W=96u m=10 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 3220 230 3220 290 {}
N 3220 260 3280 260 {}
C {devices/lab_wire.sym} 3280 260 0 0 {name=l165 lab=XOUT}
N 3220 170 3220 140 {}
C {devices/lab_wire.sym} 3220 140 0 0 {name=l167 lab=VDD}
N 3220 200 3260 200 {}
C {devices/lab_wire.sym} 3260 200 0 0 {name=l169 lab=VDD}
N 3220 350 3220 380 {}
C {devices/lab_wire.sym} 3220 380 0 0 {name=l171 lab=VSS}
N 3220 320 3260 320 {}
C {devices/lab_wire.sym} 3260 320 0 0 {name=l173 lab=VSS}
N 3180 200 3140 200 {}
C {devices/lab_wire.sym} 3140 200 0 0 {name=l175 lab=pgg}
N 3180 320 3140 320 {}
C {devices/lab_wire.sym} 3140 320 0 0 {name=l177 lab=XIN}
C {symbols/cap_mim_2f0fF.sym} 3400 200 0 0 {name=XC2 W=63.3u L=63.3u model=cap_mim_2f0_m4m5_noshield m=1 format="@name @@G @@B @model c_length=@L c_width=@W m=@m"}
N 3400 170 3400 140 {}
C {devices/lab_wire.sym} 3400 140 0 0 {name=l180 lab=XOUT}
N 3400 230 3400 260 {}
C {devices/lab_wire.sym} 3400 260 0 0 {name=l182 lab=VSS}
C {symbols/nfet_03v3.sym} 3400 400 0 0 {name=MLIM2 L=0.28u W=40u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 3420 370 3420 340 {}
C {devices/lab_wire.sym} 3420 340 0 0 {name=l185 lab=XOUT}
N 3420 430 3420 460 {}
C {devices/lab_wire.sym} 3420 460 0 0 {name=l187 lab=XIN}
N 3380 400 3340 400 {}
C {devices/lab_wire.sym} 3340 400 0 0 {name=l189 lab=XOUT}
N 3420 400 3460 400 {}
C {devices/lab_wire.sym} 3460 400 0 0 {name=l191 lab=VSS}
C {symbols/nfet_03v3.sym} 3600 320 0 0 {name=MCLOUT L=0.28u W=24u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 3620 290 3620 260 {}
C {devices/lab_wire.sym} 3620 260 0 0 {name=l194 lab=XOUT}
N 3620 350 3620 380 {}
C {devices/lab_wire.sym} 3620 380 0 0 {name=l196 lab=VSS}
N 3620 320 3660 320 {}
C {devices/lab_wire.sym} 3660 320 0 0 {name=l198 lab=VSS}
N 3580 320 3540 320 {}
C {devices/lab_wire.sym} 3540 320 0 0 {name=l200 lab=enb}
C {symbols/ppolyf_u_1k.sym} 3800 300 0 0 {name=XRF W=1u L=1000u model=ppolyf_u_1k m=1 format="@name @@P @@M @@B @model r_length=@L r_width=@W m=@m"}
N 3800 270 3800 240 {}
C {devices/lab_wire.sym} 3800 240 0 0 {name=l203 lab=XIN}
N 3780 300 3740 300 {}
C {devices/lab_wire.sym} 3740 300 0 0 {name=l205 lab=VSS}
N 3800 330 3800 360 {}
C {devices/lab_wire.sym} 3800 360 0 0 {name=l207 lab=XOUT}
C {symbols/nfet_03v3.sym} 4000 400 0 0 {name=MLIM1 L=0.28u W=40u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 4020 370 4020 340 {}
C {devices/lab_wire.sym} 4020 340 0 0 {name=l210 lab=XIN}
N 4020 430 4020 460 {}
C {devices/lab_wire.sym} 4020 460 0 0 {name=l212 lab=XOUT}
N 3980 400 3940 400 {}
C {devices/lab_wire.sym} 3940 400 0 0 {name=l214 lab=XIN}
N 4020 400 4060 400 {}
C {devices/lab_wire.sym} 4060 400 0 0 {name=l216 lab=VSS}
C {symbols/nfet_03v3.sym} 4200 320 0 0 {name=MCLIN L=0.28u W=24u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 4220 290 4220 260 {}
C {devices/lab_wire.sym} 4220 260 0 0 {name=l219 lab=XIN}
N 4220 350 4220 380 {}
C {devices/lab_wire.sym} 4220 380 0 0 {name=l221 lab=VSS}
N 4220 320 4260 320 {}
C {devices/lab_wire.sym} 4260 320 0 0 {name=l223 lab=VSS}
N 4180 320 4140 320 {}
C {devices/lab_wire.sym} 4140 320 0 0 {name=l225 lab=enb}
C {symbols/cap_mim_2f0fF.sym} 4400 200 0 0 {name=XC1 W=63.3u L=63.3u model=cap_mim_2f0_m4m5_noshield m=1 format="@name @@G @@B @model c_length=@L c_width=@W m=@m"}
N 4400 170 4400 140 {}
C {devices/lab_wire.sym} 4400 140 0 0 {name=l228 lab=XIN}
N 4400 230 4400 260 {}
C {devices/lab_wire.sym} 4400 260 0 0 {name=l230 lab=VSS}
T {Clock sense and output inverter} 4740 120 0 0 0.4 0.4 {layer=15}
C {symbols/pfet_03v3.sym} 4800 200 0 0 {name=MPB3 L=1u W=2u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 4800 320 0 0 {name=MNB L=0.5u W=1u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 4820 230 4820 290 {}
N 4820 260 4880 260 {}
C {devices/lab_wire.sym} 4880 260 0 0 {name=l236 lab=nb}
N 4820 170 4820 140 {}
C {devices/lab_wire.sym} 4820 140 0 0 {name=l238 lab=VDD}
N 4820 200 4860 200 {}
C {devices/lab_wire.sym} 4860 200 0 0 {name=l240 lab=VDD}
N 4820 350 4820 380 {}
C {devices/lab_wire.sym} 4820 380 0 0 {name=l242 lab=VSS}
N 4820 320 4860 320 {}
C {devices/lab_wire.sym} 4860 320 0 0 {name=l244 lab=VSS}
N 4780 200 4740 200 {}
C {devices/lab_wire.sym} 4740 200 0 0 {name=l246 lab=pg}
N 4780 320 4740 320 {}
C {devices/lab_wire.sym} 4740 320 0 0 {name=l248 lab=nb}
C {symbols/ppolyf_u_1k.sym} 5000 200 0 0 {name=XRSN W=1u L=200u model=ppolyf_u_1k m=1 format="@name @@P @@M @@B @model r_length=@L r_width=@W m=@m"}
N 5000 170 5000 140 {}
C {devices/lab_wire.sym} 5000 140 0 0 {name=l251 lab=sn}
N 4980 200 4940 200 {}
C {devices/lab_wire.sym} 4940 200 0 0 {name=l253 lab=VSS}
N 5000 230 5000 260 {}
C {devices/lab_wire.sym} 5000 260 0 0 {name=l255 lab=nb}
C {symbols/cap_mim_2f0fF.sym} 5200 200 0 0 {name=XCSN W=16u L=16u model=cap_mim_2f0_m4m5_noshield m=1 format="@name @@G @@B @model c_length=@L c_width=@W m=@m"}
N 5200 170 5200 140 {}
C {devices/lab_wire.sym} 5200 140 0 0 {name=l258 lab=XIN}
N 5200 230 5200 260 {}
C {devices/lab_wire.sym} 5200 260 0 0 {name=l260 lab=sn}
C {symbols/pfet_03v3.sym} 5400 200 0 0 {name=MSENSP L=0.5u W=3u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 5400 320 0 0 {name=MSENSN L=0.5u W=3u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 5420 230 5420 290 {}
N 5420 260 5480 260 {}
C {devices/lab_wire.sym} 5480 260 0 0 {name=l265 lab=sense}
N 5420 170 5420 140 {}
C {devices/lab_wire.sym} 5420 140 0 0 {name=l267 lab=VDD}
N 5420 200 5460 200 {}
C {devices/lab_wire.sym} 5460 200 0 0 {name=l269 lab=VDD}
N 5420 350 5420 380 {}
C {devices/lab_wire.sym} 5420 380 0 0 {name=l271 lab=VSS}
N 5420 320 5460 320 {}
C {devices/lab_wire.sym} 5460 320 0 0 {name=l273 lab=VSS}
N 5380 200 5340 200 {}
C {devices/lab_wire.sym} 5340 200 0 0 {name=l275 lab=sp}
N 5380 320 5340 320 {}
C {devices/lab_wire.sym} 5340 320 0 0 {name=l277 lab=sn}
C {symbols/ppolyf_u_1k.sym} 5600 200 0 0 {name=XRSP W=1u L=200u model=ppolyf_u_1k m=1 format="@name @@P @@M @@B @model r_length=@L r_width=@W m=@m"}
N 5600 170 5600 140 {}
C {devices/lab_wire.sym} 5600 140 0 0 {name=l280 lab=sp}
N 5580 200 5540 200 {}
C {devices/lab_wire.sym} 5540 200 0 0 {name=l282 lab=VSS}
N 5600 230 5600 260 {}
C {devices/lab_wire.sym} 5600 260 0 0 {name=l284 lab=pg}
C {symbols/cap_mim_2f0fF.sym} 5800 200 0 0 {name=XCSP W=16u L=16u model=cap_mim_2f0_m4m5_noshield m=1 format="@name @@G @@B @model c_length=@L c_width=@W m=@m"}
N 5800 170 5800 140 {}
C {devices/lab_wire.sym} 5800 140 0 0 {name=l287 lab=XIN}
N 5800 230 5800 260 {}
C {devices/lab_wire.sym} 5800 260 0 0 {name=l289 lab=sp}
C {symbols/pfet_03v3.sym} 6000 200 0 0 {name=MSRESET L=0.5u W=2u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 6020 230 6020 260 {}
C {devices/lab_wire.sym} 6020 260 0 0 {name=l292 lab=sense}
N 6020 170 6020 140 {}
C {devices/lab_wire.sym} 6020 140 0 0 {name=l294 lab=VDD}
N 6020 200 6060 200 {}
C {devices/lab_wire.sym} 6060 200 0 0 {name=l296 lab=VDD}
N 5980 200 5940 200 {}
C {devices/lab_wire.sym} 5940 200 0 0 {name=l298 lab=EN}
C {symbols/pfet_03v3.sym} 6200 200 0 0 {name=MOUTP L=0.5u W=12u m=1 model=pfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
C {symbols/nfet_03v3.sym} 6200 320 0 0 {name=MOUTN L=0.5u W=5u m=1 model=nfet_03v3 format="@name @@D @@G @@S @@B @model w=@W l=@L m=@m"}
N 6220 230 6220 290 {}
N 6220 260 6280 260 {}
C {devices/lab_wire.sym} 6280 260 0 0 {name=l303 lab=CLKOUT}
N 6220 170 6220 140 {}
C {devices/lab_wire.sym} 6220 140 0 0 {name=l305 lab=VDD}
N 6220 200 6260 200 {}
C {devices/lab_wire.sym} 6260 200 0 0 {name=l307 lab=VDD}
N 6220 350 6220 380 {}
C {devices/lab_wire.sym} 6220 380 0 0 {name=l309 lab=VSS}
N 6220 320 6260 320 {}
C {devices/lab_wire.sym} 6260 320 0 0 {name=l311 lab=VSS}
N 6180 200 6140 200 {}
C {devices/lab_wire.sym} 6140 200 0 0 {name=l313 lab=sense}
N 6180 320 6140 320 {}
C {devices/lab_wire.sym} 6140 320 0 0 {name=l315 lab=sense}
