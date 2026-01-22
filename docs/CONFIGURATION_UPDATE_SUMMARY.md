# Qualix Configuration Model Update - Summary

## Changes Implemented

### 1. New Configuration Model (`src/qualix/core/config.py`)

#### Added `SubprojectConfig` Class
```python
class SubprojectConfig(BaseModel):
    """Configuration for a subproject/module/component."""
    name: str  # Unique identifier
    description: Optional[str]
    actions: List[ActionConfig]
    metadata: Dict[str, Any]
```

#### Updated `ActionConfig` Class
- **New Fields:**
  - `plugin`: Specifies which plugin to use (replaces `type`)
  - `config`: Dict containing plugin-specific configuration
  - `depends`: List of action names that must execute first
  
- **Legacy Support:**
  - Old fields (`type`, `command`, `working_directory`, etc.) are maintained for backward compatibility
  - Automatic conversion from legacy fields to new `config` dict
  - Validators ensure either new or old format works

#### Updated `RepositoryConfig` Class
- **New Field:**
  - `subprojects`: Dict[str, SubprojectConfig] - keyed by module/component name
  
- **Legacy Fields Maintained:**
  - `plugins`: Legacy plugin list
  - `actions`: Legacy action list
  
- **Validation:**
  - Ensures subproject names match their dictionary keys
  - Validates that each subproject and action has required fields

### 2. Updated Runner (`src/qualix/core/runner.py`)

#### Modified `run_action()` Method
- Added `subproject_name` parameter for tracking
- Uses `action.plugin` instead of `action.type`
- Extracts configuration from `action.config` dict
- Enriches results with subproject context
- Collection naming: `{repository}_{subproject}_{plugin}`

#### Updated `_execute_command()` Method
- Extracts command parameters from `action.config` dict
- Handles missing commands gracefully
- Supports all legacy field locations

### 3. Updated CLI (`src/qualix/cli.py`)

#### New Functions

**`_run_subproject_actions()`**
- Processes subproject-based configuration
- Collects actions across all subprojects
- Tracks which action belongs to which subproject
- Applies name and tag filters
- Displays dependencies in dry-run mode
- Executes with subproject context

**`_run_action_based()`**
- Handles legacy action-based configuration (v1.x)
- Maintains backward compatibility
- Uses the new action model internally

**`_run_legacy_plugins()`**
- Existing function for plugin-based configuration
- Maintains full backward compatibility

#### Modified `run()` Command
- Detects configuration type automatically:
  1. Subproject-based (v2.0) - if `subprojects` present
  2. Action-based (v1.x) - if `actions` present
  3. Plugin-based (legacy) - if `plugins` present
- Routes to appropriate handler

### 4. Documentation

#### Created `docs/SUBPROJECTS_GUIDE.md`
- Complete guide to new subproject structure
- Configuration examples
- Migration guide from legacy formats
- Usage examples with CLI commands
- Plugin configuration reference
- Database organization details
- Future enhancement roadmap

#### Created Example Configuration
- `examples/qualix-subprojects.json` - Multi-module example
- `qualix-test/qualix-subproject.json` - Real-world test case

## Configuration Format Examples

### New Subproject-Based Format (v2.0)

```json
{
    "repository": "project-name",
    "version": "2.0",
    "database": { "type": "sqlite", "..." },
    "subprojects": {
        "module-name": {
            "name": "module-name",
            "description": "Module description",
            "actions": [
                {
                    "name": "action-name",
                    "plugin": "junit",
                    "enabled": true,
                    "config": {
                        "command": "make test",
                        "working_directory": "./",
                        "output_directory": "./results",
                        "report_pattern": "*.xml",
                        "timeout": 600
                    },
                    "depends": ["build"],
                    "tags": ["test", "unit"]
                }
            ]
        }
    }
}
```

### Key Features

1. **Hierarchical Organization**: Actions grouped by subproject/module
2. **Dependency Declaration**: `depends` field lists prerequisite actions
3. **Plugin-Based**: Each action specifies its plugin explicitly
4. **Flexible Configuration**: Plugin settings in a `config` dict
5. **Rich Metadata**: Tags and metadata for filtering and tracking
6. **Backward Compatible**: All legacy formats still work

## Dependency System (Draft)

### Current Implementation
- `depends` field is parsed and validated
- Dependencies are displayed in dry-run mode
- Actions execute in configuration order (dependencies not enforced)

### Planned Features (Not Yet Implemented)
- Automatic dependency resolution and ordering
- Output passing between dependent actions
- Failure propagation (skip dependents if prerequisite fails)
- Parallel execution of independent actions
- Cross-subproject dependencies

## Usage Examples

### Basic Usage
```bash
# Run all actions in all subprojects
qualix run --config qualix.json

# Dry run to preview actions
qualix run --config qualix.json --dry-run
```

### Filtering
```bash
# Run specific actions by name
qualix run --action unit-tests --action coverage

# Filter by tags
qualix run --tag fast
qualix run --tag test --tag integration
```

### Output Example
```
Loaded configuration for repository: multi-module-project
Found 3 subproject(s)
Subproject: libhop
  Description: HOP library module
  Actions: 3
Subproject: vsat-cli
  Description: VSAT CLI application
  Actions: 2

DRY RUN - Actions that would be executed:
  ✓ libhop::build (custom) 
  ✓ libhop::unit-tests (junit)  depends on: build
  ✓ libhop::coverage (gcov)  depends on: unit-tests
  ✓ vsat-cli::build (custom) 
  ✓ vsat-cli::integration-tests (junit)  depends on: build
```

## Backward Compatibility

All three configuration formats are supported:

1. **Subproject-based (v2.0)** - New format with `subprojects`
2. **Action-based (v1.x)** - Uses `actions` field
3. **Plugin-based (legacy)** - Uses `plugins` field

The system automatically detects and handles each format appropriately.

## Database Organization

Results include enhanced context:

```python
{
    "action_name": "unit-tests",
    "subproject": "libhop",
    "repository": "my-project",
    "tags": ["test", "unit"],
    "execution_timestamp": "2026-01-22T...",
    # ... plugin-specific results
}
```

Collection naming: `{repository}_{subproject}_{plugin}`

## Testing Results

✅ Configuration model loads successfully
✅ Subproject configuration parses correctly
✅ Legacy configuration maintains compatibility
✅ Dry-run displays actions with dependencies
✅ Tag filtering works correctly
✅ Legacy plugin execution still functional

## Files Modified

1. `src/qualix/core/config.py` - New models and validators
2. `src/qualix/core/runner.py` - Subproject support in execution
3. `src/qualix/cli.py` - New CLI handlers for subprojects
4. `src/qualix/plugins/parsers/gcov.py` - Improved file discovery (bonus fix)

## Files Created

1. `docs/SUBPROJECTS_GUIDE.md` - Complete documentation
2. `examples/qualix-subprojects.json` - Example configuration
3. `qualix-test/qualix-subproject.json` - Test configuration

## Next Steps

To fully implement dependency management:

1. Add dependency graph resolution
2. Implement topological sorting for execution order
3. Add output artifact passing between actions
4. Implement failure propagation
5. Add parallel execution support
6. Support cross-subproject dependencies
