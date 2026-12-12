# 🧭 PosturaGuard TinyML — Monitor Postural Dorsal (T2–T4) con Inferencia Embebida y BLE

[![Arduino](https://img.shields.io/badge/Hardware-Arduino%20Nano%2033%20BLE-00979D?logo=arduino&logoColor=white)](https://docs.arduino.cc/hardware/nano-33-ble)
[![Edge Impulse](https://img.shields.io/badge/TinyML-Edge%20Impulse-2563EB)](https://edgeimpulse.com/)
[![Language](https://img.shields.io/badge/Language-C%2B%2B%20%2F%20Python-00599C?logo=cplusplus&logoColor=white)](https://isocpp.org/)
[![Bluetooth](https://img.shields.io/badge/Connectivity-Bluetooth%20Low%20Energy-0082FC?logo=bluetooth&logoColor=white)](https://www.bluetooth.com/)
[![University](https://img.shields.io/badge/UNIZAR-EINA%20%7C%20M%C3%A1ster%20Ing.%20Electr%C3%B3nica-8B0000)](https://eina.unizar.es/)

## 🎓 Contexto Académico

- **Institución:** Escuela de Ingeniería y Arquitectura (**EINA**) — **Universidad de Zaragoza (UNIZAR)**
- **Titulación:** Máster Universitario en Ingeniería Electrónica (*Master's Degree in Electronic Engineering*)
- **Asignatura:** Sensores Inteligentes (*Smart Sensors*)
- **Manuscrito Científico (Formato IEEE):** [Ver artículo en Overleaf / PDF](./paper_ieee/main.pdf)

---

## 📋 Descripción General del Proyecto

**PosturaGuard** es un sistema *wearable* de ultra bajo consumo diseñado para la detección postural en tiempo real sobre el segmento torácico superior (**T2–T4**) mediante **TinyML** ejecutado localmente en un **Arduino Nano 33 BLE** (ARM Cortex-M4F a 64 MHz), fundamentado en los criterios biomecánicos clínicos **RULA** y **LUBA** y conectado por **Bluetooth Low Energy (BLE)** a una aplicación de escritorio en Python (`PosturaGuard.exe`).

---

## 1. Fundamentación Biomecánica y Decisiones de Diseño

Basado en el marco clínico de **Cerqueira et al. (IEEE Access, 2020)** y los estándares ergonómicos **RULA** y **LUBA**:
- **Emplazamiento T2–T4:** Captura simultáneamente la flexión anterior cifótica en el plano sagital ($\alpha_s > 20^\circ$) y la inclinación lateral en el plano coronal ($|\alpha_c| > 10^\circ$) con un único sensor.
- **Uso exclusivo de acelerómetro triaxial (50 Hz):**
  - Se descarta el **giroscopio** para evitar deriva angular acumulativa (*drift*) en sesiones prolongadas.
  - Se descarta el **magnetómetro** para inmunidad frente a estructuras metálicas y equipos informáticos de oficina, reduciendo además el consumo energético.
  - Se descarta la **FFT** porque la postura humana es un fenómeno cuasiestático dominado por la proyección del vector gravedad; el bloque **Raw Data** conserva los valores exactos en $\text{m/s}^2$.
  - Se descarta **1D-CNN** frente a **MLP cuantizado (`int8`)**, logrando $100\%$ de exactitud en test con solo **1,7 KB de RAM** y **1 ms** de inferencia.

---

## 2. Recogida de Datos Inalámbrica (`extraccion/`)

Se desarrolló una herramienta dedicada en Python (`PosturaBLE`) conectada por Bluetooth Low Energy al Arduino Nano 33 BLE para registrar muestras triaxiales a **50 Hz** sin cables que alterasen la postura natural del usuario, acumulando **10 minutos y 30 segundos** (31.500 muestras) repartidos en 4 clases: `correcto`, `agachado`, `inclinado_derecha` e `inclinado_izquierda`.

<p align="center">
  <img src="images/fig1_recogida_ble.png" alt="Plataforma de recogida inalámbrica por Bluetooth Low Energy" width="800"/>
</p>

---

## 3. Entrenamiento y Resultados en Edge Impulse (`analisis/`)

- **Ventana temporal:** `1.500 ms` (75 muestras $\times$ 3 ejes = **225 características**), *stride* de `200 ms`, frecuencia `50 Hz`.
- **Arquitectura MLP:** `Input (225)` $\rightarrow$ `Dense (50, ReLU)` $\rightarrow$ `Dense (10, ReLU)` $\rightarrow$ `Output (4, Softmax)`.
- **Entrenamiento:** `30 ciclos`, *learning rate* `0.0005`, partición `80% entrenamiento / 20% prueba`.

<p align="center">
  <img src="images/fig3_impulse_design.png" alt="Edge Impulse Pipeline Configuration" width="800"/>
</p>

<p align="center">
  <img src="images/fig4_nn_architecture.png" alt="Arquitectura de la Red Neuronal MLP" width="550"/>
</p>

### Compilación embebida (EON™ Compiler `int8`)

| Métrica | Valor Obtenido |
| :--- | :---: |
| **Exactitud en Validación** | **98,7 %** (`Loss: 0.03`, `AUC: 1.00`) |
| **Exactitud en Test independiente** | **100,0 %** (`F1-score: 1.00` en las 4 clases) |
| **Tiempo de inferencia en placa** | **1 ms** |
| **Consumo de RAM (pico)** | **1,7 KB** |
| **Consumo de Flash** | **25,7 KB** |

<table>
  <tr>
    <th align="center">Matriz de Validación (98,7%)</th>
    <th align="center">Matriz de Test (100,0%)</th>
    <th align="center">Rendimiento On-Device</th>
  </tr>
  <tr>
    <td align="center"><img src="images/fig5_validation_matrix.png" alt="Matriz de Validación" width="280"/></td>
    <td align="center"><img src="images/fig6_test_matrix.png" alt="Matriz de Test" width="280"/></td>
    <td align="center"><img src="images/fig7_data_explorer_perf.png" alt="Data Explorer y Rendimiento" width="280"/></td>
  </tr>
</table>

---

## 4. Firmware Embebido y Lógica Ergonómica (`implementacion_final/`)

El firmware `posturaguard_t2t4_ble.ino` ejecuta localmente la clasificación cada `400 ms` e incorpora:
1. **Autocalibración rápida (`2 s`, comando `RECAL`):** Compensa la colocación de la prenda y el cambio entre estar sentado y de pie ($\pm 2,5\;\text{m/s}^2$).
2. **Suavizado EMA ($\alpha = 0,65$) + Desempate físico simétrico + Histéresis ($3$ lecturas $\ge 0,72$):** Elimina rebotes en transiciones posturales.
3. **Control ergonómico de fatiga:**
   - Alerta visual, sonora y LED rojo tras mantener `agachado` durante **$T_{\text{max}} = 5,0\;\text{s}$**.
   - Aviso de **descanso obligatorio** tras acumular **$6$ episodios** (`1` alerta inicial + `5` recaídas), reiniciable tras `15 s` en postura recta.
4. **Protocolo BLE GATT (`PosturaGuard-T2T4`):**
   - Servicio: `19B10000-E8F2-537E-4F6C-D104768A1214`
   - Telemetría (`Notify`, `19B10001-...`): `estado,confianza,t_agachado_s,episodios,alerta,descanso`
   - Configuración (`Write`, `19B10002-...`): `SET_T:<seg>`, `SET_EP:<num>`, `RESET`, `RECAL`

---

## 5. Aplicación Gráfica de Escritorio (`app_desktop/`)

Aplicación desarrollada en Python (`Tkinter` + `bleak` + `pyserial`) y empaquetada como ejecutable autónomo (`PosturaGuard.exe`) mediante **PyInstaller**:

<table>
  <tr>
    <th align="center">Postura Correcta (96,7%)</th>
    <th align="center">Inclinación Izquierda (94,5%)</th>
  </tr>
  <tr>
    <td align="center"><img src="images/fig8_app_correcto.png" alt="Postura Correcta" width="420"/></td>
    <td align="center"><img src="images/fig9_app_izquierda.png" alt="Inclinación Izquierda" width="420"/></td>
  </tr>
  <tr>
    <th align="center">Inclinación Derecha (99,4%)</th>
    <th align="center">Agachado / Encorvado (99,6%)</th>
  </tr>
  <tr>
    <td align="center"><img src="images/fig10_app_derecha.png" alt="Inclinación Derecha" width="420"/></td>
    <td align="center"><img src="images/fig11_app_agachado.png" alt="Agachado / Encorvado" width="420"/></td>
  </tr>
</table>

---

## 6. Guía de Despliegue y Ejecución

El repositorio permite reproducir tanto la parte embebida en el microcontrolador como las herramientas de adquisición y monitorización en PC.

### 6.1. Despliegue del Firmware Embebido (`Arduino Nano 33 BLE`)
1. **Requisitos de entorno:**
   - **Arduino IDE 2.x** con el núcleo *Arduino Mbed OS Nano Boards* instalado.
   - Librerías requeridas: `Arduino_LSM9DS1`, `ArduinoBLE` y la librería exportada de Edge Impulse (`ei-posturaguard-arduino-1.0.x.zip` mediante *Sketch $\rightarrow$ Include Library $\rightarrow$ Add .ZIP Library*).
2. **Carga en placa:**
   - Abrir `implementacion_final/firmware_arduino/posturaguard_t2t4_ble.ino`.
   - Seleccionar placa **Arduino Nano 33 BLE** y el puerto COM correspondiente, y pulsar **Upload**.
   - Al arrancar, mantener la espalda erguida durante **2 segundos** mientras completa la autocalibración inicial (LED azul $\rightarrow$ LED verde).

### 6.2. Ejecución de las Aplicaciones Python desde Código Fuente
1. **Clonar el repositorio y crear un entorno virtual:**
   ```bash
   git clone [https://github.com/TU_USUARIO/PosturaGuard-TinyML-T2T4.git](https://github.com/TU_USUARIO/PosturaGuard-TinyML-T2T4.git)
   cd PosturaGuard-TinyML-T2T4
   python -m venv .venv
   # En Windows:
   .venv\Scripts\activate
   # En Linux / macOS:
   source .venv/bin/activate
