"""Main PySide6 desktop GUI for reDesk (Host + Client + Auto-Updater)."""

from __future__ import annotations

from datetime import datetime
import io
import threading
import webbrowser

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
import qrcode

from . import __version__
from .client_ui import NativeViewer
from .network import (
    ConnectionTarget,
    add_windows_firewall_rule,
    find_available_port,
    generate_key,
    get_lan_ips,
    parse_connection_string,
    setup_lan_for_vpn,
)
from .screen import list_monitors
from .server import HostConfig, HostServer
from .theme import apply_adaptive_theme
from .updater import UpdateInfo, check_for_updates, perform_update


class ReDeskMainWindow(QMainWindow):
    """Bidirectional LAN Remote Desktop control panel (PySide6)."""

    log_signal = Signal(str)
    clients_signal = Signal(list)
    update_checked_signal = Signal(object)
    update_done_signal = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"reDesk v{__version__} — Локальный удалённый доступ")
        self.resize(980, 650)
        self.setMinimumSize(860, 560)

        self._host_server: HostServer | None = None
        self._viewers: list[NativeViewer] = []
        self._lan_ips = get_lan_ips()
        self._monitors = list_monitors()
        self._monitor_map = {m.label: m.index for m in self._monitors}

        self._build_ui()

        self.log_signal.connect(self._append_log)
        self.clients_signal.connect(self._on_clients_changed)
        self.update_checked_signal.connect(self._on_update_checked)
        self.update_done_signal.connect(self._on_update_done)

        self._refresh_links()
        self._append_log(f"reDesk v{__version__} готов к работе. Можно запускать узел и подключаться в обе стороны.")

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)

        # Header
        header = QHBoxLayout()
        title = QLabel("reDesk")
        title.setStyleSheet("font-size: 21px; font-weight: 700; color: #3b82f6;")
        header.addWidget(title)

        sub = QLabel(f"v{__version__}  •  Удалённый доступ в локальной сети (Хост ↔ Клиент)")
        sub.setObjectName("mutedLabel")
        header.addWidget(sub)
        header.addStretch(1)

        self.update_btn = QPushButton("Проверить обновления")
        self.update_btn.clicked.connect(self._check_updates)
        header.addWidget(self.update_btn)
        root.addLayout(header)

        # Main 2-column area
        cols = QHBoxLayout()
        cols.setSpacing(14)
        root.addLayout(cols, stretch=1)

        # Left column: HOST
        host_group = QGroupBox("1. Принять управление (Хост)")
        host_layout = QVBoxLayout(host_group)
        form = QFormLayout()
        form.setSpacing(8)

        self.ip_combo = QComboBox()
        self.ip_combo.addItems(self._lan_ips)
        self.ip_combo.currentTextChanged.connect(lambda _: self._refresh_links())
        form.addRow("Локальный IP:", self.ip_combo)

        self.port_edit = QLineEdit(str(find_available_port(8765)))
        self.port_edit.textChanged.connect(lambda _: self._refresh_links())
        form.addRow("Порт (TCP):", self.port_edit)

        key_row = QHBoxLayout()
        self.key_edit = QLineEdit(generate_key())
        self.key_edit.textChanged.connect(lambda _: self._refresh_links())
        regen_btn = QPushButton("Новый")
        regen_btn.clicked.connect(self._regen_key)
        key_row.addWidget(self.key_edit, stretch=1)
        key_row.addWidget(regen_btn)
        form.addRow("Ключ доступа:", key_row)

        self.mon_combo = QComboBox()
        mon_labels = [m.label for m in self._monitors]
        self.mon_combo.addItems(mon_labels)
        if len(mon_labels) > 1:
            self.mon_combo.setCurrentIndex(1)
        self.mon_combo.currentTextChanged.connect(self._on_host_setting_changed)
        form.addRow("Экран:", self.mon_combo)

        stream_row = QHBoxLayout()
        self.fps_combo = QComboBox()
        self.fps_combo.addItems(["15", "30", "60"])
        self.fps_combo.setCurrentText("30")
        self.fps_combo.currentTextChanged.connect(self._on_host_setting_changed)

        self.qual_combo = QComboBox()
        self.qual_combo.addItems(["50", "75", "90"])
        self.qual_combo.setCurrentText("75")
        self.qual_combo.currentTextChanged.connect(self._on_host_setting_changed)

        self.scale_combo = QComboBox()
        self.scale_combo.addItems(["100%", "75%", "50%"])
        self.scale_combo.setCurrentText("100%")
        self.scale_combo.currentTextChanged.connect(self._on_host_setting_changed)

        stream_row.addWidget(QLabel("FPS:"))
        stream_row.addWidget(self.fps_combo)
        stream_row.addWidget(QLabel("Качество:"))
        stream_row.addWidget(self.qual_combo)
        stream_row.addWidget(QLabel("Масштаб:"))
        stream_row.addWidget(self.scale_combo)
        form.addRow("Поток:", stream_row)

        host_layout.addLayout(form)

        self.view_only_chk = QCheckBox("Только просмотр (без управления мышью/клавиатурой)")
        self.view_only_chk.stateChanged.connect(lambda _: self._on_host_setting_changed(""))
        host_layout.addWidget(self.view_only_chk)

        ctrl_row = QHBoxLayout()
        self.host_btn = QPushButton("Запустить узел связи")
        self.host_btn.setObjectName("primaryBtn")
        self.host_btn.setMinimumHeight(36)
        self.host_btn.clicked.connect(self._toggle_host)
        fw_btn = QPushButton("Firewall + VPN")
        fw_btn.setToolTip("Открыть порт в брандмауэре и добавить приоритетный маршрут LAN в обход VPN")
        fw_btn.setMinimumHeight(36)
        fw_btn.clicked.connect(self._open_firewall)
        ctrl_row.addWidget(self.host_btn, stretch=1)
        ctrl_row.addWidget(fw_btn)
        host_layout.addLayout(ctrl_row)

        lbl_url = QLabel("Ссылка для браузера / reDesk:")
        lbl_url.setObjectName("mutedLabel")
        host_layout.addWidget(lbl_url)

        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        copy_url_btn = QPushButton("Копия")
        copy_url_btn.clicked.connect(lambda: self._copy_text(self.url_edit.text()))
        qr_btn = QPushButton("QR")
        qr_btn.clicked.connect(self._show_qr)
        url_row.addWidget(self.url_edit, stretch=1)
        url_row.addWidget(copy_url_btn)
        url_row.addWidget(qr_btn)
        host_layout.addLayout(url_row)

        lbl_short = QLabel("Короткий ключ:")
        lbl_short.setObjectName("mutedLabel")
        host_layout.addWidget(lbl_short)

        short_row = QHBoxLayout()
        self.short_edit = QLineEdit()
        self.short_edit.setReadOnly(True)
        copy_short_btn = QPushButton("Копия")
        copy_short_btn.clicked.connect(lambda: self._copy_text(self.short_edit.text()))
        short_row.addWidget(self.short_edit, stretch=1)
        short_row.addWidget(copy_short_btn)
        host_layout.addLayout(short_row)

        host_layout.addStretch(1)

        status_row = QHBoxLayout()
        self.host_status_lbl = QLabel("Статус: остановлен")
        self.host_status_lbl.setObjectName("mutedLabel")
        kick_btn = QPushButton("Отключить всех")
        kick_btn.setObjectName("dangerBtn")
        kick_btn.clicked.connect(self._kick_clients)
        status_row.addWidget(self.host_status_lbl, stretch=1)
        status_row.addWidget(kick_btn)
        host_layout.addLayout(status_row)

        cols.addWidget(host_group, stretch=1)

        # Right column: CLIENT + LOG
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        client_group = QGroupBox("2. Управлять другим ПК (Клиент)")
        client_layout = QVBoxLayout(client_group)

        hint = QLabel("Вставьте ссылку (http://... или redesk://...) либо ключ (IP:ПОРТ#КЛЮЧ):")
        hint.setObjectName("mutedLabel")
        client_layout.addWidget(hint)

        self.connect_edit = QLineEdit()
        self.connect_edit.setPlaceholderText("http://192.168.0.226:8765/?key=...")
        self.connect_edit.returnPressed.connect(self._connect_native)
        client_layout.addWidget(self.connect_edit)

        c_btns = QHBoxLayout()
        native_btn = QPushButton("Подключиться (окно reDesk)")
        native_btn.setObjectName("primaryBtn")
        native_btn.setMinimumHeight(36)
        native_btn.clicked.connect(self._connect_native)

        browser_btn = QPushButton("Открыть в браузере")
        browser_btn.setMinimumHeight(36)
        browser_btn.clicked.connect(self._connect_browser)

        c_btns.addWidget(native_btn, stretch=1)
        c_btns.addWidget(browser_btn, stretch=1)
        client_layout.addLayout(c_btns)

        right_col.addWidget(client_group)

        log_group = QGroupBox("Журнал узла связи")
        log_layout = QVBoxLayout(log_group)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setStyleSheet('font-family: "Consolas", monospace; font-size: 12px;')
        log_layout.addWidget(self.log_box)
        right_col.addWidget(log_group, stretch=1)

        cols.addLayout(right_col, stretch=1)

    def _current_target(self) -> ConnectionTarget:
        ip = self.ip_combo.currentText().strip() or "127.0.0.1"
        try:
            port = int(self.port_edit.text().strip())
        except ValueError:
            port = 8765
        key = self.key_edit.text().strip() or "key"
        return ConnectionTarget(host=ip, port=port, key=key)

    def _refresh_links(self) -> None:
        t = self._current_target()
        self.url_edit.setText(t.to_http_url())
        self.short_edit.setText(t.to_short_code())

    def _regen_key(self) -> None:
        if self._host_server and self._host_server.is_running:
            QMessageBox.information(self, "reDesk", "Остановите узел связи перед сменой ключа.")
            return
        self.key_edit.setText(generate_key())
        self._refresh_links()

    def _toggle_host(self) -> None:
        if self._host_server and self._host_server.is_running:
            self._host_server.stop()
            self._host_server = None
            self.host_btn.setText("Запустить узел связи")
            self.host_btn.setObjectName("primaryBtn")
            self.host_btn.style().unpolish(self.host_btn)
            self.host_btn.style().polish(self.host_btn)
            self.host_status_lbl.setText("Статус: остановлен")
            self.host_status_lbl.setStyleSheet("")
            self.port_edit.setEnabled(True)
            self.key_edit.setEnabled(True)
            return

        try:
            port = int(self.port_edit.text().strip())
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Укажите корректный TCP порт (1–65535).")
            return

        key = self.key_edit.text().strip()
        if len(key) < 4:
            QMessageBox.warning(self, "Ошибка", "Ключ доступа должен быть не короче 4 символов.")
            return

        self._refresh_links()
        scale_val = int(self.scale_combo.currentText().rstrip("%")) / 100.0
        cfg = HostConfig(
            port=port,
            key=key,
            fps=int(self.fps_combo.currentText()),
            quality=int(self.qual_combo.currentText()),
            scale=scale_val,
            monitor_index=self._monitor_map.get(self.mon_combo.currentText(), 1),
            view_only=self.view_only_chk.isChecked(),
        )
        server = HostServer(
            cfg,
            on_log=self.log_signal.emit,
            on_clients_changed=self.clients_signal.emit,
        )
        try:
            server.start()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка запуска", f"Не удалось открыть порт {port}:\n{exc}")
            return

        self._host_server = server
        self.port_edit.setEnabled(False)
        self.key_edit.setEnabled(False)
        self.host_btn.setText("Остановить узел связи")
        self.host_btn.setObjectName("dangerBtn")
        self.host_btn.style().unpolish(self.host_btn)
        self.host_btn.style().polish(self.host_btn)
        self.host_status_lbl.setText(f"Работает (порт {port}, клиентов: 0)")
        self.host_status_lbl.setStyleSheet("color: #22c55e; font-weight: 600;")

    def _on_host_setting_changed(self, _val: str) -> None:
        if self._host_server and self._host_server.is_running:
            self._host_server.update_settings(
                fps=int(self.fps_combo.currentText()),
                quality=int(self.qual_combo.currentText()),
                scale=int(self.scale_combo.currentText().rstrip("%")) / 100.0,
                monitor_index=self._monitor_map.get(self.mon_combo.currentText(), 1),
                view_only=self.view_only_chk.isChecked(),
            )

    def _on_clients_changed(self, clients: list[str]) -> None:
        if self._host_server and self._host_server.is_running:
            self.host_status_lbl.setText(
                f"Работает (порт {self._host_server.config.port}, клиентов: {len(clients)})"
            )

    def _kick_clients(self) -> None:
        if self._host_server and self._host_server.is_running:
            self._host_server.disconnect_all()
            self._append_log("Все клиенты отключены вручную.")

    def _open_firewall(self) -> None:
        t = self._current_target()
        ok, msg = setup_lan_for_vpn(t.host, t.port)
        self._append_log(msg)
        if ok:
            QMessageBox.information(self, "Firewall + VPN", msg)
        else:
            ok2, msg2 = add_windows_firewall_rule(t.port)
            self._append_log(msg2)
            if ok2:
                QMessageBox.information(self, "Брандмауэр Windows", msg2)
            else:
                QMessageBox.warning(
                    self,
                    "Firewall + VPN",
                    f"{msg}\n\nЕсли используете AmneziaVPN, также проверьте Split Tunneling (исключения для локальной сети).",
                )

    def _copy_text(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self._append_log("Скопировано в буфер обмена.")

    def _show_qr(self) -> None:
        url = self.url_edit.text()
        buf = io.BytesIO()
        qrcode.make(url).save(buf, format="PNG")
        pix = QPixmap()
        pix.loadFromData(buf.getvalue(), "PNG")

        dlg = QDialog(self)
        dlg.setWindowTitle("QR-код подключения")
        dlg.setFixedSize(300, 320)
        lay = QVBoxLayout(dlg)
        lbl = QLabel()
        lbl.setPixmap(pix.scaled(250, 250, Qt.AspectRatioMode.KeepAspectRatio))
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(lbl)
        hint = QLabel("Откройте ссылку на другом устройстве")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(hint)
        dlg.exec()

    def _connect_native(self) -> None:
        try:
            target = parse_connection_string(self.connect_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Ошибка ссылки/ключа", str(exc))
            return
        self._append_log(f"Подключение к {target.host}:{target.port}...")
        viewer = NativeViewer(target, self)
        self._viewers.append(viewer)
        viewer.show()

    def _connect_browser(self) -> None:
        try:
            target = parse_connection_string(self.connect_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Ошибка ссылки/ключа", str(exc))
            return
        self._append_log(f"Открытие в браузере: {target.host}:{target.port}")
        webbrowser.open(target.to_http_url())

    def _check_updates(self) -> None:
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Проверка...")
        threading.Thread(
            target=lambda: self.update_checked_signal.emit(check_for_updates()),
            daemon=True,
        ).start()

    def _on_update_checked(self, info: UpdateInfo) -> None:
        self.update_btn.setEnabled(True)
        self.update_btn.setText("Проверить обновления")
        if info.error:
            QMessageBox.warning(self, "Обновление", f"Не удалось проверить обновления:\n{info.error}")
            return
        if not info.available:
            QMessageBox.information(self, "Обновление", f"У вас установлена актуальная версия v{info.current}.")
            return

        ans = QMessageBox.question(
            self,
            "Доступно обновление",
            f"Найдена новая версия reDesk v{info.latest} (текущая v{info.current}).\n"
            "Скачать, установить и перезапустить программу сейчас?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.update_btn.setEnabled(False)
            self.update_btn.setText("Обновление...")
            if self._host_server:
                self._host_server.stop()
                self._host_server = None
            threading.Thread(
                target=lambda: self.update_done_signal.emit(*perform_update(restart=True)),
                daemon=True,
            ).start()

    def _on_update_done(self, ok: bool, msg: str) -> None:
        self.update_btn.setEnabled(True)
        self.update_btn.setText("Проверить обновления")
        if ok:
            QApplication.quit()
        else:
            QMessageBox.critical(self, "Ошибка обновления", msg)

    def _append_log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.appendPlainText(f"[{ts}] {msg}")

    def closeEvent(self, event: object) -> None:
        if self._host_server:
            self._host_server.stop()
        for v in self._viewers:
            v.close()
        super().closeEvent(event)  # type: ignore[arg-type]


def run_gui() -> int:
    app = QApplication.instance() or QApplication([])
    apply_adaptive_theme(app)
    app.styleHints().colorSchemeChanged.connect(lambda _scheme: apply_adaptive_theme(app))
    win = ReDeskMainWindow()
    win.show()
    return app.exec()
