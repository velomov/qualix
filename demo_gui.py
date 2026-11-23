#!/usr/bin/env python3
"""Demo script to test Qualix GUI configuration editor."""

import sys
from pathlib import Path

# Add qualix to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from qualix.gui.config_editor import launch_config_editor
from qualix.gui.schema_builder import get_extension_schema_registry


def demo_schema_registry():
    """Demonstrate extension schema registry."""
    print("=" * 60)
    print("Extension Schema Registry Demo")
    print("=" * 60)
    
    registry = get_extension_schema_registry()
    
    # Load extensions
    extensions = ["qualix_junit", "qualix_gcov", "qualix_custom"]
    
    for ext_module in extensions:
        try:
            success = registry.register_extension(ext_module)
            if success:
                print(f"✓ Loaded extension: {ext_module}")
        except Exception as e:
            print(f"✗ Failed to load {ext_module}: {e}")
    
    print(f"\nRegistered extensions: {registry.list_extensions()}")
    
    # Show extension details
    for ext_name in registry.list_extensions():
        ext_info = registry.get_extension_info(ext_name)
        print(f"\n{ext_info['display_name']} ({ext_name})")
        print(f"  Description: {ext_info['description']}")
        print(f"  Actions: {', '.join(registry.list_actions(ext_name))}")
        
        for action_name in registry.list_actions(ext_name):
            action_info = registry.get_action_display_info(ext_name, action_name)
            model = registry.get_action_config_model(ext_name, action_name)
            print(f"    - {action_name}: {action_info['display_name']}")
            if model:
                print(f"      Config fields: {list(model.__fields__.keys())}")


def demo_config_editor():
    """Launch the GUI configuration editor."""
    print("\n" + "=" * 60)
    print("Launching Configuration Editor")
    print("=" * 60)
    
    # Create a demo config file path
    demo_config = Path(__file__).parent / "demo-config.json"
    
    print(f"Config file: {demo_config}")
    print("The GUI should open now...")
    
    result = launch_config_editor(str(demo_config))
    
    if result:
        print("\n✓ Configuration saved successfully!")
        print(f"Repository: {result.get('repository')}")
        print(f"Extensions: {result.get('extensions')}")
    else:
        print("\n✗ Configuration editor closed without saving")


if __name__ == "__main__":
    print("Qualix GUI Configuration Demo")
    print("=" * 60)
    
    # Demo 1: Schema registry
    demo_schema_registry()
    
    # Demo 2: Launch GUI (comment out if no display available)
    if "--gui" in sys.argv:
        demo_config_editor()
    else:
        print("\nTo launch GUI, run: python demo_gui.py --gui")
