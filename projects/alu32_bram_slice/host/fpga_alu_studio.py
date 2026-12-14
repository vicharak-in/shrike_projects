"""Shrike Lite FPGA ALU desktop client. Python 3.10+, PySide6, pyserial."""
import sys
import time
from datetime import datetime
import serial
from serial.tools import list_ports
from PySide6.QtCore import QObject, QThread, Signal, Slot, Qt
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QGridLayout, QLabel, QPushButton, QComboBox, QLineEdit,
    QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox)

OPS = {"ADD": 0x00, "ADC": 0x08, "SUB": 0x01, "DIV": 0x09,
       "AND": 0x02, "MUL": 0x0A, "OR": 0x03, "XOR": 0x04,
       "NOT": 0x05, "SHL": 0x06, "SHR": 0x07}
MASK = 0xffffffff
FLAGS = [("Carry / Borrow", 4), ("Zero", 3), ("Negative", 2),
         ("Overflow", 1), ("Divide by zero", 0)]
UNARY = {"NOT", "SHL", "SHR"}


def parse_operand(s, base):
    s = s.strip().replace("_", "").replace(" ", "")
    if not s:
        raise ValueError("Enter both required operands.")
    prefix = s.lower().lstrip("+-")
    radix = 16 if prefix.startswith("0x") else 2 if prefix.startswith("0b") else base
    n = int(s, radix)
    if not 0 <= n <= MASK:
        raise ValueError("Operands must be unsigned 32-bit values (0 to 4294967295).")
    return n


class Link(QObject):
    connected = Signal(bool, str)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.ser = None

    def _close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            finally:
                self.ser = None

    def _line(self):
        return self.ser.readline().decode("utf-8", errors="replace").strip()

    @Slot(str)
    def connect_port(self, port):
        try:
            self._close()
            self.ser = serial.Serial(port, 115200, timeout=0.2, write_timeout=1)
            # USB CDC baudrate is nominal, not FPGA SPI frequency.
            self.ser.reset_input_buffer()
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                self.ser.write(b"PING\n")
                window = time.monotonic() + 0.8
                while time.monotonic() < min(window, deadline):
                    line = self._line()
                    if line == "PONG":
                        self.connected.emit(True, f"Connected to {port} — FPGA serial service ready")
                        return
            raise TimeoutError("No PONG. Ensure main.py is running, then reconnect the board. Close Thonny.")
        except Exception as e:
            self._close()
            self.connected.emit(False, str(e))

    @Slot()
    def disconnect_port(self):
        self._close()
        self.connected.emit(False, "Disconnected")

    @Slot(object)
    def calculate(self, req):
        op, a, b = req
        try:
            if self.ser is None or not self.ser.is_open:
                raise RuntimeError("Connect the board first.")
            self.ser.reset_input_buffer()
            tx = f"0x{OPS[op]:02X},{a},{b}"
            start = time.perf_counter()
            self.ser.write((tx + "\n").encode("ascii"))
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                line = self._line()
                if line.startswith("ERR,"):
                    raise RuntimeError(line[4:])
                if not line.startswith("OK,"):
                    continue  # ignore command echo, banner, PONG, etc.
                parts = line.split(",")
                if len(parts) != 4:
                    raise ValueError("Malformed FPGA response: " + line)
                status, lo, aux = map(int, parts[1:])
                if not (0 <= status <= 31 and 0 <= lo <= MASK and 0 <= aux <= MASK):
                    raise ValueError("Out-of-range FPGA response: " + line)
                ms = (time.perf_counter() - start) * 1000
                self.result.emit((op, a, b, status, lo, aux, ms, tx, line))
                return
            # Close on timeout to avoid matching a delayed response to the next request.
            self._close()
            self.connected.emit(False, "Response timeout — reconnect the board before retrying.")
            raise TimeoutError("No complete OK response within 3 seconds.")
        except (serial.SerialException, OSError) as e:
            self._close()
            self.connected.emit(False, "Serial link lost")
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(str(e))


STYLE = """
QWidget { background: #111722; color: #e6edf6; font-family: 'Segoe UI'; font-size: 13px; }
QGroupBox { border: 1px solid #303c50; border-radius: 9px; margin-top: 12px; padding: 12px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #92a8c4; }
QLineEdit, QComboBox { background: #192334; border: 1px solid #394960; border-radius: 6px; padding: 8px; min-height: 22px; }
QPushButton { background: #26364c; border: 1px solid #3a4c65; border-radius: 6px; padding: 8px 13px; font-weight: 600; }
QPushButton:hover { background: #354a66; } QPushButton:disabled { color: #687588; background: #202938; }
QPushButton#primary { background: #2467c5; border: 1px solid #377de1; } QPushButton#primary:hover { background: #3178d7; }
QLabel#hero { font-size: 26px; font-weight: 700; } QLabel#muted { color: #9aaec6; }
QLabel#result { font-family: Consolas; font-size: 27px; color: #8ce6bb; font-weight: 700; }
QTableWidget { background: #151e2d; alternate-background-color: #1b2636; border: 1px solid #303c50; gridline-color: #29364b; }
QHeaderView::section { background: #233249; color: #c9d9ed; border: 0; padding: 7px; }
"""


