# 🧭 PosturaGuard TinyML — Dorsal Postural Monitor (T2–T4) with Embedded Inference & BLE

[![Arduino](https://img.shields.io/badge/Hardware-Arduino%20Nano%2033%20BLE-00979D?logo=arduino&logoColor=white)](https://docs.arduino.cc/hardware/nano-33-ble)
[![Edge Impulse](https://img.shields.io/badge/TinyML-Edge%20Impulse-2563EB)](https://edgeimpulse.com/)
[![Language](https://img.shields.io/badge/Language-C%2B%2B%20%2F%20Python-00599C?logo=cplusplus&logoColor=white)](https://isocpp.org/)
[![Bluetooth](https://img.shields.io/badge/Connectivity-Bluetooth%20Low%20Energy-0082FC?logo=bluetooth&logoColor=white)](https://www.bluetooth.com/)
[![University](https://img.shields.io/badge/UNIZAR-EINA%20%7C%20M%C3%A1ster%20Ing.%20Electr%C3%B3nica-8B0000)](https://eina.unizar.es/)

## 🎓 Academic Context

- **Institution:** School of Engineering and Architecture (**EINA**) — **University of Zaragoza (UNIZAR)**
- **Program:** Master's Degree in Electronic Engineering (*Máster Universitario en Ingeniería Electrónica*)
- **Course:** Smart Sensors (*Sensores Inteligentes*)
- **Scientific Manuscript (IEEE Format):** [View IEEE Paper (PDF / Overleaf)](./paper_ieee/main.pdf)

---

## 📋 Project Overview

**PosturaGuard** is an ultra-low-power wearable system designed for real-time postural monitoring over the upper thoracic spine (**T2–T4**) using **TinyML** executed locally on an **Arduino Nano 33 BLE** (ARM Cortex-M4F @ 64 MHz). Grounded in the clinical ergonomic assessment frameworks **RULA** and **LUBA**, the device communicates via **Bluetooth Low Energy (BLE)** with a standalone Python desktop application (`PosturaGuard.exe`) for real-time biomechanical visualization and live threshold reconfiguration.

---

## 1. Biomechanical Rationale & Design Decisions

Following the clinical model validated by **Cerqueira et al. (IEEE Access, 2020)** and the **RULA / LUBA** ergonomic standards:
- **Anatomical Placement (T2–T4):** Captures both sagittal kyphotic flexion ($\alpha_s > 20^\circ$) and coronal lateral bending ($\vert{}\alpha_c\vert{} > 10^\circ$) simultaneously using a single inertial node.
- **Triaxial Accelerometer Only (50 Hz):**
  - **Gyroscope discarded:** Eliminates cumulative angular drift during prolonged sitting or standing sessions.
  - **Magnetometer discarded:** Prevents magnetic distortion near metallic office furniture and computers while significantly reducing IMU power consumption.
  - **FFT discarded:** Human posture is a quasi-static phenomenon dominated by gravity vector projections; **Raw Data** windows preserve exact DC gravitational components in $\text{m/s}^2$.
  - **1D-CNN discarded:** A quantized (`int8`) **Multilayer Perceptron (MLP)** achieves 100% test accuracy using only **1.7 KB RAM** and **1 ms** latency, leaving ample SRAM headroom for the BLE stack.

---

## 2. Wireless Data Collection (`extraccion/`)

To prevent USB cables from restricting natural spinal posture during dataset acquisition, a custom Python BLE data logger (`PosturaBLE`) was built to stream triaxial accelerometer samples at **50 Hz**, recording **10 minutes and 30 seconds** (31,500 samples) across four classes: `correcto` (upright), `agachado` (slouched), `inclinado_derecha` (right lean), and `inclinado_izquierda` (left lean).

<p align="center">
  <img src="images/fig1_recogida_ble.png" alt="Wireless Bluetooth Low Energy Data Collection Platform" width="800"/>
</p>

---

## 3. Edge Impulse Training & Results (`analisis/`)

- **Windowing:** `1,500 ms` sliding window (75 samples $\times$ 3 axes = **225 input features**), `200 ms` stride, `50 Hz` sampling rate.
- **MLP Architecture:** `Input (225)` $\rightarrow$ `Dense (50, ReLU)` $\rightarrow$ `Dense (10, ReLU)` $\rightarrow$ `Output (4, Softmax)`.
- **Training Configuration:** `30 cycles`, learning rate `0.0005`, stratified `80% training / 20% test` split.

<p align="center">
  <img src="images/fig3_impulse_design.png" alt="Edge Impulse Pipeline Configuration" width="800"/>
</p>

<p align="center">
  <img src="images/fig4_nn_architecture.png" alt="MLP Neural Network Architecture" width="550"/>
</p>

### On-Device Compilation (EON™ Compiler `int8`)

| Metric | Result |
| :--- | :---: |
| **Validation Accuracy** | **98.7 %** (`Loss: 0.03`, `AUC: 1.00`) |
| **Independent Test Accuracy** | **100.0 %** (`F1-score: 1.00` across all 4 classes) |
| **On-Device Inference Latency** | **1 ms** |
| **Peak RAM Usage** | **1.7 KB** |
| **Flash Footprint** | **25.7 KB** |

<table>
  <tr>
    <th align="center">Validation Matrix (98.7%)</th>
    <th align="center">Test Matrix (100.0%)</th>
    <th align="center">Data Explorer & Profiling</th>
  </tr>
  <tr>
    <td align="center"><img src="images/fig5_validation_matrix.png" alt="Validation Confusion Matrix" width="280"/></td>
    <td align="center"><img src="images/fig6_test_matrix.png" alt="Test Confusion Matrix" width="280"/></td>
    <td align="center"><img src="images/fig7_data_explorer_perf.png" alt="Data Explorer and On-Device Performance" width="280"/></td>
  </tr>
</table>

---

## 4. Embedded Firmware & Ergonomic State Machine (`implementacion_final/`)

The embedded firmware (`posturaguard_t2t4_ble.ino`) executes local inference every `400 ms` and incorporates:
1. **Fast Neutral Autocalibration (`2 s`, `RECAL` command):** Compensates garment placement offsets and seamless transitions between **sitting** and **standing** postures ($\pm 2.5\;\text{m/s}^2$).
2. **EMA Probability Smoothing ($\alpha = 0.65$) + Symmetric Physical Tie-Breaking + Hysteresis ($3$ consecutive readings $\ge 0.72$):** Suppresses false positives during rapid postural transitions.
3. **Ergonomic Fatigue Management:**
   - Visual, acoustic, and onboard red LED warning after remaining slouched (`agachado`) for **$T_{\text{max}} = 5.0\;\text{s}$**.
   - Mandatory **rest alert** after accumulating **$6$ episodes** (`1` initial warning + `5` relapses), resetting after `15 s` of upright posture.
4. **BLE GATT Protocol (`PosturaGuard-T2T4`):**
   - Custom Service UUID: `19B10000-E8F2-537E-4F6C-D104768A1214`
   - Telemetry Characteristic (`Notify`, `19B10001-...`): `state,confidence,slouch_time_s,episodes,alert_flag,rest_flag`
   - Control Characteristic (`Write`, `19B10002-...`): `SET_T:<sec>`, `SET_EP:<count>`, `RESET`, `RECAL`

---

## 5. Desktop Graphical Interface (`app_desktop/`)

Cross-platform desktop dashboard built in Python (`Tkinter` + `bleak` + `pyserial`) and packaged as a standalone Windows executable (`PosturaGuard.exe`) via **PyInstaller**:

<table>
  <tr>
    <th align="center">Upright Posture (96.7%)</th>
    <th align="center">Left Lateral Lean (94.5%)</th>
  </tr>
  <tr>
    <td align="center"><img src="images/fig8_app_correcto.png" alt="Upright Posture Detection" width="420"/></td>
    <td align="center"><img src="images/fig9_app_izquierda.png" alt="Left Lateral Lean Detection" width="420"/></td>
  </tr>
  <tr>
    <th align="center">Right Lateral Lean (99.4%)</th>
    <th align="center">Slouched / Kyphotic Flexion (99.6%)</th>
  </tr>
  <tr>
    <td align="center"><img src="images/fig10_app_derecha.png" alt="Right Lateral Lean Detection" width="420"/></td>
    <td align="center"><img src="images/fig11_app_agachado.png" alt="Slouched Posture Detection" width="420"/></td>
  </tr>
</table>

---

## 6. Deployment & Execution Guide

This repository provides everything required to reproduce both the embedded firmware on the microcontroller and the PC-side acquisition and monitoring applications.

### 6.1. Flashing the Embedded Firmware (`Arduino Nano 33 BLE`)
1. **Environment Prerequisites:**
   - **Arduino IDE 2.x** with the *Arduino Mbed OS Nano Boards* core installed.
   - Required libraries: `Arduino_LSM9DS1`, `ArduinoBLE`, and the exported Edge Impulse Arduino library (`ei-posturaguard-arduino-1.0.x.zip` installed via *Sketch $\rightarrow$ Include Library $\rightarrow$ Add .ZIP Library*).
2. **Board Upload:**
   - Open `implementacion_final/firmware_arduino/posturaguard_t2t4_ble.ino`.
   - Select **Arduino Nano 33 BLE** and its corresponding COM port, then click **Upload**.
   - Upon power-up, maintain an upright posture for **2 seconds** while the device completes its initial neutral calibration (blue LED $\rightarrow$ green LED).

### 6.2. Running the Python Applications from Source
1. **Clone the repository and create a virtual environment:**
   ```bash
   git clone https://github.com/YOUR_USERNAME/PosturaGuard-TinyML-T2T4.git
   cd PosturaGuard-TinyML-T2T4
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # Linux / macOS:
   source .venv/bin/activate
   ```
2. **Install dependencies:**
   ```bash
   pip install -r app_desktop/requirements.txt
   ```
3. **Launch the BLE Data Collection Tool (Extraction Phase):**
   ```bash
   python extraccion/recogida_datos_ble.py
   ```
4. **Launch the Real-Time Postural Monitor (Final Implementation):**
   ```bash
   python app_desktop/posturaguard_app.py
   ```
   > **Note:** The top toolbar supports three operating modes: **Bluetooth BLE** (wireless link to `PosturaGuard-T2T4`), **USB Serial** (wired telemetry at `115200 baud`), and **Simulator (no board)** to test the ergonomic state machine without physical hardware.

### 6.3. Building the Standalone Executable (`.exe`)
To rebuild the standalone Windows binary without requiring a local Python runtime:
```bash
pyinstaller --noconsole --onefile --name PosturaGuard app_desktop/posturaguard_app.py
```
The compiled executable will be generated at `dist/PosturaGuard.exe`.
   python -m venv .venv
   # En Windows:
   .venv\Scripts\activate
   # En Linux / macOS:
   source .venv/bin/activate
