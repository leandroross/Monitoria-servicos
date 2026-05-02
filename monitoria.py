import tkinter as tk
from tkinter import messagebox
import threading
import time
import json
import os
import subprocess
import smtplib
import sys
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path

try:
    import psycopg2
except ImportError:
    pass  # Tratado em runtime

# ─── Configurações ────────────────────────────────────────────────────────────
CONFIG_FILE    = os.path.join(os.path.dirname(os.path.abspath(__file__)), "monitor_config.json")
LOG_DIR        = r"C:\autosystem\log\log-monitoria"
LOG_FILE       = os.path.join(LOG_DIR, "log-monitoria.txt")
EXE_PATH       = r"C:\autosystem\concentrador.exe"
EMAIL_DEST     = "contato@tecpostos.com.br"
CHECK_INTERVAL = 60   # segundos entre cada verificação

# ─── SMTP — ajuste conforme seu servidor ──────────────────────────────────────
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT   = 587
SMTP_USER   = "contato@tecpostos.com.br"   # ← altere
SMTP_PASS   = "sua_senha_app"        # ← altere (senha de app Gmail)


# ══════════════════════════════════════════════════════════════════════════════
#  UTILITÁRIOS
# ══════════════════════════════════════════════════════════════════════════════

def garantir_log_dir():
    Path(LOG_DIR).mkdir(parents=True, exist_ok=True)


def registrar_log(mensagem: str):
    garantir_log_dir()
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    linha = f"{agora} - {mensagem}\n"
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(linha)
    print(linha.strip())


def salvar_config(dados: dict):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(dados, f, indent=2)


def carregar_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def enviar_email(assunto: str, corpo: str):
    try:
        msg = MIMEMultipart()
        msg["From"]    = SMTP_USER
        msg["To"]      = EMAIL_DEST
        msg["Subject"] = assunto
        msg.attach(MIMEText(corpo, "plain", "utf-8"))

        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.sendmail(SMTP_USER, EMAIL_DEST, msg.as_string())

        registrar_log(f"E-mail enviado: {assunto}")
    except Exception as e:
        registrar_log(f"ERRO ao enviar e-mail: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  LÓGICA DE MONITORAMENTO
# ══════════════════════════════════════════════════════════════════════════════

def conectar_banco(cfg: dict):
    return psycopg2.connect(
        host            = cfg["server"],
        database        = cfg["database"],
        port            = int(cfg["port"]),
        user            = cfg["username"],
        password        = cfg["password"],
        connect_timeout = 10,
    )


def concentrador_ativo(conn) -> bool:
    """Retorna True se o módulo 'concentrador' estiver na tabela usuario_pid."""
    with conn.cursor() as cur:
        cur.execute("SELECT modulo FROM usuario_pid;")
        rows = cur.fetchall()
    modulos = [str(r[0]).strip().lower() for r in rows if r[0]]
    return "concentrador" in modulos


def encerrar_concentrador(conn):
    """Parte 2 — encerra o processo concentrador via banco."""
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) FROM usuario_pid WHERE modulo = 'concentrador';"
            )
        conn.commit()
        registrar_log("pg_terminate_backend executado para módulo 'concentrador'")
    except Exception as e:
        registrar_log(f"ERRO ao encerrar concentrador via banco: {e}")


