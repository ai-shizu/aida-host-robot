#!/usr/bin/env python3
"""AIDA battery-runtime and sealed-sphere thermal estimate (deterministic, stdlib only).

Sources (repo ai-shizu/aida-host-robot @1829af5, parts specs from repo docs):
  body battery  KEEPPOWER 18650 P1832J 3200mAh x2 in series (electrical-design L7)
  5V rail       Pololu D30V30F5 (9538)  (dev-progress.md L30)
  6V rail       Pololu 9642 (POLOLU-4875) 4.2-15V 3A adj. buck set to 6.0V (dev-progress.md L31)
  motors        Akizuki MG12A06E-060310-50 6V 50:1 x2, fed from 2S via DRV8833, PWM<=0.75
  yaw servo     HS-5065MG 6V, stall ~1.2A
  audio         MAX98357A + LF-K2828B112A 8ohm 2W
  sphere        acrylic dome OD150mm, wall 2.5mm (bom-order-2026-12.md L18)
  head          DTP502035(PHR) 3.7V 300mAh, 1C=300mA continuous limit + XIAO ESP32S3 Sense
Values marked ASSUMPTION are typical datasheet values, not measured.
"""
import json
import math
import os

AMB = 22.0
USABLE = 0.80

V_PACK = 7.4
CAP_BODY_MAH = 3200.0
ETA_5V = 0.90         # ASSUMPTION
ETA_6V = 0.90         # ASSUMPTION
ETA_DRV = 0.90        # ASSUMPTION DRV8833 + wiring

I5_ESP32_WIFI = 160.0   # ASSUMPTION ESP32-S3 Wi-Fi active avg + DevKit, at 5V input
I5_SENSORS = 25.0       # ASSUMPTION
I5_AMP_IDLE = 8.0       # ASSUMPTION
I5_AMP_SPEECH = 300.0   # ASSUMPTION ~0.5 W avg speech into 8 ohm incl. amp
IM_RUN_EACH = 200.0     # ASSUMPTION gearmotor running, light load, at pack
IM_IDLE_EACH = 20.0     # ASSUMPTION
I6_SERVO_HOLD = 30.0    # ASSUMPTION
I6_SERVO_MOVE = 250.0   # ASSUMPTION

def body_power(roll, yaw_move, speech):
    i_m = 2 * (roll * IM_RUN_EACH + (1 - roll) * IM_IDLE_EACH) / ETA_DRV
    i5 = I5_ESP32_WIFI + I5_SENSORS + speech * I5_AMP_SPEECH + (1 - speech) * I5_AMP_IDLE
    i6 = yaw_move * I6_SERVO_MOVE + (1 - yaw_move) * I6_SERVO_HOLD
    p_m = V_PACK * i_m / 1000
    p5_out = 5.0 * i5 / 1000
    p6_out = 6.0 * i6 / 1000
    p_pack = p_m + p5_out / ETA_5V + p6_out / ETA_6V
    return dict(i_pack_mA=p_pack / V_PACK * 1000, p_pack_W=p_pack, p_motor_W=p_m,
                p5_out_W=p5_out, p6_out_W=p6_out,
                loss5_W=p5_out * (1 / ETA_5V - 1), loss6_W=p6_out * (1 / ETA_6V - 1),
                heat_W=p_pack)

PROFILES = {
    "A_demo_active":  dict(roll=0.40, yaw_move=0.30, speech=0.30, head="continuous"),
    "B_exhibition":   dict(roll=0.15, yaw_move=0.10, speech=0.20, head="duty_lowfps"),
    "C_worst_stress": dict(roll=0.70, yaw_move=0.40, speech=0.50, head="continuous"),
}

CAP_HEAD_MAH = 300.0
HEAD_MODES = {
    "continuous":  dict(desc="camera+Wi-Fi/ESP-NOW stream+PDM mic continuous", mA=240.0),
    "duty_lowfps": dict(desc="QVGA 3fps default, streaming ~50% of time, mic always", mA=150.0),
    "mic_standby": dict(desc="mic + ESP-NOW heartbeat, camera off", mA=80.0),
}

R_OUT, T_WALL = 0.075, 0.0025
R_IN = R_OUT - T_WALL
K_ACR = 0.19
H_IN = 4.0
H_OUT = 6.5
EPS = 0.90
SIG = 5.6704e-8
A_IN = 4 * math.pi * R_IN**2
A_OUT = 4 * math.pi * R_OUT**2
V_IN = 4 / 3 * math.pi * R_IN**3
M_INT = 0.45
C_INT = 1.205 * 1005 * V_IN + M_INT * 900
C_SHELL = (4/3*math.pi*(R_OUT**3 - R_IN**3)) * 1190 * 1470
R_COND = (1/R_IN - 1/R_OUT) / (4*math.pi*K_ACR)

