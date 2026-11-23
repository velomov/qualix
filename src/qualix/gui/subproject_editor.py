"""Subproject and action editor widget for interactive configuration."""

from typing import Any, Dict, List, Optional, Type

try:
    from qtpy.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
        QScrollArea, QGroupBox, QFormLayout, QLineEdit, QSpinBox, QCheckBox,
        QListWidget, QListWidgetItem, QStackedWidget, QMessageBox, QDialog,
        QDialogButtonBox, QTabWidget
    )
    from qtpy.QtCore import Qt
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

from pydantic import BaseModel

from qualix.core.config import ActionConfig, SubprojectConfig
from qualix.gui.schema_builder import get_extension_schema_registry
from qualix.gui.pydantic_form_builder import PydanticFormBuilder

import logging

logger = logging.getLogger(__name__)


class ActionEditorDialog(QDialog):
    """Dialog for editing a single action."""
    
    def __init__(
        self,
        action_name: Optional[str] = None,
        action_config: Optional[Dict[str, Any]] = None,
        parent=None
    ):
        super().__init__(parent)
        self.action_name = action_name
        self.action_config = action_config or {}
        self.result_action = None
        
        self.setWindowTitle(f"Edit Action: {action_name or 'New Action'}")
        self.resize(600, 500)
        
        self._build_ui()
    
    def _build_ui(self):
        """Build the dialog UI."""
        layout = QVBoxLayout(self)
        
        # Action name
        name_layout = QHBoxLayout()
        name_layout.addWidget(QLabel("Action Name:"))
        self.name_input = QLineEdit(self.action_name or "")
        name_layout.addWidget(self.name_input)
        layout.addLayout(name_layout)
        
        # Extension and action selector
        ext_layout = QHBoxLayout()
        ext_layout.addWidget(QLabel("Extension:Action"))
        
        registry = get_extension_schema_registry()
        self.extension_action_combo = QComboBox()
        
        # Populate with available actions
        for ext_name in sorted(registry.list_extensions()):
            for action_name in sorted(registry.list_actions(ext_name)):
                display_name = f"{ext_name}:{action_name}"
                self.extension_action_combo.addItem(display_name, (ext_name, action_name))
        
        # Set current if editing
        if self.action_config.get('extension'):
            current_ext_action = self.action_config.get('extension')
            index = self.extension_action_combo.findData(
                tuple(current_ext_action.split(':', 1)) if ':' in current_ext_action else (current_ext_action, 'default')
            )
            if index >= 0:
                self.extension_action_combo.setCurrentIndex(index)
        
        self.extension_action_combo.currentDataChanged.connect(self._on_extension_action_changed)
        ext_layout.addWidget(self.extension_action_combo)
        layout.addLayout(ext_layout)
        
        # Configuration form (dynamic)
        self.config_container = QWidget()
        self.config_layout = QVBoxLayout(self.config_container)
        
        scroll = QScrollArea()
        scroll.setWidget(self.config_container)
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        
        # Update form for current selection
        self._update_config_form()
        
        # Buttons
        button_layout = QHBoxLayout()
        ok_button = QPushButton("OK")
        ok_button.clicked.connect(self._on_ok)
        cancel_button = QPushButton("Cancel")
        cancel_button.clicked.connect(self.reject)
        
        button_layout.addStretch()
        button_layout.addWidget(ok_button)
        button_layout.addWidget(cancel_button)
        layout.addLayout(button_layout)
    
    def _on_extension_action_changed(self):
        """Update form when extension/action changes."""
        self._update_config_form()
    
    def _update_config_form(self):
        """Rebuild config form for selected extension:action."""
        # Clear existing form
        while self.config_layout.count():
            self.config_layout.takeAt(0).widget().deleteLater()
        
        # Get selected extension and action
        ext_action = self.extension_action_combo.currentData()
        if not ext_action:
            return
        
        ext_name, action_name = ext_action
        
        registry = get_extension_schema_registry()
        model = registry.get_action_config_model(ext_name, action_name)
        
        if not model:
            self.config_layout.addWidget(QLabel("No configuration available for this action"))
            return
        
        # Get current config for this extension:action
        current_config = self.action_config.get('config', {})
        
        # Build form
        try:
            form_widget = PydanticFormBuilder.build_form(
                model,
                initial_data=current_config,
                on_change=self._on_config_change
            )
            self.config_layout.addWidget(form_widget)
            self._current_config_widget = form_widget
        except Exception as e:
            logger.error(f"Error building form: {e}")
            self.config_layout.addWidget(QLabel(f"Error building form: {str(e)}"))
    
    def _on_config_change(self, data: Dict[str, Any]):
        """Handle config changes."""
        self._current_config = data
    
    def _on_ok(self):
        """Validate and save action."""
        try:
            action_name = self.name_input.text().strip()
            if not action_name:
                QMessageBox.warning(self, "Validation Error", "Action name cannot be empty")
                return
            
            ext_action = self.extension_action_combo.currentData()
            if not ext_action:
                QMessageBox.warning(self, "Validation Error", "No extension:action selected")
                return
            
            ext_name, action_name_part = ext_action
            extension = f"{ext_name}:{action_name_part}"
            
            # Get config
            if hasattr(self, '_current_config_widget'):
                registry = get_extension_schema_registry()
                model = registry.get_action_config_model(ext_name, action_name_part)
                config = PydanticFormBuilder.get_form_values(
                    self._current_config_widget,
                    model
                )
            else:
                config = {}
            
            # Build result
            self.result_action = {
                "name": action_name,
                "extension": extension,
                "enabled": True,
                "config": config,
                "depends": [],
                "tags": [],
                "metadata": {}
            }
            
            self.accept()
            
        except Exception as e:
            QMessageBox.critical(self, "Validation Error", f"Invalid configuration: {str(e)}")


