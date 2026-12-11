import asyncio
import csv
import queue
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

try:
    import serial
    import serial.tools.list_ports
    HAS_SERIAL = True
except ImportError:
    HAS_SERIAL = False

try:
    from bleak import BleakClient, BleakScanner
    HAS_BLE = True
except ImportError:
    HAS_BLE = False

# UUIDs idénticos a los del firmware Arduino Nano 33 BLE
BLE_DEVICE_NAME = "PosturaGuard-T2T4"
UUID_POSTURA_CHAR = "19B10001-E8F2-537E-4F6C-D104768A1214"
UUID_CONFIG_CHAR  = "19B10002-E8F2-537E-4F6C-D104768A1214"


class PosturaGuardApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PosturaGuard T2-T4 | Monitor Ergonómico TinyML (BLE / USB)")
        self.geometry("1060x700")
        self.minsize(980, 640)
        self.configure(bg="#0f172a")

        # Colas seguras entre hilos (BLE / Serial / Simulador <-> Interfaz)
        self.data_queue = queue.Queue()
        self.cmd_queue = queue.Queue()

        # Estado de conexión
        self.connected = False
        self.stop_event = threading.Event()
        self.worker_thread = None
        self.conn_mode = tk.StringVar(value="BLE" if HAS_BLE else "SIM")

        # Parámetros configurables por el usuario
        self.var_max_seg = tk.DoubleVar(value=5.0)       # Tiempo máx. agachado (s)
        self.var_max_episodios = tk.IntVar(value=6)      # 1 aviso + 5 recaídas
        self.var_sonido = tk.BooleanVar(value=True)
        self.var_popup_descanso = tk.BooleanVar(value=True)
        self.var_sim_postura = tk.StringVar(value="correcto")

        # Estado actual recibido
        self.estado_actual = "correcto"
        self.confianza_actual = 100.0
        self.t_agachado_actual = 0.0
        self.episodios_actual = 0
        self.alerta_previa = False
        self.descanso_previo = False
        self.historial = []

        self._configurar_estilos()
        self._construir_ui()
        self.after(100, self._procesar_cola)

    def _configurar_estilos(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#0f172a")
        style.configure("Card.TFrame", background="#1e293b", relief="flat")
        style.configure("TLabel", background="#1e293b", foreground="#f8fafc", font=("Segoe UI", 10))
        style.configure("Header.TLabel", background="#0f172a", foreground="#f8fafc", font=("Segoe UI", 16, "bold"))
        style.configure("SubHeader.TLabel", background="#0f172a", foreground="#94a3b8", font=("Segoe UI", 9))
        style.configure("CardTitle.TLabel", background="#1e293b", foreground="#38bdf8", font=("Segoe UI", 11, "bold"))
        style.configure("BigState.TLabel", background="#1e293b", foreground="#22c55e", font=("Segoe UI", 22, "bold"))
        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=6)
        style.configure("TCheckbutton", background="#1e293b", foreground="#f8fafc", font=("Segoe UI", 10))
        style.configure("TRadiobutton", background="#1e293b", foreground="#f8fafc", font=("Segoe UI", 10))

    def _construir_ui(self):
        # --- CABECERA ---
        top = ttk.Frame(self)
        top.pack(fill="x", padx=18, pady=(14, 8))

        ttk.Label(top, text="PosturaGuard TinyML — Monitor Postural Dorsal (T2–T4)", style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            top,
            text="Inferencia embebida en Arduino Nano 33 BLE (50 Hz) | Control Ergonómico en Tiempo Real",
            style="SubHeader.TLabel",
        ).pack(anchor="w")

        # --- BARRA DE CONEXIÓN ---
        conn_card = ttk.Frame(self, style="Card.TFrame", padding=12)
        conn_card.pack(fill="x", padx=18, pady=6)

        ttk.Label(conn_card, text="Modo de enlace:", font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(conn_card, text="Bluetooth BLE", variable=self.conn_mode, value="BLE").pack(side="left", padx=6)
        ttk.Radiobutton(conn_card, text="USB Serial", variable=self.conn_mode, value="SERIAL").pack(side="left", padx=6)
        ttk.Radiobutton(conn_card, text="Simulador (sin placa)", variable=self.conn_mode, value="SIM").pack(side="left", padx=6)

        self.combo_puertos = ttk.Combobox(conn_card, width=16, state="readonly")
        self.combo_puertos.pack(side="left", padx=(12, 4))
        self._refrescar_puertos()

        ttk.Button(conn_card, text="↻", width=3, command=self._refrescar_puertos).pack(side="left", padx=2)

        self.btn_conectar = ttk.Button(conn_card, text="Conectar", command=self._toggle_conexion)
        self.btn_conectar.pack(side="left", padx=10)

        self.lbl_status_conn = tk.Label(
            conn_card, text="● DESCONECTADO", bg="#1e293b", fg="#ef4444", font=("Segoe UI", 10, "bold")
        )
        self.lbl_status_conn.pack(side="right", padx=6)

        # --- CONTENEDOR CENTRAL (2 COLUMNAS) ---
        main_grid = ttk.Frame(self)
        main_grid.pack(fill="both", expand=True, padx=18, pady=6)
        main_grid.columnconfigure(0, weight=3)
        main_grid.columnconfigure(1, weight=2)
        main_grid.rowconfigure(0, weight=1)

        # === COLUMNA IZQUIERDA: VISUALIZACIÓN EN TIEMPO REAL ===
        left_card = ttk.Frame(main_grid, style="Card.TFrame", padding=16)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        ttk.Label(left_card, text="1. ESTADO POSTURAL Y BIOMECÁNICA EN VIVO", style="CardTitle.TLabel").pack(anchor="w")

        self.lbl_postura = ttk.Label(left_card, text="POSTURA CORRECTA", style="BigState.TLabel")
        self.lbl_postura.pack(anchor="w", pady=(8, 0))

        self.lbl_confianza = ttk.Label(left_card, text="Confianza del modelo MLP (int8): 100.0 %", foreground="#94a3b8")
        self.lbl_confianza.pack(anchor="w", pady=(0, 10))

        # Canvas gráfico con silueta sagital y coronal
        self.canvas = tk.Canvas(left_card, height=230, bg="#0f172a", highlightthickness=1, highlightbackground="#334155")
        self.canvas.pack(fill="x", pady=6)
        self._dibujar_silueta("correcto")

        # Barra de tiempo encorvado
        bar_frame = ttk.Frame(left_card, style="Card.TFrame")
        bar_frame.pack(fill="x", pady=(10, 4))
        self.lbl_tiempo = ttk.Label(bar_frame, text="Tiempo continuo encorvado: 0.0 s / 5.0 s", font=("Segoe UI", 10, "bold"))
        self.lbl_tiempo.pack(anchor="w")

        self.prog_tiempo = ttk.Progressbar(left_card, orient="horizontal", mode="determinate", maximum=100)
        self.prog_tiempo.pack(fill="x", pady=(2, 10))

        # Indicador de episodios acumulados (1 + 5 recaídas)
        self.lbl_episodios = ttk.Label(
            left_card, text="Episodios > umbral antes de descanso: 0 / 6", font=("Segoe UI", 10, "bold")
        )
        self.lbl_episodios.pack(anchor="w")

        self.frame_bloques = ttk.Frame(left_card, style="Card.TFrame")
        self.frame_bloques.pack(fill="x", pady=6)
        self.bloques_labels = []
        self._reconstruir_bloques_episodios()

        # Banner de alerta activa
        self.banner_alerta = tk.Label(
            left_card,
            text="✔ Postura saludable. Sin alertas activas.",
            bg="#14532d",
            fg="#bbf7d0",
            font=("Segoe UI", 11, "bold"),
            pady=10,
        )
        self.banner_alerta.pack(fill="x", pady=(8, 0))

        # === COLUMNA DERECHA: PARÁMETROS CONFIGURABLES + LOG ===
        right_col = ttk.Frame(main_grid)
        right_col.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right_col.rowconfigure(1, weight=1)
        right_col.columnconfigure(0, weight=1)

        # Card de parámetros editables
        cfg_card = ttk.Frame(right_col, style="Card.TFrame", padding=16)
        cfg_card.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        ttk.Label(cfg_card, text="2. CONFIGURACIÓN Y CONTROL EN VIVO", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 8))

        # Control 1: Segundos agachado
        f1 = ttk.Frame(cfg_card, style="Card.TFrame")
        f1.pack(fill="x", pady=4)
        ttk.Label(f1, text="Tiempo máx. agachado (s):").pack(side="left")
        ttk.Spinbox(f1, from_=1.0, to=60.0, increment=0.5, textvariable=self.var_max_seg, width=7).pack(side="right")

        # Control 2: Episodios antes de descanso
        f2 = ttk.Frame(cfg_card, style="Card.TFrame")
        f2.pack(fill="x", pady=4)
        ttk.Label(f2, text="Episodios antes de descanso:").pack(side="left")
        ttk.Spinbox(
            f2, from_=1, to=20, increment=1, textvariable=self.var_max_episodios, width=7, command=self._reconstruir_bloques_episodios
        ).pack(side="right")

        # Checkboxes de aviso
        ttk.Checkbutton(cfg_card, text="Activar aviso sonoro (pitido)", variable=self.var_sonido).pack(anchor="w", pady=(6, 2))
        ttk.Checkbutton(cfg_card, text="Mostrar ventana emergente de descanso", variable=self.var_popup_descanso).pack(anchor="w", pady=2)

        # Botones de acción (Aplicar, Reiniciar Contadores, Recalibrar Postura)
        btn_row = ttk.Frame(cfg_card, style="Card.TFrame")
        btn_row.pack(fill="x", pady=(10, 4))
        ttk.Button(btn_row, text="Aplicar Parámetros", command=self._aplicar_parametros).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ttk.Button(btn_row, text="Reiniciar Contadores", command=self._resetear_contadores).pack(side="left", expand=True, fill="x", padx=(4, 0))

        ttk.Button(
            cfg_card,
            text="Recalibrar Postura Recta (Sentado / De pie)",
            command=self._recalibrar_placa,
        ).pack(fill="x", pady=(4, 4))

        # Controles rápidos si está en Modo Simulador
        sim_box = ttk.Frame(cfg_card, style="Card.TFrame")
        sim_box.pack(fill="x", pady=(6, 0))
        ttk.Label(sim_box, text="Prueba rápida (Modo Simulador):", foreground="#94a3b8", font=("Segoe UI", 9)).pack(anchor="w")
        sim_btns = ttk.Frame(sim_box, style="Card.TFrame")
        sim_btns.pack(fill="x", pady=2)
        for etiqueta, val in [("Recto", "correcto"), ("Agachado", "agachado"), ("Der.", "inclinado_derecha"), ("Izq.", "inclinado_izquierda")]:
            ttk.Button(sim_btns, text=etiqueta, width=8, command=lambda v=val: self.var_sim_postura.set(v)).pack(side="left", padx=2)

        # Card de Registro / Historial
        log_card = ttk.Frame(right_col, style="Card.TFrame", padding=14)
        log_card.grid(row=1, column=0, sticky="nsew")

        log_hdr = ttk.Frame(log_card, style="Card.TFrame")
        log_hdr.pack(fill="x")
        ttk.Label(log_hdr, text="3. HISTORIAL DE EVENTOS Y ALERTAS", style="CardTitle.TLabel").pack(side="left")
        ttk.Button(log_hdr, text="Exportar CSV", command=self._exportar_csv).pack(side="right")

        self.txt_log = tk.Text(log_card, height=9, bg="#0f172a", fg="#e2e8f0", font=("Consolas", 9), relief="flat")
        self.txt_log.pack(fill="both", expand=True, pady=(8, 0))
        self._log("Sistema listo. Selecciona Bluetooth BLE, USB Serial o Simulador y pulsa Conectar.")

    def _reconstruir_bloques_episodios(self):
        for w in self.frame_bloques.winfo_children():
            w.destroy()
        self.bloques_labels.clear()
        total = max(1, int(self.var_max_episodios.get()))
        for i in range(total):
            lbl = tk.Label(
                self.frame_bloques,
                text=f"Ep {i+1}",
                bg="#334155",
                fg="#cbd5e1",
                font=("Segoe UI", 9, "bold"),
                width=5,
                pady=4,
            )
            lbl.pack(side="left", padx=2, expand=True, fill="x")
            self.bloques_labels.append(lbl)
        self._actualizar_bloques_visual(self.episodios_actual)

    def _actualizar_bloques_visual(self, episodios):
        total = len(self.bloques_labels)
        for idx, lbl in enumerate(self.bloques_labels):
            if idx < episodios:
                lbl.configure(bg="#dc2626" if episodios >= total else "#f59e0b", fg="#ffffff")
            else:
                lbl.configure(bg="#334155", fg="#cbd5e1")

    def _dibujar_silueta(self, estado):
        self.canvas.delete("all")
        w = self.canvas.winfo_width() or 520
        cx_sag = w * 0.28
        cx_cor = w * 0.72
        base_y = 190

        self.canvas.create_text(cx_sag, 18, text="Plano Sagital (Flexión αs)", fill="#94a3b8", font=("Segoe UI", 9, "bold"))
        self.canvas.create_text(cx_cor, 18, text="Plano Coronal (Lateral αc)", fill="#94a3b8", font=("Segoe UI", 9, "bold"))

        self.canvas.create_line(cx_sag, 38, cx_sag, base_y, fill="#475569", dash=(4, 4))
        self.canvas.create_line(cx_cor, 38, cx_cor, base_y, fill="#475569", dash=(4, 4))

        color = "#22c55e"
        dx_sag, dy_sag = 0, -115
        dx_cor, dy_cor = 0, -115
        angulo_txt = "αs ≈ 0° | αc ≈ 0° (Rango ergonómico seguro)"

        if estado == "agachado":
            color = "#ef4444"
            dx_sag, dy_sag = -55, -95
            angulo_txt = "αs > 20° (Flexión dorsal / Encorvado)"
        elif estado == "inclinado_derecha":
            color = "#38bdf8"
            dx_cor, dy_cor = 48, -102
            angulo_txt = "αc > +10° (Inclinación lateral derecha)"
        elif estado == "inclinado_izquierda":
            color = "#38bdf8"
            dx_cor, dy_cor = -48, -102
            angulo_txt = "αc < -10° (Inclinación lateral izquierda)"

        hx_s, hy_s = cx_sag + dx_sag, base_y + dy_sag
        self.canvas.create_line(cx_sag, base_y, hx_s, hy_s, fill=color, width=8, capstyle="round")
        self.canvas.create_oval(hx_s - 14, hy_s - 30, hx_s + 14, hy_s - 2, outline=color, width=3)
        tx_s, ty_s = cx_sag + dx_sag * 0.72, base_y + dy_sag * 0.72
        self.canvas.create_oval(tx_s - 6, ty_s - 6, tx_s + 6, ty_s + 6, fill="#facc15", outline="#0f172a")

        hx_c, hy_c = cx_cor + dx_cor, base_y + dy_cor
        self.canvas.create_line(cx_cor, base_y, hx_c, hy_c, fill=color, width=8, capstyle="round")
        self.canvas.create_oval(hx_c - 14, hy_c - 30, hx_c + 14, hy_c - 2, outline=color, width=3)
        tx_c, ty_c = cx_cor + dx_cor * 0.72, base_y + dy_cor * 0.72
        self.canvas.create_oval(tx_c - 6, ty_c - 6, tx_c + 6, ty_c + 6, fill="#facc15", outline="#0f172a")

        self.canvas.create_text(w * 0.5, 214, text=angulo_txt, fill="#e2e8f0", font=("Segoe UI", 9, "bold"))

    def _refrescar_puertos(self):
        if HAS_SERIAL:
            puertos = [p.device for p in serial.tools.list_ports.comports()]
            self.combo_puertos["values"] = puertos if puertos else ["Sin puertos"]
            self.combo_puertos.current(0)
        else:
            self.combo_puertos["values"] = ["pyserial no inst."]
            self.combo_puertos.current(0)

    def _toggle_conexion(self):
        if not self.connected:
            self.stop_event.clear()
            modo = self.conn_mode.get()
            if modo == "BLE":
                if not HAS_BLE:
                    messagebox.showerror("Falta librería", "Instala bleak con: pip install bleak")
                    return
                self.worker_thread = threading.Thread(target=self._run_ble_loop, daemon=True)
            elif modo == "SERIAL":
                if not HAS_SERIAL:
                    messagebox.showerror("Falta librería", "Instala pyserial con: pip install pyserial")
                    return
                puerto = self.combo_puertos.get()
                self.worker_thread = threading.Thread(target=self._run_serial_loop, args=(puerto,), daemon=True)
            else:
                self.worker_thread = threading.Thread(target=self._run_sim_loop, daemon=True)

            self.connected = True
            self.btn_conectar.configure(text="Desconectar")
            self.lbl_status_conn.configure(text=f"● CONECTADO ({modo})", fg="#22c55e")
            self.worker_thread.start()
            self._log(f"Iniciando conexión en modo {modo}...")
        else:
            self.stop_event.set()
            self.connected = False
            self.btn_conectar.configure(text="Conectar")
            self.lbl_status_conn.configure(text="● DESCONECTADO", fg="#ef4444")
            self._log("Conexión detenida por el usuario.")

    # --- HILO 1: BLUETOOTH LOW ENERGY (BLEAK) ---
    def _run_ble_loop(self):
        async def ble_task():
            self.data_queue.put(("LOG", f"Buscando dispositivo BLE '{BLE_DEVICE_NAME}'..."))
            device = await BleakScanner.find_device_by_name(BLE_DEVICE_NAME, timeout=8.0)
            if not device:
                self.data_queue.put(("LOG", "No se encontró PosturaGuard-T2T4. Revisa que el Arduino esté encendido."))
                self.data_queue.put(("DISCONNECT", None))
                return

            async with BleakClient(device) as client:
                self.data_queue.put(("LOG", f"Conectado por BLE a {device.address}"))

                def on_notify(_, data):
                    linea = data.decode("utf-8", errors="ignore").strip()
                    self.data_queue.put(("TRAMA", linea))

                await client.start_notify(UUID_POSTURA_CHAR, on_notify)

                while not self.stop_event.is_set() and client.is_connected:
                    try:
                        cmd = self.cmd_queue.get_nowait()
                        await client.write_gatt_char(UUID_CONFIG_CHAR, cmd.encode("utf-8"))
                        self.data_queue.put(("LOG", f"Comando enviado por BLE -> {cmd}"))
                    except queue.Empty:
                        pass
                    except Exception as e:
                        self.data_queue.put(("LOG", f"Aviso envío BLE: {e}"))
                    await asyncio.sleep(0.1)

        try:
            asyncio.run(ble_task())
        except Exception as e:
            self.data_queue.put(("LOG", f"Error BLE: {e}"))
            self.data_queue.put(("DISCONNECT", None))

    # --- HILO 2: PUERTO SERIE USB ---
    def _run_serial_loop(self, puerto):
        try:
            with serial.Serial(puerto, 115200, timeout=0.2) as ser:
                self.data_queue.put(("LOG", f"Puerto serie {puerto} abierto a 115200 baudios."))
                while not self.stop_event.is_set():
                    while not self.cmd_queue.empty():
                        cmd = self.cmd_queue.get_nowait()
                        ser.write((cmd + "\n").encode("utf-8"))
                        self.data_queue.put(("LOG", f"Comando enviado por USB -> {cmd}"))

                    linea = ser.readline().decode("utf-8", errors="ignore").strip()
                    if not linea:
                        continue
                    if linea.startswith("#"):
                        self.data_queue.put(("LOG", f"Arduino: {linea[1:].strip()}"))
                    elif not linea.startswith("estado"):
                        self.data_queue.put(("TRAMA", linea))
        except Exception as e:
            self.data_queue.put(("LOG", f"Error Serial: {e}"))
            self.data_queue.put(("DISCONNECT", None))

    # --- HILO 3: SIMULADOR INTERACTIVO ---
    def _run_sim_loop(self):
        self.data_queue.put(("LOG", "Modo Simulador activo. Usa los botones de prueba o cambia los umbrales."))
        inicio_agachado = None
        alerta_disparada = False
        episodios = 0
        descanso = False

        while not self.stop_event.is_set():
            while not self.cmd_queue.empty():
                cmd = self.cmd_queue.get_nowait()
                if cmd == "RESET":
                    episodios = 0
                    descanso = False
                    inicio_agachado = None
                    alerta_disparada = False
                    self.data_queue.put(("LOG", "Contadores reiniciados en simulador."))
                elif cmd == "RECAL":
                    self.data_queue.put(("LOG", "Recalibración simulada completada."))

            est = self.var_sim_postura.get()
            max_t = float(self.var_max_seg.get())
            max_ep = int(self.var_max_episodios.get())
            ahora = time.time()
            t_ag = 0.0

            if est == "agachado" and not descanso:
                if inicio_agachado is None:
                    inicio_agachado = ahora
                    alerta_disparada = False
                t_ag = ahora - inicio_agachado
                if t_ag >= max_t and not alerta_disparada:
                    alerta_disparada = True
                    episodios += 1
                    if episodios >= max_ep:
                        descanso = True
            elif est == "correcto":
                inicio_agachado = None
                alerta_disparada = False
            else:
                inicio_agachado = None

            trama = f"{est},96.8,{t_ag:.1f},{episodios},{1 if alerta_disparada else 0},{1 if descanso else 0}"
            self.data_queue.put(("TRAMA", trama))
            time.sleep(0.4)

    # --- PROCESAMIENTO EN INTERFAZ GRÁFICA ---
    def _procesar_cola(self):
        try:
            while True:
                tipo, payload = self.data_queue.get_nowait()
                if tipo == "LOG":
                    self._log(payload)
                elif tipo == "DISCONNECT":
                    if self.connected:
                        self._toggle_conexion()
                elif tipo == "TRAMA":
                    self._actualizar_dashboard(payload)
        except queue.Empty:
            pass
        self.after(100, self._procesar_cola)

    def _actualizar_dashboard(self, trama):
        partes = trama.split(",")
        if len(partes) != 6:
            return

        estado = partes[0]
        try:
            conf = float(partes[1])
            t_ag = float(partes[2])
            episodios = int(partes[3])
            alerta = int(partes[4]) == 1
            descanso = int(partes[5]) == 1
        except ValueError:
            return

        max_t_ui = max(0.5, float(self.var_max_seg.get()))
        max_ep_ui = max(1, int(self.var_max_episodios.get()))

        if estado == "agachado" and t_ag >= max_t_ui:
            alerta = True
        if episodios >= max_ep_ui:
            descanso = True

        self.estado_actual = estado
        self.confianza_actual = conf
        self.t_agachado_actual = t_ag
        self.episodios_actual = episodios

        mapa = {
            "correcto": ("POSTURA CORRECTA", "#22c55e"),
            "agachado": ("AGACHADO / ENCORVADO", "#ef4444"),
            "inclinado_derecha": ("INCLINADO A LA DERECHA", "#38bdf8"),
            "inclinado_izquierda": ("INCLINADO A LA IZQUIERDA", "#38bdf8"),
        }
        titulo, color = mapa.get(estado, (estado.upper(), "#f8fafc"))
        self.lbl_postura.configure(text=titulo, foreground=color)
        self.lbl_confianza.configure(text=f"Confianza del modelo MLP (int8): {conf:.1f} %")
        self._dibujar_silueta(estado)

        pct = min(100.0, (t_ag / max_t_ui) * 100.0)
        self.prog_tiempo["value"] = pct
        self.lbl_tiempo.configure(text=f"Tiempo continuo encorvado: {t_ag:.1f} s / {max_t_ui:.1f} s")

        self.lbl_episodios.configure(text=f"Episodios > {max_t_ui:.1f} s antes de descanso: {episodios} / {max_ep_ui}")
        self._actualizar_bloques_visual(episodios)

        if descanso:
            self.banner_alerta.configure(
                text=f"🛑 DESCANSO REQUERIDO: {episodios}/{max_ep_ui} episodios completados. Levántate y estira la espalda.",
                bg="#701a75",
                fg="#fae8ff",
            )
            if not self.descanso_previo:
                self._log(f"[DESCANSO] Límite alcanzado ({episodios}/{max_ep_ui} episodios).")
                if self.var_sonido.get():
                    self.bell()
                if self.var_popup_descanso.get():
                    messagebox.showwarning(
                        "Descanso Ergonómico Requerido",
                        f"Has superado el tiempo encorvado ({max_t_ui:.1f} s) un total de {episodios} veces.\n\n"
                        "Levántate, camina un minuto y vuelve a postura correcta.",
                    )
        elif alerta:
            self.banner_alerta.configure(
                text=f"⚠ ¡AVISO POSTURAL! Llevas {t_ag:.1f} s encorvado (Episodio {episodios}/{max_ep_ui}). Vuelve a postura correcta.",
                bg="#991b1b",
                fg="#fee2e2",
            )
            if not self.alerta_previa:
                self._log(f"[ALERTA] >{max_t_ui:.1f} s agachado -> Episodio {episodios}/{max_ep_ui}.")
                if self.var_sonido.get():
                    self.bell()
        elif estado == "agachado":
            self.banner_alerta.configure(
                text=f"⏳ Precaución: encorvado ({t_ag:.1f} s de {max_t_ui:.1f} s permitidos)...",
                bg="#854d0e",
                fg="#fef08a",
            )
        else:
            self.banner_alerta.configure(
                text="✔ Postura saludable. Sin alertas activas.",
                bg="#14532d",
                fg="#bbf7d0",
            )

        self.alerta_previa = alerta
        self.descanso_previo = descanso
        self.historial.append([datetime.now().strftime("%H:%M:%S"), estado, conf, t_ag, episodios, int(alerta), int(descanso)])

    def _aplicar_parametros(self):
        t_val = float(self.var_max_seg.get())
        ep_val = int(self.var_max_episodios.get())
        self._reconstruir_bloques_episodios()
        self.cmd_queue.put(f"SET_T:{t_val:.1f}")
        self.cmd_queue.put(f"SET_EP:{ep_val}")
        self._log(f"Parámetros actualizados -> Tiempo máx: {t_val:.1f} s | Episodios descanso: {ep_val}")

    def _resetear_contadores(self):
        self.episodios_actual = 0
        self.alerta_previa = False
        self.descanso_previo = False
        self._actualizar_bloques_visual(0)
        self.cmd_queue.put("RESET")
        self._log("Solicitud de reinicio de contadores enviada.")

    def _recalibrar_placa(self):
        self.cmd_queue.put("RECAL")
        self._log("Recalibrando punto neutro (mantente erguido 2 segundos)...")

    def _log(self, texto):
        hora = datetime.now().strftime("%H:%M:%S")
        self.txt_log.insert("end", f"[{hora}] {texto}\n")
        self.txt_log.see("end")

    def _exportar_csv(self):
        if not self.historial:
            messagebox.showinfo("Sin datos", "Aún no hay registros capturados en esta sesión.")
            return
        ruta = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")], initialfile="sesion_postural.csv")
        if ruta:
            with open(ruta, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["hora", "estado", "confianza_pct", "t_agachado_s", "episodios", "alerta", "descanso"])
                writer.writerows(self.historial)
            self._log(f"Sesión exportada a {ruta}")


if __name__ == "__main__":
    app = PosturaGuardApp()
    app.mainloop()