class Window(QMainWindow):
    open_link = Signal(str)
    close_link = Signal()
    request = Signal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("FPGA ALU Studio | Shrike Lite")
        self.resize(1050, 800)
        self.ready = False
        self.busy = False
        self.thread = QThread(self)
        self.link = Link()
        self.link.moveToThread(self.thread)
        self.open_link.connect(self.link.connect_port)
        self.close_link.connect(self.link.disconnect_port)
        self.request.connect(self.link.calculate)
        self.link.connected.connect(self.on_connected)
        self.link.result.connect(self.on_result)
        self.link.failed.connect(self.on_error)
        self.thread.finished.connect(self.link.deleteLater)
        self.thread.start()
        root = QWidget(); self.setCentralWidget(root)
        layout = QVBoxLayout(root); layout.setContentsMargins(20, 16, 20, 16); layout.setSpacing(10)
        title = QLabel("FPGA ALU Studio"); title.setObjectName("hero"); layout.addWidget(title)
        sub = QLabel("SHRIKE LITE  /  32-bit hardware ALU  /  USB CDC → RP2040 → SPI → FPGA"); sub.setObjectName("muted"); layout.addWidget(sub)
        conn = QGroupBox("Hardware connection"); cl = QHBoxLayout(conn)
        self.ports = QComboBox(); self.ports.setMinimumWidth(220)
        self.refresh = QPushButton("Refresh"); self.refresh.clicked.connect(self.refresh_ports)
        self.connect_btn = QPushButton("Connect"); self.connect_btn.clicked.connect(self.toggle_connection)
        self.conn_status = QLabel("Disconnected"); self.conn_status.setWordWrap(True)
        cl.addWidget(self.ports, 2); cl.addWidget(self.refresh); cl.addWidget(self.connect_btn); cl.addWidget(self.conn_status, 3)
        layout.addWidget(conn)
        inp = QGroupBox("Operands and operation"); il = QGridLayout(inp)
        self.base = QComboBox(); self.base.addItem("Decimal", 10); self.base.addItem("Hexadecimal", 16); self.base.addItem("Binary", 2)
        self.a = QLineEdit("100"); self.b = QLineEdit("25"); self.a.setPlaceholderText("0 to 4294967295"); self.b.setPlaceholderText("0 to 4294967295")
        self.op = QComboBox(); self.op.addItems(list(OPS)); self.op.currentTextChanged.connect(self.update_operation)
        self.go = QPushButton("Calculate on FPGA"); self.go.setObjectName("primary"); self.go.clicked.connect(self.send); self.go.setEnabled(False)
        il.addWidget(QLabel("Input base"),0,0); il.addWidget(self.base,0,1); il.addWidget(QLabel("Operation"),0,2); il.addWidget(self.op,0,3)
        il.addWidget(QLabel("Operand A"),1,0); il.addWidget(self.a,1,1); il.addWidget(QLabel("Operand B"),1,2); il.addWidget(self.b,1,3)
        self.op_hint = QLabel("Unsigned operands • ADC adds 1 • SHL/SHR shift by one bit."); self.op_hint.setWordWrap(True); self.op_hint.setObjectName("muted")
        il.addWidget(self.op_hint,2,0,1,3); il.addWidget(self.go,2,3); layout.addWidget(inp)
        out = QGroupBox("Hardware response"); ol = QGridLayout(out)
        self.result_label = QLabel("—"); self.result_label.setObjectName("result"); self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail = QLabel("Send a calculation to see the FPGA result."); self.detail.setWordWrap(True); self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.raw = QLabel("TX: —   RX: —"); self.raw.setWordWrap(True); self.raw.setObjectName("muted"); self.raw.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ol.addWidget(self.result_label,0,0,1,5); ol.addWidget(self.detail,1,0,1,5); ol.addWidget(self.raw,2,0,1,5)
        self.flag_labels = []
        for col, (name, _) in enumerate(FLAGS):
            f = QLabel(name + "\n—"); f.setAlignment(Qt.AlignmentFlag.AlignCenter); f.setStyleSheet("background:#202b3b; border-radius:6px; padding:8px;"); self.flag_labels.append(f); ol.addWidget(f,3,col)
        layout.addWidget(out)
        hist = QGroupBox("Calculation history"); hl = QVBoxLayout(hist)
        self.table = QTableWidget(0, 7); self.table.setHorizontalHeaderLabels(["Time", "Op", "A", "B", "FPGA result", "Aux / flags", "USB RTT"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents); self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True); self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hl.addWidget(self.table); clear = QPushButton("Clear history"); clear.clicked.connect(lambda: self.table.setRowCount(0)); hl.addWidget(clear, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addWidget(hist, 1)
        self.statusBar().showMessage("Ready to connect. Close Thonny first.")
        self.a.returnPressed.connect(self.send); self.b.returnPressed.connect(self.send)
        self.refresh_ports()

    def refresh_ports(self):
        old = self.ports.currentData(); self.ports.clear()
        for p in list_ports.comports():
            self.ports.addItem(f"{p.device} — {p.description}", p.device)
        if not self.ports.count(): self.ports.addItem("No serial ports found", None)
        i = self.ports.findData(old)
        if i >= 0: self.ports.setCurrentIndex(i)

    def update_operation(self, op):
        self.b.setEnabled(op not in UNARY)
        self.op_hint.setText({"ADC":"Adds A + B + 1.", "DIV":"Unsigned division. Returns quotient and remainder.", "MUL":"Unsigned multiplication. Returns full 64-bit product.", "NOT":"32-bit bitwise complement of A.", "SHL":"Shift A left by one bit.", "SHR":"Logical shift A right by one bit."}.get(op, "Unsigned 32-bit operands."))

    def toggle_connection(self):
        if self.busy: return
        self.connect_btn.setEnabled(False); self.go.setEnabled(False)
        if self.ready:
            self.close_link.emit(); return
        port = self.ports.currentData()
        if not port:
            self.connect_btn.setEnabled(True); QMessageBox.warning(self, "No port", "Connect Shrike Lite and refresh the list."); return
        self.conn_status.setText("Connecting / waiting for PONG…"); self.open_link.emit(port)

    @Slot(bool, str)
    def on_connected(self, ready, message):
        self.ready = ready; self.busy = False
        self.conn_status.setText(message); self.conn_status.setStyleSheet("color:" + ("#8ce6bb" if ready else "#e1b280"))
        self.connect_btn.setText("Disconnect" if ready else "Connect"); self.connect_btn.setEnabled(True)
        self.ports.setEnabled(not ready); self.refresh.setEnabled(not ready); self.go.setEnabled(ready)
        self.statusBar().showMessage(message)

    def send(self):
        if not self.ready or self.busy: return
        try:
            op = self.op.currentText(); a = parse_operand(self.a.text(), self.base.currentData()); b = 0 if op in UNARY else parse_operand(self.b.text(), self.base.currentData())
        except ValueError as e:
            QMessageBox.warning(self, "Invalid operand", str(e)); return
        self.busy = True; self.go.setEnabled(False); self.connect_btn.setEnabled(False); self.statusBar().showMessage("Waiting for FPGA…")
        self.request.emit((op, a, b))

    @Slot(object)
    def on_result(self, data):
        op,a,b,status,lo,aux,ms,tx,rx = data
        combined = (aux << 32) | lo if op == "MUL" else lo
        signed = lo if lo < (1 << 31) else lo - (1 << 32)
        if op == "DIV" and status & 1:
            main = "DIVISION BY ZERO"; extra = f"Error flagged by FPGA; remainder register = {aux}"
        elif op == "MUL":
            main = f"{combined:,}"; extra = f"64-bit hex: 0x{combined:016X}  |  High word: 0x{aux:08X}"
        elif op == "DIV":
            main = f"{lo:,}"; extra = f"Quotient: {lo}  |  Remainder: {aux}"
        else:
            main = f"{lo:,}"; extra = f"Signed interpretation: {signed}"
        self.result_label.setText(main); self.result_label.setStyleSheet("color:" + ("#ff9a91" if op == "DIV" and status & 1 else "#8ce6bb"))
        binary = " ".join(f"{lo:032b}"[i:i+8] for i in range(0,32,8))
        self.detail.setText(f"{extra}\nLow word: 0x{lo:08X}  |  Binary: {binary}\nUSB request/response: {ms:.2f} ms (not FPGA core latency)")
        self.raw.setText(f"TX: {tx}    RX: {rx}")
        for label,(name,bit) in zip(self.flag_labels, FLAGS):
            active = bool(status & (1 << bit)); label.setText(f"{name}\n{int(active)}"); label.setStyleSheet(f"background:{'#244c3b' if active else '#202b3b'}; color:{'#abf2cf' if active else '#9aaec6'}; border-radius:6px; padding:8px;")
        self.table.insertRow(0)
        for col,value in enumerate([datetime.now().strftime("%H:%M:%S"),op,str(a),str(b),main,f"{aux} / 0x{status:02X}",f"{ms:.2f} ms"]):
            self.table.setItem(0,col,QTableWidgetItem(value))
        if self.table.rowCount() > 500: self.table.removeRow(500)
        self.busy = False; self.go.setEnabled(self.ready); self.connect_btn.setEnabled(True); self.statusBar().showMessage("Hardware response received.")

    @Slot(str)
    def on_error(self, msg):
        self.busy = False; self.go.setEnabled(self.ready); self.connect_btn.setEnabled(True); self.statusBar().showMessage(msg); QMessageBox.warning(self,"Communication error",msg)

    def closeEvent(self,event):
        # Queue close and wait for it to finish before stopping the worker loop.
        if self.thread.isRunning():
            from PySide6.QtCore import QMetaObject
            QMetaObject.invokeMethod(self.link, "disconnect_port", Qt.ConnectionType.BlockingQueuedConnection)
            self.thread.quit(); self.thread.wait()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(STYLE)
    window = Window(); window.show(); sys.exit(app.exec())