class SubprojectsEditorWidget(QWidget):
    """Widget for editing subprojects and their actions."""
    
    def __init__(self, subprojects_data: Dict[str, Any]):
        super().__init__()
        self.subprojects_data = subprojects_data or {}
        self._build_ui()
    
    def _build_ui(self):
        """Build the subprojects editor UI."""
        layout = QVBoxLayout(self)
        
        # Subprojects list and actions
        list_layout = QHBoxLayout()
        
        # List of subprojects
        self.subprojects_list = QListWidget()
        self._populate_subprojects_list()
        self.subprojects_list.itemSelectionChanged.connect(self._on_subproject_selected)
        list_layout.addWidget(self.subprojects_list)
        
        # Subproject actions (add, edit, delete)
        actions_layout = QVBoxLayout()
        
        add_subproject_btn = QPushButton("Add Subproject")
        add_subproject_btn.clicked.connect(self._add_subproject)
        actions_layout.addWidget(add_subproject_btn)
        
        edit_subproject_btn = QPushButton("Edit Subproject")
        edit_subproject_btn.clicked.connect(self._edit_subproject)
        actions_layout.addWidget(edit_subproject_btn)
        
        delete_subproject_btn = QPushButton("Delete Subproject")
        delete_subproject_btn.clicked.connect(self._delete_subproject)
        actions_layout.addWidget(delete_subproject_btn)
        
        actions_layout.addStretch()
        list_layout.addLayout(actions_layout)
        
        layout.addLayout(list_layout)
        
        # Actions for selected subproject
        layout.addWidget(QLabel("<b>Actions in Selected Subproject:</b>"))
        
        actions_detail_layout = QHBoxLayout()
        
        self.actions_list = QListWidget()
        self.actions_list.itemSelectionChanged.connect(self._on_action_selected)
        actions_detail_layout.addWidget(self.actions_list)
        
        # Action management
        action_btns_layout = QVBoxLayout()
        
        add_action_btn = QPushButton("Add Action")
        add_action_btn.clicked.connect(self._add_action)
        action_btns_layout.addWidget(add_action_btn)
        
        edit_action_btn = QPushButton("Edit Action")
        edit_action_btn.clicked.connect(self._edit_action)
        action_btns_layout.addWidget(edit_action_btn)
        
        delete_action_btn = QPushButton("Delete Action")
        delete_action_btn.clicked.connect(self._delete_action)
        action_btns_layout.addWidget(delete_action_btn)
        
        action_btns_layout.addStretch()
        actions_detail_layout.addLayout(action_btns_layout)
        
        layout.addLayout(actions_detail_layout)
    
    def _populate_subprojects_list(self):
        """Populate the subprojects list."""
        self.subprojects_list.clear()
        for subproject_name in sorted(self.subprojects_data.keys()):
            item = QListWidgetItem(subproject_name)
            item.setData(Qt.UserRole, subproject_name)
            self.subprojects_list.addItem(item)
    
    def _on_subproject_selected(self):
        """Handle subproject selection."""
        self._update_actions_list()
    
    def _update_actions_list(self):
        """Update the actions list for selected subproject."""
        self.actions_list.clear()
        
        selected_items = self.subprojects_list.selectedItems()
        if not selected_items:
            return
        
        subproject_name = selected_items[0].data(Qt.UserRole)
        subproject = self.subprojects_data.get(subproject_name, {})
        actions = subproject.get('actions', [])
        
        for action in actions:
            action_name = action.get('name', 'Unknown')
            extension = action.get('extension', 'unknown')
            item_text = f"{action_name} ({extension})"
            
            item = QListWidgetItem(item_text)
            item.setData(Qt.UserRole, action_name)
            item.setData(Qt.UserRole + 1, action)
            self.actions_list.addItem(item)
    
    def _on_action_selected(self):
        """Handle action selection."""
        pass
    
    def _add_subproject(self):
        """Add a new subproject."""
        # Simple dialog for subproject name
        from qtpy.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "New Subproject", "Subproject name:")
        
        if ok and name:
            if name not in self.subprojects_data:
                self.subprojects_data[name] = {
                    "name": name,
                    "description": "",
                    "actions": [],
                    "metadata": {}
                }
                self._populate_subprojects_list()
            else:
                QMessageBox.warning(self, "Duplicate", f"Subproject '{name}' already exists")
    
    def _edit_subproject(self):
        """Edit selected subproject."""
        selected_items = self.subprojects_list.selectedItems()
        if not selected_items:
            QMessageBox.warning(self, "No Selection", "Select a subproject to edit")
            return
        
        subproject_name = selected_items[0].data(Qt.UserRole)
        subproject = self.subprojects_data[subproject_name]
        
        # Simple dialog to edit description
        from qtpy.QtWidgets import QInputDialog
        desc, ok = QInputDialog.getText(
            self,
            f"Edit Subproject: {subproject_name}",
            "Description:",
            text=subproject.get("description", "")
        )
        
        if ok:
            subproject["description"] = desc
    
    def _delete_subproject(self):
        """Delete selected subproject."""
        selected_items = self.subprojects_list.selectedItems()
        if not selected_items:
            QMessageBox.warning(self, "No Selection", "Select a subproject to delete")
            return
        
        subproject_name = selected_items[0].data(Qt.UserRole)
        
        reply = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Delete subproject '{subproject_name}'? This cannot be undone.",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            del self.subprojects_data[subproject_name]
            self._populate_subprojects_list()
    
    def _add_action(self):
        """Add action to selected subproject."""
        selected_items = self.subprojects_list.selectedItems()
        if not selected_items:
            QMessageBox.warning(self, "No Selection", "Select a subproject first")
            return
        
        subproject_name = selected_items[0].data(Qt.UserRole)
        subproject = self.subprojects_data[subproject_name]
        
        dialog = ActionEditorDialog(parent=self)
        if dialog.exec_() == QDialog.Accepted:
            if dialog.result_action:
                subproject['actions'].append(dialog.result_action)
                self._update_actions_list()
    
    def _edit_action(self):
        """Edit selected action."""
        selected_items = self.actions_list.selectedItems()
        if not selected_items:
            QMessageBox.warning(self, "No Selection", "Select an action to edit")
            return
        
        action = selected_items[0].data(Qt.UserRole + 1)
        action_name = action.get('name')
        
        dialog = ActionEditorDialog(
            action_name=action_name,
            action_config=action,
            parent=self
        )
        
        if dialog.exec_() == QDialog.Accepted:
            if dialog.result_action:
                # Find and update action
                selected_subproject_items = self.subprojects_list.selectedItems()
                if selected_subproject_items:
                    subproject_name = selected_subproject_items[0].data(Qt.UserRole)
                    subproject = self.subprojects_data[subproject_name]
                    
                    for i, act in enumerate(subproject['actions']):
                        if act.get('name') == action_name:
                            subproject['actions'][i] = dialog.result_action
                            self._update_actions_list()
                            break
    
    def _delete_action(self):
        """Delete selected action."""
        selected_items = self.actions_list.selectedItems()
        if not selected_items:
            QMessageBox.warning(self, "No Selection", "Select an action to delete")
            return
        
        action = selected_items[0].data(Qt.UserRole + 1)
        action_name = action.get('name')
        
        reply = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Delete action '{action_name}'?",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            selected_subproject_items = self.subprojects_list.selectedItems()
            if selected_subproject_items:
                subproject_name = selected_subproject_items[0].data(Qt.UserRole)
                subproject = self.subprojects_data[subproject_name]
                
                subproject['actions'] = [
                    a for a in subproject['actions']
                    if a.get('name') != action_name
                ]
                self._update_actions_list()
    
    def get_subprojects_data(self) -> Dict[str, Any]:
        """Get the current subprojects data."""
        return self.subprojects_data
