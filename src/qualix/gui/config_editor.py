"""PyQt-based configuration editor for Qualix projects."""

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from qtpy import QtWidgets
    from qtpy.QtWidgets import (
        QScrollArea, QMessageBox, QVBoxLayout, QPushButton, QWidget,
        QMainWindow, QApplication, QStyle, QHBoxLayout, QLabel, QComboBox,
        QTabWidget, QGroupBox, QFormLayout, QLineEdit, QSpinBox, QCheckBox,
        QTextEdit, QFileDialog
    )
    from qtpy.QtGui import QFont
    from qtpy.QtCore import Qt, Signal
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

import logging

from qualix.core.config import RepositoryConfig, SubprojectConfig, ActionConfig
from qualix.gui.schema_builder import (
    get_extension_schema_registry,
    build_full_qualix_schema
)

logger = logging.getLogger(__name__)


class ConfigEditorWindow(QMainWindow):
    """Main window for Qualix configuration editing."""
    
    def __init__(
        self,
        config_path: Optional[Path] = None,
        on_save: Optional[Callable[[Dict[str, Any]], bool]] = None
    ):
        if not PYQT_AVAILABLE:
            raise ImportError("PyQt/PySide not available. Install with: pip install PyQt5")
            
        super().__init__()
        
        self.config_path = config_path
        self._on_save = on_save
        self._has_unsaved_changes = False
        self._config_data: Dict[str, Any] = {}
        
        # Load extensions
        self._load_extensions()
        
        # Load config if path provided
        if config_path and config_path.exists():
            self._load_config(config_path)
        else:
            self._config_data = self._get_default_config()
        
        self._build_ui()
        self.setWindowTitle("Qualix Configuration Editor")
        self.resize(1000, 700)
        self.center_window()
    
    def center_window(self):
        """Center the window on the screen."""
        screen = QApplication.primaryScreen()
        screen_geometry = screen.availableGeometry()
        window_geometry = self.frameGeometry()
        center_point = screen_geometry.center()
        window_geometry.moveCenter(center_point)
        self.move(window_geometry.topLeft())
    
    def _load_extensions(self):
        """Load configured extensions into schema registry."""
        registry = get_extension_schema_registry()
        
        # Try to load common extensions
        common_extensions = ['qualix_junit', 'qualix_gcov', 'qualix_custom', 'qualix_confluence',
                             'qualix_cppcheck', 'qualix_lizard']
        
        for ext_module in common_extensions:
            try:
                registry.register_extension(ext_module)
            except Exception as e:
                logger.warning(f"Could not load extension {ext_module}: {e}")
    
    def _load_config(self, config_path: Path):
        """Load configuration from file."""
        try:
            with open(config_path, 'r') as f:
                self._config_data = json.load(f)
        except Exception as e:
            logger.error(f"Error loading config: {e}")
            self._config_data = self._get_default_config()
    
    def _get_default_config(self) -> Dict[str, Any]:
        """Get default configuration structure."""
        return {
            "repository": "my-project",
            "description": "Project description",
            "version": "2.0",
            "database": {
                "type": "sqlite",
                "connection_string": "sqlite:///qualix.db"
            },
            "extensions": [],
            "subprojects": {},
            "tags": {}
        }
        if "extension_config_file" in self._config_data:
            config["extension_config_file"] = self._config_data["extension_config_file"]
    
    def _build_ui(self):
        """Build the user interface."""
        central_widget = QWidget()
        main_layout = QVBoxLayout(central_widget)
        
        # Tabs for different configuration sections
        self.tabs = QTabWidget()
        
        # Repository tab
        self.repo_tab = self._build_repository_tab()
        self.tabs.addTab(self.repo_tab, "Repository")
        
        # Database tab
        self.db_tab = self._build_database_tab()
        self.tabs.addTab(self.db_tab, "Database")
        
        # Extensions tab
        self.ext_tab = self._build_extensions_tab()
        self.tabs.addTab(self.ext_tab, "Extensions")
        
        # Subprojects tab
        self.subprojects_tab = self._build_subprojects_tab()
        self.tabs.addTab(self.subprojects_tab, "Subprojects & Actions")
        
        # JSON preview tab
        self.json_tab = self._build_json_tab()
        self.tabs.addTab(self.json_tab, "JSON Preview")
        
        main_layout.addWidget(self.tabs)
        
        # Action buttons
        button_layout = QHBoxLayout()
        
        save_btn = QPushButton("Save Configuration")
        save_btn.setIcon(self.style().standardIcon(QStyle.SP_DialogSaveButton))
        save_btn.clicked.connect(self._save_config)
        
        save_as_btn = QPushButton("Save As...")
        save_as_btn.clicked.connect(self._save_config_as)
        
        load_btn = QPushButton("Load...")
        load_btn.setIcon(self.style().standardIcon(QStyle.SP_DialogOpenButton))
        load_btn.clicked.connect(self._load_config_dialog)
        
        button_layout.addWidget(load_btn)
        button_layout.addStretch()
        button_layout.addWidget(save_btn)
        button_layout.addWidget(save_as_btn)
        
        main_layout.addLayout(button_layout)
        
        self.setCentralWidget(central_widget)
    
    def _build_repository_tab(self) -> QWidget:
        """Build repository configuration tab."""
        widget = QWidget()
        layout = QFormLayout(widget)
        
        self.repo_name = QLineEdit(self._config_data.get("repository", ""))
        self.repo_name.textChanged.connect(self._mark_changed)
        layout.addRow("Repository Name:", self.repo_name)
        
        self.repo_desc = QTextEdit(self._config_data.get("description", ""))
        self.repo_desc.setMaximumHeight(100)
        self.repo_desc.textChanged.connect(self._mark_changed)
        layout.addRow("Description:", self.repo_desc)
        
        self.repo_version = QLineEdit(self._config_data.get("version", "2.0"))
        self.repo_version.textChanged.connect(self._mark_changed)
        layout.addRow("Config Version:", self.repo_version)
        
        layout.addRow(QLabel("<i>Core repository metadata</i>"))
        
        return widget
    
    def _build_database_tab(self) -> QWidget:
        """Build database configuration tab."""
        widget = QWidget()
        layout = QFormLayout(widget)
        
        db_config = self._config_data.get("database", {})
        
        self.db_type = QComboBox()
        self.db_type.addItems(["sqlite", "postgresql", "mysql", "mongodb"])
        self.db_type.setCurrentText(db_config.get("type", "sqlite"))
        self.db_type.currentTextChanged.connect(self._mark_changed)
        layout.addRow("Database Type:", self.db_type)
        
        self.db_connection = QLineEdit(db_config.get("connection_string", "sqlite:///qualix.db"))
        self.db_connection.textChanged.connect(self._mark_changed)
        layout.addRow("Connection String:", self.db_connection)
        
        layout.addRow(QLabel("<i>Database connection configuration</i>"))
        
        return widget
    
    def _build_extensions_tab(self) -> QWidget:
        """Build extensions configuration tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        layout.addWidget(QLabel("<b>Installed Extensions</b>"))
        layout.addWidget(QLabel("Extensions are loaded from installed Python packages"))
        
        # List of available extensions
        registry = get_extension_schema_registry()
        extensions = registry.list_extensions()
        
        self.ext_checkboxes = {}
        configured_extensions = self._config_data.get("extensions", [])
        
        for ext_name in extensions:
            ext_info = registry.get_extension_info(ext_name)
            if ext_info:
                cb = QCheckBox(f"{ext_info['display_name']} ({ext_name})")
                cb.setChecked(ext_name in configured_extensions)
                cb.stateChanged.connect(self._mark_changed)
                cb.setToolTip(ext_info['description'])
                self.ext_checkboxes[ext_name] = cb
                layout.addWidget(cb)
        
        layout.addStretch()
        
        return widget
    
    def _build_subprojects_tab(self) -> QWidget:
        """Build subprojects and actions tab."""
        from qualix.gui.subproject_editor import SubprojectsEditorWidget
        
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        layout.addWidget(QLabel("<b>Subprojects and Actions</b>"))
        layout.addWidget(QLabel("Configure testing actions organized by subproject/module"))
        
        # Use interactive subproject editor
        subprojects_data = self._config_data.get("subprojects", {})
        self.subprojects_editor = SubprojectsEditorWidget(subprojects_data)
        self.subprojects_editor.subprojects_list.itemSelectionChanged.connect(self._mark_changed)
        layout.addWidget(self.subprojects_editor)
        
        help_text = QLabel(
            "<i>Tip: Use the JSON Preview tab for advanced editing. "
            "Each subproject can have multiple actions with different extensions.</i>"
        )
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        
        return widget
    
    def _build_json_tab(self) -> QWidget:
        """Build JSON preview/edit tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        layout.addWidget(QLabel("<b>JSON Configuration</b>"))
        
        self.json_editor = QTextEdit()
        self.json_editor.setFont(QFont("Courier", 10))
        self.json_editor.setText(json.dumps(self._config_data, indent=2))
        self.json_editor.textChanged.connect(self._on_json_changed)
        
        layout.addWidget(self.json_editor)
        
        validate_btn = QPushButton("Validate JSON")
        validate_btn.clicked.connect(self._validate_json)
        layout.addWidget(validate_btn)
        
        return widget
    
    def _on_json_changed(self):
        """Handle JSON editor changes."""
        self._mark_changed()
    
    def _validate_json(self):
        """Validate JSON syntax and schema."""
        try:
            json_text = self.json_editor.toPlainText()
            data = json.loads(json_text)
            
            # Try to validate with Pydantic
            RepositoryConfig(**data)
            
            QMessageBox.information(
                self,
                "Validation Success",
                "Configuration is valid!"
            )
        except json.JSONDecodeError as e:
            QMessageBox.warning(
                self,
                "JSON Syntax Error",
                f"Invalid JSON: {str(e)}"
            )
        except Exception as e:
            QMessageBox.warning(
                self,
                "Validation Error",
                f"Configuration validation failed: {str(e)}"
            )
    
    def _mark_changed(self):
        """Mark configuration as having unsaved changes."""
        self._has_unsaved_changes = True
        self.setWindowTitle("Qualix Configuration Editor - *Unsaved Changes*")
    
    def _collect_config(self) -> Dict[str, Any]:
        """Collect configuration from UI widgets."""
        config = {
            "repository": self.repo_name.text(),
            "description": self.repo_desc.toPlainText(),
            "version": self.repo_version.text(),
            "database": {
                "type": self.db_type.currentText(),
                "connection_string": self.db_connection.text()
            },
            "extensions": [
                ext_name for ext_name, cb in self.ext_checkboxes.items()
                if cb.isChecked()
            ],
            "subprojects": self.subprojects_editor.get_subprojects_data(),
            "tags": {}
        }
        
        # Try to parse tags from JSON tab
        try:
            json_data = json.loads(self.json_editor.toPlainText())
            config["tags"] = json_data.get("tags", {})
            if "extension_config_file" in json_data:
                config["extension_config_file"] = json_data["extension_config_file"]
        except:
            pass
        
        return config
    
    def _save_config(self):
        """Save configuration to file."""
        if not self.config_path:
            self._save_config_as()
            return
        
        try:
            config = self._collect_config()
            
            with open(self.config_path, 'w') as f:
                json.dump(config, f, indent=2)
            
            self._has_unsaved_changes = False
            self.setWindowTitle("Qualix Configuration Editor")
            
            QMessageBox.information(
                self,
                "Save Successful",
                f"Configuration saved to {self.config_path}"
            )
            
            if self._on_save:
                self._on_save(config)
                
        except Exception as e:
            QMessageBox.critical(
                self,
                "Save Error",
                f"Failed to save configuration: {str(e)}"
            )
    
    def _save_config_as(self):
        """Save configuration to a new file."""
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Configuration As",
            "qualix.json",
            "JSON Files (*.json);;All Files (*)"
        )
        
        if file_path:
            self.config_path = Path(file_path)
            self._save_config()
    
    def _load_config_dialog(self):
        """Load configuration from file dialog."""
        if self._has_unsaved_changes:
            response = QMessageBox.question(
                self,
                "Unsaved Changes",
                "You have unsaved changes. Continue loading?",
                QMessageBox.Yes | QMessageBox.No
            )
            if response == QMessageBox.No:
                return
        
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Configuration",
            "",
            "JSON Files (*.json);;All Files (*)"
        )
        
        if file_path:
            self.config_path = Path(file_path)
            self._load_config(self.config_path)
            self._refresh_ui()
    
    def _refresh_ui(self):
        """Refresh UI with loaded config."""
        # Refresh all widgets with new config data
        self.repo_name.setText(self._config_data.get("repository", ""))
        self.repo_desc.setText(self._config_data.get("description", ""))
        self.repo_version.setText(self._config_data.get("version", "2.0"))
        
        db_config = self._config_data.get("database", {})
        self.db_type.setCurrentText(db_config.get("type", "sqlite"))
        self.db_connection.setText(db_config.get("connection_string", "sqlite:///qualix.db"))
        
        configured_extensions = self._config_data.get("extensions", [])
        for ext_name, cb in self.ext_checkboxes.items():
            cb.setChecked(ext_name in configured_extensions)
        
        # Refresh subprojects editor
        subprojects_data = self._config_data.get("subprojects", {})
        self.subprojects_editor.subprojects_data = subprojects_data
        self.subprojects_editor._populate_subprojects_list()
        
        self.json_editor.setText(json.dumps(self._config_data, indent=2))
        
        self._has_unsaved_changes = False
        self.setWindowTitle("Qualix Configuration Editor")
    
    def closeEvent(self, event):
        """Handle window close event."""
        if self._has_unsaved_changes:
            response = QMessageBox.question(
                self,
                "Unsaved Changes",
                "You have unsaved changes. Save before closing?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel
            )
            
            if response == QMessageBox.Save:
                self._save_config()
                event.accept()
            elif response == QMessageBox.Discard:
                event.accept()
            else:
                event.ignore()
        else:
            event.accept()


def launch_config_editor(config_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Launch the interactive configuration editor.
    
    Args:
        config_path: Optional path to existing configuration file
        
    Returns:
        Updated configuration dict if saved, None otherwise
    """
    if not PYQT_AVAILABLE:
        raise ImportError(
            "PyQt/PySide is required for GUI. Install with: pip install PyQt5 pyqtschema"
        )
    
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    
    config_file = Path(config_path) if config_path else None
    
    saved_config = None
    
    def on_save(config: Dict[str, Any]) -> bool:
        nonlocal saved_config
        saved_config = config
        return True
    
    editor = ConfigEditorWindow(config_file, on_save=on_save)
    editor.show()
    
    app.exec_()
    
    return saved_config
