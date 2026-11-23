"""Dynamic form builder for Pydantic models."""

from typing import Any, Callable, Dict, Optional, Type
from pydantic import BaseModel
from pydantic.fields import FieldInfo

try:
    from qtpy.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QSpinBox,
        QCheckBox, QComboBox, QTextEdit, QPushButton, QScrollArea,
        QGroupBox, QFormLayout
    )
    from qtpy.QtCore import Qt
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False

import logging

logger = logging.getLogger(__name__)


class PydanticFormBuilder:
    """Builds PyQt forms from Pydantic models."""
    
    @staticmethod
    def build_form(
        model: Type[BaseModel],
        initial_data: Optional[Dict[str, Any]] = None,
        on_change: Optional[Callable[[Dict[str, Any]], None]] = None
    ) -> QWidget:
        """Build a form widget from a Pydantic model.
        
        Args:
            model: Pydantic model class
            initial_data: Initial values for form fields
            on_change: Callback when form changes (receives dict of current values)
            
        Returns:
            QWidget containing the form
        """
        if not PYQT_AVAILABLE:
            raise ImportError("PyQt not available")
        
        container = QWidget()
        layout = QFormLayout(container)
        
        initial_data = initial_data or {}
        widgets = {}
        
        # Get model fields
        model_fields = model.model_fields
        
        for field_name, field_info in model_fields.items():
            # Get field type and metadata
            field_type = field_info.annotation
            description = field_info.description or field_name
            default = field_info.default if field_info.default is not None else field_info.default_factory
            
            # Get initial value
            initial_value = initial_data.get(field_name, default)
            
            # Create widget based on type
            widget = PydanticFormBuilder._create_widget_for_field(
                field_name,
                field_type,
                field_info,
                initial_value
            )
            
            widgets[field_name] = widget
            
            # Add to form with label
            label = QLabel(description)
            label.setToolTip(description)
            layout.addRow(label, widget)
        
        # Wrapper to handle changes
        def on_form_change(*args, **kwargs):
            if on_change:
                # Collect current values
                data = {}
                for fname, w in widgets.items():
                    data[fname] = PydanticFormBuilder._get_widget_value(w)
                on_change(data)
        
        # Connect change signals
        for widget in widgets.values():
            if hasattr(widget, 'textChanged'):
                widget.textChanged.connect(on_form_change)
            elif hasattr(widget, 'valueChanged'):
                widget.valueChanged.connect(on_form_change)
            elif hasattr(widget, 'stateChanged'):
                widget.stateChanged.connect(on_form_change)
            elif hasattr(widget, 'currentTextChanged'):
                widget.currentTextChanged.connect(on_form_change)
        
        container._widgets = widgets  # Store for retrieval
        return container
    
    @staticmethod
    def _create_widget_for_field(
        field_name: str,
        field_type: Type,
        field_info: FieldInfo,
        initial_value: Any
    ) -> QWidget:
        """Create appropriate widget for a field type."""
        # Get origin type for generics (List, Dict, Optional, etc.)
        origin = getattr(field_type, '__origin__', None)
        
        # Handle Optional types
        if origin is type(None):
            field_type = field_type.__args__[0]
            origin = getattr(field_type, '__origin__', None)
        
        # String type
        if field_type == str:
            widget = QLineEdit()
            widget.setText(str(initial_value) if initial_value else "")
            widget.setPlaceholderText(field_info.description or "")
            return widget
        
        # Integer type
        elif field_type == int:
            widget = QSpinBox()
            
            # Set constraints from field info
            constraints = field_info.metadata
            if constraints:
                for constraint in constraints:
                    if hasattr(constraint, 'ge'):  # >= constraint
                        widget.setMinimum(constraint.ge)
                    if hasattr(constraint, 'le'):  # <= constraint
                        widget.setMaximum(constraint.le)
            
            # Set default limits if not constrained
            if widget.minimum() == 0 and widget.maximum() == 99:
                widget.setMinimum(0)
                widget.setMaximum(999999)
            
            widget.setValue(int(initial_value) if initial_value else 0)
            return widget
        
        # Boolean type
        elif field_type == bool:
            widget = QCheckBox()
            widget.setChecked(bool(initial_value) if initial_value else False)
            return widget
        
        # Dictionary or List - show as text editor (JSON-like)
        elif origin in (dict, list):
            widget = QTextEdit()
            if initial_value:
                import json
                widget.setText(json.dumps(initial_value, indent=2))
            widget.setMaximumHeight(150)
            return widget
        
        # Default: text editor
        else:
            widget = QLineEdit()
            widget.setText(str(initial_value) if initial_value else "")
            return widget
    
    @staticmethod
    def _get_widget_value(widget: QWidget) -> Any:
        """Extract value from widget."""
        if isinstance(widget, QLineEdit):
            return widget.text()
        elif isinstance(widget, QSpinBox):
            return widget.value()
        elif isinstance(widget, QCheckBox):
            return widget.isChecked()
        elif isinstance(widget, QComboBox):
            return widget.currentText()
        elif isinstance(widget, QTextEdit):
            text = widget.toPlainText()
            if text:
                try:
                    import json
                    return json.loads(text)
                except:
                    return text
            return None
        return None
    
    @staticmethod
    def get_form_values(form_widget: QWidget, model: Type[BaseModel]) -> Dict[str, Any]:
        """Extract and validate values from form.
        
        Args:
            form_widget: Widget created by build_form
            model: The Pydantic model for validation
            
        Returns:
            Validated dict of field values
            
        Raises:
            ValueError: If validation fails
        """
        if not hasattr(form_widget, '_widgets'):
            raise ValueError("Widget not created by PydanticFormBuilder.build_form")
        
        # Collect values
        data = {}
        for field_name, widget in form_widget._widgets.items():
            data[field_name] = PydanticFormBuilder._get_widget_value(widget)
        
        # Parse and validate with Pydantic
        try:
            # Remove None values
            data = {k: v for k, v in data.items() if v is not None}
            instance = model(**data)
            return instance.model_dump()
        except Exception as e:
            raise ValueError(f"Validation error: {str(e)}")
