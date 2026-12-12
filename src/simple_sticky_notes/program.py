#!/usr/bin/env python3
"""
Sticky Notes simples em PyQt5 - Versão com salvamento otimizado
"""

import os
# Workaround para Wayland
if os.environ.get("XDG_SESSION_TYPE") == "wayland":
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
   
import sys
import json
import signal
import subprocess

from PyQt5.QtWidgets import (
    QApplication, QWidget, QTextEdit, QTextBrowser, QPushButton, QVBoxLayout, QHBoxLayout,
    QMenu, QAction, QColorDialog, QFontDialog, QSystemTrayIcon, QMessageBox, QLabel,
    QSizePolicy, QGridLayout
)
from PyQt5.QtCore import Qt, QSize, QTimer, QUrl, QPoint
from PyQt5.QtGui import (
    QIcon, QFont, QColor, QCursor, QDesktopServices, QFontDatabase,
    QTextCharFormat, QSyntaxHighlighter
)
import uuid


import simple_sticky_notes.about as about
import simple_sticky_notes.modules.configure as configure 
from simple_sticky_notes.modules.resources import resource_path

from simple_sticky_notes.modules.wabout    import show_about_window
from simple_sticky_notes.desktop import create_desktop_file, create_desktop_directory, create_desktop_menu


# ---------- Path to config file ----------
CONFIG_PATH = os.path.join( os.path.expanduser("~"),
                            ".config", 
                            about.__package__, 
                            "config.json" )

DEFAULT_CONTENT={   
    "indicator_configure": "Configure",
    "indicator_about": "About",
    "indicator_coffee": "Coffee",
    "indicator_new_note": "New note",
    "indicator_show_notes": "Show all",
    "indicator_hide_notes": "Hide all",
    "indicator_markdown_preview": "Markdown",
    "indicator_change_font": "Change font",
    "indicator_exit": "Exit",
    "note_width": 250,
    "note_height": 180,
    "note_pos_col": 100,
    "note_pos_lin": 100,
    "note_bg_color": "#ffff99",
    "note_text_color": "#000000",
    "note_fontfamily": "Sans",
    "note_fontsize": 12,
    "emoji_menu": "⏰☕⬜✅❎❌👉👈👍👎➕➖🌞🌙⭐🔴🟡🟢🔵😀😘🙁👀🚨🚩📌📍📎🚴💾📁📈📉📊🍷🍺🍰🍿🎵🎉🠈🠊🡆🡄🡸🡺",
    "emoji_menu_columns": 12,
    "note_btn_drag": "Move the sticky note",
    "note_btn_new": "Add a new sticky note",
    "note_btn_lock": "Lock this sticky note",
    "note_locked_markdown_preview": False,
    "note_btn_menu": "Open the menu",
    "note_btn_emoji": "Emoji menu",
    "note_btn_close": "Delete thi sticky note",
    "menu_action_color": "Change background color",
    "menu_action_text": "Change text color",
    "menu_action_font": "Change font",
    "menu_action_lock": "Lock",
    "menu_action_unlock": "Unlock",
    "dialog_action_color": "Choose the background color",
    "dialog_action_text": "Choose the text color",
    "dialog_action_font": "Choose the font",
    "dialog_action_delete": "Delete note",
    "dialog_action_delete_confirm": "Are you sure you want to delete this note?",
}

configure.verify_default_config(CONFIG_PATH,default_content=DEFAULT_CONTENT)

CONFIG=configure.load_config(CONFIG_PATH)

def configured_note_font():
    font = QFont(CONFIG["note_fontfamily"])
    font.setPointSize(int(CONFIG["note_fontsize"]))
    return font


EMOJI_FONT_FAMILIES = (
    "Noto Color Emoji", "Apple Color Emoji", "Segoe UI Emoji",
    "Twemoji Mozilla", "Emoji One"
)


def preferred_emoji_font_family():
    available = {family.casefold(): family for family in QFontDatabase().families()}
    return next(
        (available[name.casefold()] for name in EMOJI_FONT_FAMILIES
         if name.casefold() in available),
        None
    )


