# PosturaGuard TinyML — Monitor Postural Dorsal (T2–T4) con BLE y App de Escritorio

Sistema *wearable* de bajo consumo para la detección postural en tiempo real sobre el segmento torácico superior (**T2–T4**) mediante **TinyML** ejecutado localmente en un **Arduino Nano 33 BLE** (ARM Cortex-M4F a 64 MHz), fundamentado en los criterios biomecánicos clínicos **RULA** y **LUBA** y conectado por **Bluetooth Low Energy (BLE)** a una aplicación de escritorio en Python (`PosturaGuard.exe`).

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

## 2. Recogida de Datos Inalámbrica (`datos/`)

Se desarrolló una herramienta dedicada en Python (`PosturaBLE`) conectada por Bluetooth Low Energy al Arduino Nano 33 BLE para registrar muestras triaxiales a **50 Hz** sin cables que alterasen la postura natural del usuario, acumulando **10 minutos y 30 segundos** (31.500 muestras) repartidos en 4 clases: `correcto`, `agachado`, `inclinado_derecha` e `inclinado_izquierda`.

![Plataforma de recogida BLE](docs/images/fig1_recogida_ble.png)

---

## 3. Entrenamiento y Resultados en Edge Impulse (`analisis/`)

- **Ventana temporal:** `1.500 ms` (75 muestras $\times$ 3 ejes = **225 características**), *stride* de `200 ms`, frecuencia `50 Hz`.
- **Arquitectura MLP:** `Input (225)` $\rightarrow$ `Dense (50, ReLU)` $\rightarrow$ `Dense (10, ReLU)` $\rightarrow$ `Output (4, Softmax)`.
- **Entrenamiento:** `30 ciclos`, *learning rate* `0.0005`, partición `80% entrenamiento / 20% prueba`.
- **Compilación embebida (EON™ Compiler `int8`):**

| Métrica | Valor Obtenido |
| :--- | :---: |
| **Exactitud en Validación** | **98,7 %** (`Loss: 0.03`, `AUC: 1.00`) |
| **Exactitud en Test independiente** | **100,0 %** (`F1-score: 1.00` en las 4 clases) |
| **Tiempo de inferencia en placa** | **1 ms** |
| **Consumo de RAM (pico)** | **1,7 KB** |
| **Consumo de Flash** | **25,7 KB** |

| Matriz de Validación (98,7%) | Matriz de Test (100,0%) | Rendimiento On-Device |
| :---: | :---: | :---: |
| ![Validación](docs/images/fig5_validation_matrix.png) | ![Test](docs/images/fig6_test_matrix.png) | ![On-Device](docs/images/fig7_data_explorer_perf.png) |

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

| Postura Correcta (96,7%) | Inclinación Izquierda (94,5%) | Inclinación Derecha (99,4%) | Agachado / Encorvado (99,6%) |
| :---: | :---: | :---: | :---: |
| ![Correcto](docs/images/fig8_app_correcto.png) | ![Izquierda](docs/images/fig9_app_izquierda.png) | ![Derecha](docs/images/fig10_app_derecha.png) | ![Agachado](docs/images/fig11_app_agachado.png) |

### Ejecución desde código fuente
```bash
pip install -r app_desktop/requirements.txt
python app_desktop/posturaguard_app.py