def h_rad(ts):
    tk, ta = ts + 273.15, AMB + 273.15
    return EPS * SIG * (tk*tk + ta*ta) * (tk + ta)

def steady(P, h_out):
    ts = AMB
    for _ in range(200):
        ts = AMB + P * (R_COND/2 + 1/((h_out + h_rad(ts))*A_OUT))
    return ts + P * (1/(H_IN*A_IN) + R_COND/2), ts

def simulate(P, minutes=240, dt=0.5):
    ti = ts = AMB
    snaps = {}
    t = 0.0
    while t < minutes * 60:
        q_is = (ti - ts) / (1/(H_IN*A_IN) + R_COND/2)
        q_so = (ts - AMB) / (R_COND/2 + 1/((H_OUT + h_rad(ts))*A_OUT))
        ti += dt * (P - q_is) / C_INT
        ts += dt * (q_is - q_so) / C_SHELL
        t += dt
        for m in (15, 30, 60):
            if abs(t - m*60) < dt/2:
                snaps[f"{m}min"] = round(ti, 2)
    ti_ss, _ = steady(P, H_OUT)
    snaps["steady"] = round(ti_ss, 2)
    return snaps, ti_ss

RTH_REG = 30.0    # ASSUMPTION K/W regulator board to internal air
RTH_CELL = 15.0   # ASSUMPTION K/W 18650 surface to internal air
R_CELL = 0.08     # ASSUMPTION ohm per 18650

def main():
    e_body = V_PACK * CAP_BODY_MAH/1000 * USABLE
    out = {"assumptions": {
        "ambient_C": AMB, "usable_fraction": USABLE, "v_pack_nominal": V_PACK,
        "eta_5V": ETA_5V, "eta_6V": ETA_6V, "eta_drv8833": ETA_DRV,
        "currents_mA_assumed": dict(esp32_wifi_5V=I5_ESP32_WIFI, sensors_5V=I5_SENSORS,
            amp_idle_5V=I5_AMP_IDLE, amp_speech_5V=I5_AMP_SPEECH,
            motor_run_each_pack=IM_RUN_EACH, motor_idle_each_pack=IM_IDLE_EACH,
            servo_hold_6V=I6_SERVO_HOLD, servo_move_6V=I6_SERVO_MOVE),
        "head_modes": HEAD_MODES, "k_acrylic": K_ACR, "h_in": H_IN, "h_out": H_OUT,
        "emissivity": EPS, "internal_mass_kg": M_INT, "rth_reg_K_W": RTH_REG,
        "sphere": "OD150mm wall 2.5mm",
        "note": "currents and thermal coefficients are typical-value assumptions, not measured"},
        "body_usable_Wh": round(e_body, 2), "profiles": {}}
    for name, p in PROFILES.items():
        bp = body_power(p["roll"], p["yaw_move"], p["speech"])
        rt = e_body / bp["p_pack_W"] * 60
        hm = HEAD_MODES[p["head"]]
        head_rt = CAP_HEAD_MAH * USABLE / hm["mA"] * 60
        snaps, tss = simulate(bp["heat_W"])
        i_cell = bp["i_pack_mA"]/1000
        out["profiles"][name] = {
            "duty": p, "body": {k: round(v, 3) for k, v in bp.items()},
            "body_runtime_min": round(rt, 1),
            "head_mode": p["head"], "head_runtime_min": round(head_rt, 1),
            "internal_air_C": snaps,
            "hotspot_steady_C": {"reg_5V": round(tss + bp["loss5_W"] * RTH_REG, 1),
                                 "reg_6V": round(tss + bp["loss6_W"] * RTH_REG, 1),
                                 "lipo_18650": round(tss + i_cell**2 * R_CELL * RTH_CELL, 1)},
            "internal_air_steady_h_out_8_to_5_C": [round(steady(bp["heat_W"], 8.0)[0], 1),
                                                  round(steady(bp["heat_W"], 5.0)[0], 1)]}
    out["head_modes_runtime_min"] = {k: round(CAP_HEAD_MAH*USABLE/v["mA"]*60, 1) for k, v in HEAD_MODES.items()}
    out["head_continuous_current_limit_mA"] = 300
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results", "power_thermal", "results.json"), "w") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    for k, v in out["profiles"].items():
        print(k, "body", v["body_runtime_min"], "min", v["body"]["i_pack_mA"], "mA", v["body"]["p_pack_W"], "W | head",
              v["head_mode"], v["head_runtime_min"], "| air", v["internal_air_C"], "| hot", v["hotspot_steady_C"],
              "| h8-5", v["internal_air_steady_h_out_8_to_5_C"])
    print(out["head_modes_runtime_min"], out["body_usable_Wh"])

if __name__ == "__main__":
    main()