def iniciar_concentrador():
    """Parte 3 — executa concentrador.exe."""
    try:
        registrar_log("Inicializando serviço concentrador.exe")
        subprocess.Popen(
            [EXE_PATH],
            cwd=os.path.dirname(EXE_PATH),
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    except Exception as e:
        registrar_log(f"ERRO ao executar concentrador.exe: {e}")


def ciclo_monitoramento(cfg: dict, status_cb=None):
    """Executa um ciclo completo de verificação."""

    def ui(msg):
        registrar_log(msg)
        if status_cb:
            status_cb(msg)

    # Abre conexão principal
    try:
        conn = conectar_banco(cfg)
    except Exception as e:
        ui(f"ERRO de conexão com banco: {e}")
        return

    try:
        # ── Parte 1: verifica se concentrador está ativo ──────────────────────
        if concentrador_ativo(conn):
            ui("Serviço concentrador está ativo ✔")
            return

        # Serviço parado — notifica por e-mail
        ui("Serviço concentrador parou")
        enviar_email(
            "Alerta: Serviço Concentrador",
            "Serviço concentrador parou. Tentando iniciar.",
        )

        # ── Parte 2: encerra o processo concentrador no banco ─────────────────
        encerrar_concentrador(conn)

        # ── Parte 3: inicia o concentrador.exe ───────────────────────────────
        iniciar_concentrador()

        # ── Parte 4: aguarda 10 s e revalida ─────────────────────────────────
        ui("Aguardando 10 segundos para revalidar...")
        time.sleep(10)

        conn2 = conectar_banco(cfg)
        try:
            if concentrador_ativo(conn2):
                ui("Serviço concentrador reiniciado com sucesso ✔")
            else:
                # ── Parte 5: ainda parado → alerta de intervenção manual ──────
                ui("Serviço concentrador ainda parado. Necessária intervenção manual!")
                enviar_email(
                    "CRÍTICO: Serviço Concentrador",
                    "O serviço concentrador continua parado após tentativa de reinício.\n"
                    "É necessária intervenção manual.",
                )
        finally:
            conn2.close()

    except Exception as e:
        ui(f"ERRO inesperado no monitoramento: {e}")
    finally:
        conn.close()


def loop_monitoramento(cfg: dict, parar_evt: threading.Event, status_cb=None):
    """Loop contínuo em background."""
    while not parar_evt.is_set():
        ciclo_monitoramento(cfg, status_cb)
        parar_evt.wait(timeout=CHECK_INTERVAL)


# ══════════════════════════════════════════════════════════════════════════════
#  INTERFACE GRÁFICA
# ══════════════════════════════════════════════════════════════════════════════

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Monitor Concentrador")
        self.resizable(False, False)
        self._parar_evt   = None
        self._monitor_thr = None
        self._cfg         = carregar_config()
        self._build_ui()
        self._preencher_campos()
        self._centralizar()
        self.protocol("WM_DELETE_WINDOW", self._ao_fechar)

    # ── Layout ────────────────────────────────────────────────────────────────
    def _build_ui(self):
        BG   = "#1a1d23"
        CARD = "#22262f"
        ACC  = "#00c896"
        TXT  = "#e8eaf0"
        SUB  = "#8b92a5"

        self.configure(bg=BG)

        # Barra superior colorida
        tk.Frame(self, bg=ACC, height=4).pack(fill="x")

        tk.Label(self, text="⚙  Monitor Serviços",
                 font=("Consolas", 13, "bold"),
                 bg=BG, fg=ACC).pack(pady=(14, 2))

        tk.Label(self, text="Configuração de conexão Banco de Dados",
                 font=("Consolas", 8),
                 bg=BG, fg=SUB).pack(pady=(0, 10))

        # Card de formulário
        card = tk.Frame(self, bg=CARD, padx=20, pady=16)
        card.pack(padx=20, pady=(0, 10), fill="x")

        campos = [
            ("Server (host):", "server",   False),
            ("Database:",      "database", False),
            ("Port:",          "port",     False),
            ("Username:",      "username", False),
            ("Password:",      "password", True),
        ]

        self._vars = {}
        for label, key, senha in campos:
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x", pady=3)

            tk.Label(row, text=label, width=15, anchor="w",
                     font=("Consolas", 9), bg=CARD, fg=SUB).pack(side="left")

            v = tk.StringVar()
            self._vars[key] = v

            entry = tk.Entry(row, textvariable=v,
                             show="●" if senha else "",
                             font=("Consolas", 9),
                             bg="#2d3240", fg=TXT,
                             insertbackground=ACC,
                             relief="flat", bd=0,
                             highlightthickness=1,
                             highlightbackground="#3a4055",
                             highlightcolor=ACC)
            entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(4, 0))

        # Port padrão
        if not self._vars["port"].get():
            self._vars["port"].set("5432")

        # Label de status
        self._status_var = tk.StringVar(value="Aguardando conexão...")
        tk.Label(self,
                 textvariable=self._status_var,
                 font=("Consolas", 8),
                 bg=BG, fg=SUB,
                 wraplength=340, justify="left").pack(padx=20, fill="x")

        # Indicador de estado
        self._estado_var = tk.StringVar(value="◉  DESCONECTADO")
        self._estado_lbl = tk.Label(self,
                                    textvariable=self._estado_var,
                                    font=("Consolas", 9, "bold"),
                                    bg=BG, fg="#e05c5c")
        self._estado_lbl.pack(pady=(6, 2))

        # Botões
        btn_frame = tk.Frame(self, bg=BG)
        btn_frame.pack(pady=(8, 16))

        self._btn_conectar = tk.Button(
            btn_frame, text="  CONECTAR  ",
            font=("Consolas", 9, "bold"),
            bg=ACC, fg="#0d1117",
            activebackground="#00a57a",
            relief="flat", bd=0, padx=12, pady=6,
            cursor="hand2",
            command=self._conectar,
        )
        self._btn_conectar.pack(side="left", padx=6)

        self._btn_parar = tk.Button(
            btn_frame, text="  PARAR  ",
            font=("Consolas", 9, "bold"),
            bg="#3a4055", fg=TXT,
            activebackground="#4a5272",
            relief="flat", bd=0, padx=12, pady=6,
            cursor="hand2",
            state="disabled",
            command=self._parar,
        )
        self._btn_parar.pack(side="left", padx=6)

        # Rodapé
        tk.Label(self,
                 text=f"Verificação a cada {CHECK_INTERVAL}s  •  Log em log-monitoria\\",
                 font=("Consolas", 7),
                 bg=BG, fg="#4a5272").pack(pady=(0, 8))

    def _centralizar(self):
        self.update_idletasks()
        w  = self.winfo_width()
        h  = self.winfo_height()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 2}")

    def _preencher_campos(self):
        for k, v in self._cfg.items():
            if k in self._vars:
                self._vars[k].set(v)

    # ── Ações ─────────────────────────────────────────────────────────────────
    def _obter_cfg(self):
        return {k: v.get().strip() for k, v in self._vars.items()}

    def _conectar(self):
        cfg = self._obter_cfg()

        for campo in ("server", "database", "port", "username", "password"):
            if not cfg.get(campo):
                messagebox.showerror("Campo obrigatório",
                                     f"O campo '{campo}' é obrigatório.")
                return

        self._atualizar_status("Testando conexão...")
        self._btn_conectar.config(state="disabled")

        def testar():
            try:
                import psycopg2
            except ImportError:
                self.after(0, lambda: messagebox.showerror(
                    "Dependência faltando",
                    "Instale psycopg2:\n  pip install psycopg2-binary"))
                self.after(0, lambda: self._btn_conectar.config(state="normal"))
                return

            try:
                conn = conectar_banco(cfg)
                conn.close()
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("Erro de conexão", str(e)))
                self.after(0, lambda: self._btn_conectar.config(state="normal"))
                self.after(0, lambda: self._atualizar_status("Falha na conexão."))
                return

            salvar_config(cfg)
            self._cfg = cfg
            self.after(0, self._iniciar_monitoramento)

        threading.Thread(target=testar, daemon=True).start()

    def _iniciar_monitoramento(self):
        self._parar_evt   = threading.Event()
        self._monitor_thr = threading.Thread(
            target=loop_monitoramento,
            args=(self._cfg, self._parar_evt, self._atualizar_status_thread),
            daemon=True,
        )
        self._monitor_thr.start()

        self._btn_conectar.config(state="disabled")
        self._btn_parar.config(state="normal")
        self._estado_var.set("◉  MONITORANDO")
        self._estado_lbl.config(fg="#00c896")
        self._atualizar_status("Monitoramento iniciado com sucesso.")
        registrar_log("Monitoramento iniciado")

    def _parar(self):
        if self._parar_evt:
            self._parar_evt.set()
        self._btn_conectar.config(state="normal")
        self._btn_parar.config(state="disabled")
        self._estado_var.set("◉  DESCONECTADO")
        self._estado_lbl.config(fg="#e05c5c")
        self._atualizar_status("Monitoramento encerrado.")
        registrar_log("Monitoramento encerrado pelo usuário")

    def _atualizar_status(self, msg: str):
        agora = datetime.now().strftime("%H:%M:%S")
        self._status_var.set(f"[{agora}] {msg}")

    def _atualizar_status_thread(self, msg: str):
        self.after(0, lambda: self._atualizar_status(msg))

    def _ao_fechar(self):
        if self._parar_evt:
            self._parar_evt.set()
        self.destroy()


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = App()
    app.mainloop()