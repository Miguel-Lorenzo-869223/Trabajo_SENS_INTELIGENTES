import asyncio
import csv
import os
import struct
import threading
import time
from collections import deque
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox

from bleak import BleakScanner, BleakClient
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# Configuración BLE (debe coincidir con el código de Arduino)
DEVICE_NAME = "PosturaBLE"
ACCEL_CHAR_UUID = "19B10001-E8F2-537E-4F6C-D104768A1214"

# Carpeta donde se guardarán los CSV para Edge Impulse
OUTPUT_DIR = "dataset_postura"
os.makedirs(OUTPUT_DIR, exist_ok=True)


class PostureCollectorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Recolector de Posturas BLE - Edge Impulse")
        self.root.geometry("950x650")
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # Estado BLE y grabación
        self.client = None
        self.is_connected = False
        self.is_recording = False
        self.csv_file = None
        self.csv_writer = None
        self.record_start_time = 0.0
        self.sample_count = 0

        # Buffers circulares para visualización en tiempo real (últimas 150 muestras = 3 segundos a 50Hz)
        self.max_points = 150
        self.data_x = deque([0.0] * self.max_points, maxlen=self.max_points)
        self.data_y = deque([0.0] * self.max_points, maxlen=self.max_points)
        self.data_z = deque([0.0] * self.max_points, maxlen=self.max_points)

        # Hilo dedicado para asyncio / bleak
        self.loop = asyncio.new_event_loop()
        self.ble_thread = threading.Thread(target=self._run_event_loop, daemon=True)
        self.ble_thread.start()

        self._build_ui()
        self._update_plot()

    def _run_event_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _build_ui(self):
        # --- PANEL SUPERIOR: CONEXIÓN BLE ---
        conn_frame = ttk.LabelFrame(self.root, text="1. Conexión Bluetooth (Arduino Nano 33 BLE)", padding=10)
        conn_frame.pack(fill="x", padx=15, pady=8)

        self.btn_connect = ttk.Button(conn_frame, text="Conectar a PosturaBLE", command=self.toggle_connection)
        self.btn_connect.pack(side="left", padx=5)

        self.lbl_status = ttk.Label(conn_frame, text="Estado: Desconectado", foreground="red",
                                    font=("Segoe UI", 10, "bold"))
        self.lbl_status.pack(side="left", padx=15)

        # --- PANEL INTERMEDIO: RECOGIDA DE DATOS ---
        rec_frame = ttk.LabelFrame(self.root, text="2. Configuración y Recogida de Muestras (CSV)", padding=10)
        rec_frame.pack(fill="x", padx=15, pady=8)

        ttk.Label(rec_frame, text="Etiqueta de postura:").grid(row=0, column=0, padx=5, pady=5, sticky="w")

        self.posture_var = tk.StringVar(value="correcto")
        postures = ["correcto", "agachado", "inclinado_derecha", "inclinado_izquierda"]
        self.combo_posture = ttk.Combobox(rec_frame, textvariable=self.posture_var, values=postures, state="readonly",
                                          width=22)
        self.combo_posture.grid(row=0, column=1, padx=5, pady=5)

        self.btn_record = ttk.Button(rec_frame, text="▶ Iniciar Grabación", command=self.toggle_recording,
                                     state="disabled")
        self.btn_record.grid(row=0, column=2, padx=15, pady=5)

        self.lbl_rec_info = ttk.Label(rec_frame, text="Muestras guardadas: 0 | Archivo: Ninguno", foreground="#333")
        self.lbl_rec_info.grid(row=0, column=3, padx=10, pady=5, sticky="w")

        # --- PANEL INFERIOR: VISUALIZACIÓN EN TIEMPO REAL ---
        viz_frame = ttk.LabelFrame(self.root, text="3. Visualización en Tiempo Real (Acelerómetro m/s²)", padding=10)
        viz_frame.pack(fill="both", expand=True, padx=15, pady=8)

        self.fig, self.ax = plt.subplots(figsize=(8, 4), dpi=100)
        self.line_x, = self.ax.plot(range(self.max_points), self.data_x, label="Eje X", color="#e74c3c", linewidth=1.5)
        self.line_y, = self.ax.plot(range(self.max_points), self.data_y, label="Eje Y", color="#2ecc71", linewidth=1.5)
        self.line_z, = self.ax.plot(range(self.max_points), self.data_z, label="Eje Z", color="#3498db", linewidth=1.5)

        self.ax.set_ylim(-15, 15)
        self.ax.set_ylabel("Aceleración (m/s²)")
        self.ax.set_xlabel("Muestras recientes (50 Hz)")
        self.ax.grid(True, linestyle="--", alpha=0.5)
        self.ax.legend(loc="upper right")
        self.fig.tight_layout()

        self.canvas = FigureCanvasTkAgg(self.fig, master=viz_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    # --- LÓGICA BLE ---
    def toggle_connection(self):
        if not self.is_connected:
            self.btn_connect.config(state="disabled")
            self.lbl_status.config(text="Estado: Buscando 'PosturaBLE'...", foreground="orange")
            asyncio.run_coroutine_threadsafe(self._connect_ble(), self.loop)
        else:
            asyncio.run_coroutine_threadsafe(self._disconnect_ble(), self.loop)

    async def _connect_ble(self):
        try:
            device = await BleakScanner.find_device_by_name(DEVICE_NAME, timeout=8.0)
            if not device:
                self.root.after(0, lambda: self._on_conn_error(
                    "No se encontró el dispositivo 'PosturaBLE'. Asegúrate de que tiene batería y está encendido."))
                return

            self.client = BleakClient(device, disconnected_callback=self._on_ble_disconnected)
            await self.client.connect()
            await self.client.start_notify(ACCEL_CHAR_UUID, self._notification_handler)

            self.is_connected = True
            self.root.after(0, self._on_conn_success)
        except Exception as e:
            self.root.after(0, lambda: self._on_conn_error(f"Error de conexión: {e}"))

    async def _disconnect_ble(self):
        if self.is_recording:
            self.root.after(0, self.stop_recording)
        if self.client and self.client.is_connected:
            await self.client.disconnect()
        self.is_connected = False
        self.root.after(0, self._reset_ui_disconnected)

    def _on_conn_success(self):
        self.lbl_status.config(text="Estado: Conectado (Recibiendo datos)", foreground="green")
        self.btn_connect.config(text="Desconectar", state="normal")
        self.btn_record.config(state="normal")

    def _on_conn_error(self, msg):
        self.lbl_status.config(text="Estado: Desconectado", foreground="red")
        self.btn_connect.config(text="Conectar a PosturaBLE", state="normal")
        messagebox.showwarning("Conexión BLE", msg)

    def _on_ble_disconnected(self, client):
        self.is_connected = False
        if self.is_recording:
            self.root.after(0, self.stop_recording)
        self.root.after(0, self._reset_ui_disconnected)

    def _reset_ui_disconnected(self):
        self.lbl_status.config(text="Estado: Desconectado", foreground="red")
        self.btn_connect.config(text="Conectar a PosturaBLE", state="normal")
        self.btn_record.config(text="▶ Iniciar Grabación", state="disabled")

    # --- RECEPCIÓN DE DATOS Y GUARDADO CSV ---
    def _notification_handler(self, sender, data):
        # Desempaquetar los 3 floats (12 bytes: '<fff' = little-endian 3 floats)
        if len(data) == 12:
            x, y, z = struct.unpack('<fff', data)

            # Actualizar buffers de la gráfica
            self.data_x.append(x)
            self.data_y.append(y)
            self.data_z.append(z)

            # Si está grabando, escribir fila en el CSV
            if self.is_recording and self.csv_writer:
                timestamp_ms = int((time.time() - self.record_start_time) * 1000)
                self.csv_writer.writerow([timestamp_ms, round(x, 4), round(y, 4), round(z, 4)])
                self.sample_count += 1

    def toggle_recording(self):
        if not self.is_recording:
            self.start_recording()
        else:
            self.stop_recording()

    def start_recording(self):
        label = self.posture_var.get()
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        # Formato de nombre recomendado por Edge Impulse: <etiqueta>.<id>.csv
        filename = f"{label}.{timestamp_str}.csv"
        filepath = os.path.join(OUTPUT_DIR, filename)

        self.csv_file = open(filepath, mode="w", newline="", encoding="utf-8")
        self.csv_writer = csv.writer(self.csv_file)
        # Cabecera estándar para Edge Impulse
        self.csv_writer.writerow(["timestamp", "accX", "accY", "accZ"])

        self.record_start_time = time.time()
        self.sample_count = 0
        self.is_recording = True

        self.combo_posture.config(state="disabled")
        self.btn_record.config(text="⏹ Parar Grabación")
        self.lbl_rec_info.config(text=f"Grabando [{label}] -> {filename}", foreground="#c0392b")

    def stop_recording(self):
        self.is_recording = False
        if self.csv_file:
            self.csv_file.close()
            self.csv_file = None
            self.csv_writer = None

        self.combo_posture.config(state="readonly")
        self.btn_record.config(text="▶ Iniciar Grabación")
        self.lbl_rec_info.config(
            text=f"Guardado OK ({self.sample_count} muestras). Listo para la siguiente.",
            foreground="green"
        )

    # --- ACTUALIZACIÓN DE LA GRÁFICA ---
    def _update_plot(self):
        self.line_x.set_ydata(self.data_x)
        self.line_y.set_ydata(self.data_y)
        self.line_z.set_ydata(self.data_z)

        if self.is_recording:
            self.lbl_rec_info.config(text=f"Grabando [{self.posture_var.get()}] | Muestras: {self.sample_count}")

        self.canvas.draw_idle()
        # Refrescar gráfica cada 40 ms (~25 FPS) para fluidez sin saturar CPU
        self.root.after(40, self._update_plot)

    def on_close(self):
        if self.is_recording:
            self.stop_recording()
        if self.is_connected:
            asyncio.run_coroutine_threadsafe(self._disconnect_ble(), self.loop)
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = PostureCollectorApp(root)
    root.mainloop()