class EmojiFontHighlighter(QSyntaxHighlighter):
    """Aplica uma fonte de emoji aos glifos sem alterar o texto armazenado."""

    def __init__(self, document):
        super().__init__(document)
        self.emoji_family = preferred_emoji_font_family()

    @staticmethod
    def _is_emoji_component(codepoint):
        return (
            0x1F000 <= codepoint <= 0x1FAFF or
            0x2300 <= codepoint <= 0x23FF or
            0x2600 <= codepoint <= 0x27BF or
            0x2B00 <= codepoint <= 0x2BFF or
            0x1F3FB <= codepoint <= 0x1F3FF or
            codepoint in (0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139,
                          0x3030, 0x303D, 0x3297, 0x3299, 0xFE0E, 0xFE0F,
                          0x200D, 0x20E3)
        )

    def highlightBlock(self, text):
        if not self.emoji_family:
            return
        emoji_format = QTextCharFormat()
        emoji_format.setFontFamily(self.emoji_family)
        position = 0
        for character in text:
            codepoint = ord(character)
            utf16_length = 2 if codepoint > 0xFFFF else 1
            if self._is_emoji_component(codepoint):
                self.setFormat(position, utf16_length, emoji_format)
            position += utf16_length

# ------------------------------------------------------------------------------


class StickyNote(QWidget):
    """Janela de nota individual"""
    def __init__(self, noteset, note_data=None):
        super().__init__()
       
        self.resizing = False
        self.resize_hitbox = 40
       
        self.noteset = noteset
        self.uuid = note_data.get('uuid', str(uuid.uuid4())) if note_data else str(uuid.uuid4())
        self.body = note_data.get('body', '') if note_data else ''
        self.properties = note_data.get('properties', {}) if note_data else {}
        self.category = note_data.get('cat', '') if note_data else ''
        
        self.locked = self.properties.get('locked', False)
        self.bg_color = QColor(self.properties.get('bg_color', CONFIG["note_bg_color"]))
        self.text_color = QColor(self.properties.get('text_color', CONFIG["note_text_color"]))
        saved_font = self.properties.get('font')
        self.font = configured_note_font()
        if saved_font:
            font_fields = saved_font.split(',')
            if len(font_fields) <= 20:
                candidate_font = QFont()
                if candidate_font.fromString(saved_font):
                    self.font = candidate_font
                elif len(font_fields) >= 2:
                    # Recupera família e tamanho de serializações antigas inválidas.
                    try:
                        self.font = QFont(font_fields[0])
                        self.font.setPointSize(int(float(font_fields[1])))
                    except ValueError:
                        pass
            else:
                # Algumas versões gravaram a descrição repetida; use os dois
                # primeiros campos, que ainda contêm família e tamanho.
                try:
                    self.font = QFont(font_fields[0])
                    self.font.setPointSize(int(float(font_fields[1])))
                except (ValueError, IndexError):
                    pass
        
        self.save_timer = None

        self.setWindowFlag(Qt.Tool, True)
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setMinimumSize(180, 120)
       
        self.init_ui()
        self.load_state()

    def init_ui(self):
        """Cria a interface da nota"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)

        # === TOOLBAR ===
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(0)
       
        self.toolbar_widget = QWidget()
        self.toolbar_widget.setMouseTracking(True)
        self.toolbar_widget.setCursor(Qt.ArrowCursor)
        self.toolbar_widget.setLayout(toolbar)

        self.btn_drag = QPushButton()
        self.btn_new = QPushButton()
        self.btn_lock = QPushButton()
        self.btn_menu = QPushButton()
        self.btn_emoji = QPushButton()
        self.btn_close = QPushButton()

        # Adiciona os botões da esquerda
        for btn, icon_name, tooltip in [
            (self.btn_drag, "move", CONFIG["note_btn_drag"]),
            (self.btn_new,  "add",  CONFIG["note_btn_new"]),
            (self.btn_lock, "lock", CONFIG["note_btn_lock"]),
            (self.btn_menu, "menu", CONFIG["note_btn_menu"]),
            (self.btn_emoji, "emoji", CONFIG["note_btn_emoji"])
        ]:
            icon_path = resource_path("icons",f"{icon_name}.svg")
            btn.setFixedSize(28, 28)
            btn.setToolTip(tooltip)
            btn.setIcon(QIcon(icon_path))
            btn.setIconSize(QSize(20, 20))
            btn.setFlat(True)
            btn.setCursor(Qt.ArrowCursor)
            toolbar.addWidget(btn)

        emoji_family = preferred_emoji_font_family()

        self.emoji_popup = QWidget(self, Qt.Popup)
        self.emoji_popup.setObjectName("emojiPopup")
        self.emoji_popup.setStyleSheet("""
            QWidget#emojiPopup {
                background-color: #ffffff;
                border: 1px solid #b0b0b0;
                border-radius: 6px;
            }
            QWidget#emojiPopup QPushButton {
                background: transparent;
                border: none;
                border-radius: 4px;
                font-size: 18px;
            }
            QWidget#emojiPopup QPushButton:hover {
                background-color: #e8e8e8;
            }
        """)
        emoji_grid = QGridLayout(self.emoji_popup)
        emoji_grid.setContentsMargins(6, 6, 6, 6)
        emoji_grid.setHorizontalSpacing(2)
        emoji_grid.setVerticalSpacing(2)
        emoji_columns = max(1, int(CONFIG.get("emoji_menu_columns", 12)))
        for index, emoji in enumerate(CONFIG.get("emoji_menu", "")):
            emoji_button = QPushButton(emoji)
            emoji_button.setFixedSize(32, 32)
            emoji_button.setFlat(True)
            emoji_button.setCursor(Qt.PointingHandCursor)
            if emoji_family:
                emoji_button_font = QFont(emoji_family)
                emoji_button_font.setPointSize(14)
                emoji_button.setFont(emoji_button_font)
            emoji_button.clicked.connect(
                lambda checked=False, value=emoji: self.insert_emoji(value)
            )
            emoji_grid.addWidget(emoji_button, index // emoji_columns, index % emoji_columns)

        # Área expansível que mantém o botão de fechar afastado e também move a nota.
        self.drag_area = QWidget()
        self.drag_area.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.drag_area.setCursor(Qt.SizeAllCursor)
        self.drag_area.setToolTip(CONFIG["note_btn_drag"])
        self.drag_area.mousePressEvent = self.drag_mouse_press
        toolbar.addWidget(self.drag_area, 1)

        # Botão de fechar (fica sozinho à direita)
        icon_path = resource_path("icons","close.svg")
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.setToolTip(CONFIG["note_btn_close"])
        self.btn_close.setIcon(QIcon(icon_path))
        self.btn_close.setIconSize(QSize(20, 20))
        self.btn_close.setFlat(True)
        self.btn_close.setCursor(Qt.ArrowCursor)
        toolbar.addWidget(self.btn_close)
        
        # === ESTILO DO MENU (muito importante para notas claras) ===
        self.menu_style = """
            QMenu {
                background-color: #ffffff;
                border: 1px solid #c0c0c0;
                border-radius: 6px;
                padding: 4px;
                color: #000000;
                font-size: 13px;
            }
            QMenu::item {
                padding: 6px 25px 6px 25px;
                border-radius: 4px;
                color: #000000;
            }
            QMenu::item:selected {
                background-color: #e0e0e0;
                color: #000000;
            }
            QMenu::item:disabled {
                color: #aaaaaa;
            }
        """

        # Configurações do btn_drag
        self.btn_drag.setCursor(Qt.SizeAllCursor)
        self.btn_drag.mousePressEvent = self.drag_mouse_press

        layout.addWidget(self.toolbar_widget)

        # Área de texto
        self.text_edit = QTextEdit()
        self.text_edit.setPlainText(self.body)
        self.text_edit.textChanged.connect(self.on_text_changed)
        self.text_edit.setContextMenuPolicy(Qt.CustomContextMenu)
        self.text_edit.customContextMenuRequested.connect(self.show_text_context_menu)
        self.text_edit.viewport().setCursor(Qt.IBeamCursor)
        layout.addWidget(self.text_edit)

        self.markdown_preview = QTextBrowser()
        self.markdown_preview.setFrameShape(QTextBrowser.NoFrame)
        self.markdown_preview.setOpenLinks(False)
        self.markdown_preview.setOpenExternalLinks(False)
        self.markdown_preview.setContextMenuPolicy(Qt.CustomContextMenu)
        self.markdown_preview.customContextMenuRequested.connect(
            self.show_markdown_context_menu
        )
        self.markdown_preview.hide()
        layout.addWidget(self.markdown_preview)

        self.text_emoji_highlighter = EmojiFontHighlighter(self.text_edit.document())
        self.markdown_emoji_highlighter = EmojiFontHighlighter(
            self.markdown_preview.document()
        )
        
        icon_path = resource_path("icons","resizer.svg")
        self.resize_handle = QLabel(self)
        self.resize_handle.setPixmap(QIcon(icon_path).pixmap(20, 20))
        self.resize_handle.resize(20, 20)

        self.btn_new.clicked.connect(self.noteset.new_note)
        self.btn_lock.clicked.connect(self.toggle_lock)
        self.btn_menu.clicked.connect(self.show_menu)
        self.btn_emoji.clicked.connect(self.show_emoji_popup)
        self.btn_close.clicked.connect(self.delete_note)

        self.setMouseTracking(True)
        self.update_style()
        
        

    def update_style(self):
        r, g, b, _ = self.bg_color.getRgb()
        self.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({r}, {g}, {b});
                border-radius: 8px;
            }}
            QTextEdit {{
                background-color: transparent;
                color: {self.text_color.name()};
                border: none;
                selection-background-color: #666666;
                selection-color: white;
            }}
            QTextBrowser {{
                background-color: transparent;
                color: {self.text_color.name()};
                border: none;
            }}
            QPushButton {{
                background: transparent;
                border: none;
            }}
            QPushButton:hover {{
                background: rgba(255,255,255,80);
                border-radius: 4px;
            }}
        """)
        self.text_edit.setFont(self.font)
        self.markdown_preview.setFont(self.font)

    def load_state(self):
        pos = self.properties.get('position', [CONFIG["note_pos_col"], CONFIG["note_pos_lin"]])
        size = self.properties.get('size', [CONFIG["note_width"], CONFIG["note_height"] ])
        self.move(pos[0], pos[1])
        self.resize(size[0], size[1])
        self.set_locked_state(self.locked)

    # ====================== SALVAMENTO ======================
    def save_note(self, immediate=False):
        self.properties = {
            'position': [self.pos().x(), self.pos().y()],
            'size': [self.width(), self.height()],
            'locked': self.locked,
            'bg_color': self.bg_color.name(),
            'text_color': self.text_color.name(),
            'font': self.font.toString()
        }

        if immediate:
            self.noteset.save_all()
        else:
            if self.save_timer is None:
                self.save_timer = QTimer()
                self.save_timer.setSingleShot(True)
                self.save_timer.timeout.connect(self.noteset.save_all)
            self.save_timer.start(800)

    def on_text_changed(self):
        self.save_note(immediate=False)

    # ====================== MOVIMENTO ======================
    def moveEvent(self, event):
        """Salva posição quando a janela é movida"""
        super().moveEvent(event)
        self.save_note(immediate=False)   # debounce também no movimento

    # ====================== RESIZE ======================
    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if self.is_in_resize_zone(event.pos()):
            self.resizing = True
            self.resize_start_pos = event.globalPos()
            self.resize_start_size = self.size()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.resizing:
            delta = event.globalPos() - self.resize_start_pos
            self.resize(
                max(self.minimumWidth(), self.resize_start_size.width() + delta.x()),
                max(self.minimumHeight(), self.resize_start_size.height() + delta.y())
            )
            event.accept()
            return

        if self.is_in_resize_zone(event.pos()):
            self.setCursor(Qt.SizeFDiagCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if self.resizing:
            self.resizing = False
            self.save_note(immediate=True)
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_handle.move(
            self.width() - self.resize_handle.width() - 2,
            self.height() - self.resize_handle.height() - 2
        )

    def is_in_resize_zone(self, pos):
        return (pos.x() >= self.width() - self.resize_hitbox and
                pos.y() >= self.height() - self.resize_hitbox)

    # ====================== OUTRAS AÇÕES ======================
    def toggle_lock(self):
        self.set_locked_state(not self.locked)

    def set_locked_state(self, locked):
        self.locked = locked
        self.btn_emoji.setEnabled(not locked)
        if locked:
            self.emoji_popup.hide()
        self.update_locked_display()
        icon_name = "lock" if locked else "unlock"
        icon_path = resource_path("icons", f"{icon_name}.svg")
        self.btn_lock.setIcon(QIcon(icon_path))
        self.save_note(immediate=True)

    def update_locked_display(self):
        markdown_preview_enabled = bool(CONFIG.get("note_locked_markdown_preview", True))
        show_markdown = self.locked and markdown_preview_enabled
        self.text_edit.setReadOnly(self.locked)
        self.text_edit.setVisible(not show_markdown)
        self.markdown_preview.setVisible(show_markdown)
        if show_markdown:
            self.markdown_preview.setMarkdown(self.text_edit.toPlainText())

    def show_emoji_popup(self):
        if self.locked or not CONFIG.get("emoji_menu"):
            return
        position = self.btn_emoji.mapToGlobal(QPoint(0, self.btn_emoji.height()))
        self.emoji_popup.move(position)
        self.emoji_popup.adjustSize()
        self.emoji_popup.show()

    def insert_emoji(self, emoji):
        if self.locked:
            return
        cursor = self.text_edit.textCursor()
        cursor.insertText(emoji)
        self.text_edit.setTextCursor(cursor)
        self.text_edit.setFocus()
        self.emoji_popup.hide()


    def show_text_context_menu(self, pos):
        self.show_styled_context_menu(self.text_edit, pos)

    def show_markdown_context_menu(self, pos):
        self.show_styled_context_menu(self.markdown_preview, pos)

    def show_styled_context_menu(self, text_widget, pos):
        menu = text_widget.createStandardContextMenu()
        menu.setStyleSheet(self.menu_style)
        menu.exec_(text_widget.mapToGlobal(pos))

    def show_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(self.menu_style)   # ← aplica o estilo
        
        action_color = QAction(CONFIG["menu_action_color"], self)
        action_color.triggered.connect(self.change_bg_color)
        menu.addAction(action_color)

        action_text = QAction(CONFIG["menu_action_text"], self)
        action_text.triggered.connect(self.change_text_color)
        menu.addAction(action_text)

        action_font = QAction(CONFIG["menu_action_font"], self)
        action_font.triggered.connect(self.change_font)
        menu.addAction(action_font)

        menu.addSeparator()
        lock_action = QAction(CONFIG["menu_action_lock"] if not self.locked else CONFIG["menu_action_unlock"], self)
        lock_action.triggered.connect(self.toggle_lock)
        menu.addAction(lock_action)

        menu.exec_(QCursor.pos())

    def change_bg_color(self):
        color = QColorDialog.getColor(self.bg_color, self, CONFIG["dialog_action_color"])
        if color.isValid():
            self.bg_color = color
            self.update_style()
            self.save_note(immediate=True)

    def change_text_color(self):
        color = QColorDialog.getColor(self.text_color, self, CONFIG["dialog_action_text"])
        if color.isValid():
            self.text_color = color
            self.update_style()
            self.save_note(immediate=True)

    def change_font(self):
        font, ok = QFontDialog.getFont(self.font, self, CONFIG["dialog_action_font"])
        if ok:
            self.font = font
            self.update_style()
            self.save_note(immediate=True)

    def delete_note(self):
        reply = QMessageBox.question(   self, 
                                        CONFIG["dialog_action_delete"],
                                        CONFIG["dialog_action_delete_confirm"],
                                        QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.noteset.delete_note(self)
            self.close()

    def drag_mouse_press(self, event):
        if event.button() == Qt.LeftButton:
            handle = self.windowHandle()
            if handle is not None:
                handle.startSystemMove()
            event.accept()



class NoteSet:
    """Gerencia todas as notas"""
    def __init__(self, app):
        self.app = app
        self.notes = []
        self.notes_path = os.path.join(os.path.dirname(CONFIG_PATH), "stickynotes.conf.json")

    def load_notes(self):
        try:
            with open(self.notes_path, "r", encoding="utf-8") as notes_file:
                data = json.load(notes_file)
        except FileNotFoundError:
            data = []
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            print(f"Não foi possível ler {self.notes_path}: {error}")
            data = []
        for note_data in data:
            note = StickyNote(self, note_data)
            self.notes.append(note)
            note.show()

    def new_note(self):
        note = StickyNote(self)
        self.notes.append(note)
        note.show()
        self.save_all()

    def delete_note(self, note_widget):
        if note_widget in self.notes:
            self.notes.remove(note_widget)
        self.save_all()

    def save_all(self):
        """Salva todas as notas"""
        data = []
        for note in self.notes:
            if not note.isVisible():
                continue
            note_data = {
                'uuid': note.uuid,
                'body': note.text_edit.toPlainText(),
                'properties': note.properties,
                'cat': note.category
            }
            data.append(note_data)
        os.makedirs(os.path.dirname(self.notes_path), exist_ok=True)
        with open(self.notes_path, "w", encoding="utf-8") as notes_file:
            json.dump(data, notes_file, ensure_ascii=False, indent=4)

    def show_all(self):
        for note in self.notes:
            note.show()

    def hide_all(self):
        for note in self.notes:
            note.hide()


class IndicatorStickyNotes(QApplication):
    """Aplicação principal"""
    def __init__(self, argv):
        super().__init__(argv)
        self.setQuitOnLastWindowClosed(False)
        self.noteset = NoteSet(self)

       
        ## Icon
        # Get base directory for icons
        self.icon_path = resource_path("icons", "logo.png")
        self.setWindowIcon(QIcon(self.icon_path)) 
        
        
        # Tray Icon
        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(QIcon(self.icon_path))
        self.tray.setVisible(True)
        self.create_tray_menu()

        # Carregar notas
        self.noteset.load_notes()
        if not self.noteset.notes:
            self.noteset.new_note()

    def _open_file_in_text_editor(self, filepath):
        if os.name == 'nt':  # Windows
            os.startfile(filepath)
        elif os.name == 'posix':  # Linux/macOS
            subprocess.run(['xdg-open', filepath])
            
    def open_configure_editor(self):
        self._open_file_in_text_editor(CONFIG_PATH)

    def open_about(self):
        data={
            "version": about.__version__,
            "package": about.__package__,
            "program_name": about.__program_name__,
            "author": about.__author__,
            "email": about.__email__,
            "description": about.__description__,
            "url_source": about.__url_source__,
            "url_doc": about.__url_doc__,
            "url_funding": about.__url_funding__,
            "url_bugs": about.__url_bugs__
        }
        show_about_window(data,self.icon_path)

    def on_coffee_action_click(self):
        QDesktopServices.openUrl(QUrl("https://ko-fi.com/trucomanx"))

    def change_global_font(self):
        font, accepted = QFontDialog.getFont(
            configured_note_font(),
            None,
            CONFIG["dialog_action_font"]
        )
        if not accepted:
            return

        CONFIG["note_fontfamily"] = font.family()
        CONFIG["note_fontsize"] = font.pointSize()
        configure.save_config(CONFIG_PATH, CONFIG)

        for note in self.noteset.notes:
            note.font = QFont(font)
            note.update_style()
            note.save_note(immediate=True)

    def create_tray_menu(self):
        menu = QMenu()
        
        # New
        self.new_action = QAction( QIcon(resource_path('icons', 'add.svg')), 
                                    CONFIG["indicator_new_note"], 
                                    self)
        self.new_action.triggered.connect(self.noteset.new_note)
        menu.addAction(self.new_action)
        
        #
        menu.addSeparator()
        
        # Show
        self.show_action = QAction( QIcon(resource_path('icons', 'fullscreen.svg')), 
                                    CONFIG["indicator_show_notes"], 
                                    self)
        self.show_action.triggered.connect(self.noteset.show_all)
        menu.addAction(self.show_action)
        
        
        # Hide
        self.hide_action = QAction( QIcon(resource_path('icons', 'fullscreen-exit.svg')), 
                                    CONFIG["indicator_hide_notes"], 
                                    self)
        self.hide_action.triggered.connect(self.noteset.hide_all)
        menu.addAction(self.hide_action)

        # Toggle locked-note Markdown preview
        self.markdown_preview_action = QAction(
            CONFIG["indicator_markdown_preview"], self
        )
        self.markdown_preview_action.setCheckable(True)
        self.markdown_preview_action.setChecked(
            bool(CONFIG.get("note_locked_markdown_preview", True))
        )
        self.markdown_preview_action.toggled.connect(self.set_markdown_preview_enabled)
        menu.addAction(self.markdown_preview_action)

        # Global font size
        self.change_font_action = QAction(
            QIcon(resource_path("icons","snap-text-baseline-22.svg")),
            CONFIG["indicator_change_font"],
            self
        )
        self.change_font_action.triggered.connect(self.change_global_font)
        menu.addAction(self.change_font_action)
        
        #
        menu.addSeparator()
        
        # Configure
        self.configure_action = QAction(QIcon(resource_path('icons', 'applications-system.svg')),
                                        CONFIG["indicator_configure"], 
                                        self)
        self.configure_action.triggered.connect(self.open_configure_editor)
        menu.addAction(self.configure_action)
        
        # About
        self.about_action = QAction(QIcon(resource_path('icons', 'status_help.png')), 
                                    CONFIG["indicator_about"], 
                                    self)
        self.about_action.triggered.connect(self.open_about)
        menu.addAction(self.about_action)
        
        # Coffee
        self.coffee_action = QAction(   QIcon(resource_path('icons', 'emote-love.png')), 
                                        CONFIG["indicator_coffee"], 
                                        self)
        self.coffee_action.triggered.connect(self.on_coffee_action_click)
        menu.addAction(self.coffee_action)
        
        # Exit
        self.quit_action = QAction(CONFIG["indicator_exit"])
        self.quit_action.setIcon(QIcon(resource_path('icons', 'application-exit.png')))
        self.quit_action.triggered.connect(self.quit)
        menu.addAction(self.quit_action)

        self.tray.setContextMenu(menu)

    def set_markdown_preview_enabled(self, enabled):
        CONFIG["note_locked_markdown_preview"] = bool(enabled)
        configure.save_config(CONFIG_PATH, CONFIG)
        for note in self.noteset.notes:
            note.update_locked_display()

    def quit(self):
        self.noteset.save_all()
        super().quit()

def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
       

    icon_path=resource_path("icons", "logo.png")
    extras=""
    keywords=";".join(about.__keywords__)
    
    directory_name     = about.__desktop_directory_name__
    directory_longname = about.__desktop_directory_longname__
    directory_comment  = about.__desktop_directory_comment__
    categories         = about.__desktop_categories__
    
    create_desktop_directory(   directory_name = directory_name,
                                long_name = directory_longname,
                                comment = directory_comment   )
    
    create_desktop_menu(    directory_name = directory_name,
                            basename = directory_name  )
    
    create_desktop_file(os.path.join("~",".local","share","applications"), 
                        program_name=about.__program_name__,
                        extras=extras,
                        keywords=keywords,
                        categories=categories,
                        icon_path=icon_path)
    
    for n in range(len(sys.argv)):
        if sys.argv[n] == "--autostart":
            create_desktop_directory(   directory_name = directory_name,
                                        long_name = directory_longname,
                                        comment = directory_comment,
                                        overwrite = True)
            
            create_desktop_menu(directory_name = directory_name,
                                basename = directory_name,
                                overwrite = True )
            
            create_desktop_file(os.path.join("~",".config","autostart"), 
                                overwrite=True, 
                                program_name=about.__program_name__,
                                extras=extras,
                                keywords=keywords,
                                categories=categories,
                                icon_path=icon_path)
            return
        if sys.argv[n] == "--applications":
            create_desktop_directory(   directory_name = directory_name,
                                        long_name = directory_longname,
                                        comment = directory_comment,
                                        overwrite = True)
            
            create_desktop_menu(directory_name = directory_name,
                                basename = directory_name,
                                overwrite = True )
            
            create_desktop_file(os.path.join("~",".local","share","applications"), 
                                overwrite=True, 
                                program_name=about.__program_name__,
                                extras=extras,
                                keywords=keywords,
                                categories=categories,
                                icon_path=icon_path )
            return
    
    app = IndicatorStickyNotes(sys.argv)
    app.setApplicationName(about.__package__) # xprop WM_CLASS # *.desktop -> StartupWMClass  
    sys.exit(app.exec_())
    
if __name__ == "__main__":

    main()
