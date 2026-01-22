# User Guide

## Installation

### From source

```bash
cd qualix
pip install -e .
```

### With development dependencies

```bash
pip install -e ".[dev,docs]"
```

## Quick Start

### 1. Create Configuration File

Create `qualix.json` in your project:

```json
{
  "repository": "my-project",
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db"
  },
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest --junit-xml=results/junit.xml",
        "working_directory": ".",
        "output_directory": "results",
        "report_pattern": "junit.xml"
      }
    }
  ]
}
```

### 2. Validate Configuration

```bash
qualix validate --config qualix.json
```

### 3. Run Tests

```bash
# Run all plugins
qualix run --config qualix.json

# Run specific plugin
qualix run --config qualix.json --plugin junit

# Override output directory
qualix run --config qualix.json --output custom-output
```

### 4. Query Results

```bash
qualix query --config qualix.json --collection my-project_junit --limit 20
```

### 5. List Available Plugins

```bash
qualix list-plugins
```

## Configuration Options

### Database Configuration

```json
{
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db",
    "timeout": 30
  }
}
```

Types:
- `sqlite`: File-based SQL database
- `postgresql`: PostgreSQL server
- `mysql`: MySQL server
- `mongodb`: MongoDB server

### Plugin Configuration

Each plugin requires:

```json
{
  "name": "junit",
  "enabled": true,
  "config": {
    "command": "pytest --junit-xml=output/junit.xml",
    "working_directory": ".",
    "output_directory": "output",
    "report_pattern": "junit.xml",
    "timeout": 3600,
    "environment": {}
  }
}
```

- `command`: Shell command to execute
- `working_directory`: Directory to run command in
- `output_directory`: Where to find results
- `report_pattern`: Glob pattern for result files
- `timeout`: Max execution time (seconds)
- `environment`: Additional environment variables

## Examples

### Using Make

```json
{
  "command": "make test",
  "working_directory": ".",
  "output_directory": "build/test-reports"
}
```

### Using CMake

```json
{
  "command": "cmake --build . --target test",
  "working_directory": "build",
  "output_directory": "test-results"
}
```

### Using Maven

```json
{
  "command": "mvn test",
  "working_directory": ".",
  "output_directory": "target/surefire-reports"
}
```

### Coverage with gcovr

```json
{
  "name": "gcov",
  "config": {
    "command": "gcovr --json --output=coverage.json",
    "output_directory": "coverage",
    "report_pattern": "coverage.json"
  }
}
```

## Database Selection

### SQLite (Default)

Best for local development and small projects:

```json
{
  "type": "sqlite",
  "connection_string": "sqlite:///qualix.db"
}
```

### PostgreSQL

For team environments and production:

```json
{
  "type": "postgresql",
  "connection_string": "postgresql://user:password@localhost:5432/qualix"
}
```

### MongoDB

For flexible document storage:

```json
{
  "type": "mongodb",
  "connection_string": "mongodb://localhost:27017/qualix_db"
}
```

## Command Reference

```bash
# Validate configuration
qualix validate --config qualix.json

# Run all plugins
qualix run --config qualix.json

# Run specific plugin
qualix run --config qualix.json --plugin junit

# Query results
qualix query --config qualix.json --collection my-project_junit

# List plugins
qualix list-plugins
```

## Troubleshooting

### Database Connection Failed

- Check connection string format
- Verify database server is running
- Check credentials and permissions

### Plugin Not Found

- Verify plugin name in configuration
- Run `qualix list-plugins` to see available plugins
- Check plugin spelling

### Results Not Parsing

- Verify output directory is correct
- Check report pattern matches files
- Review file format matches parser expectations

### Command Execution Failed

- Test command manually first
- Check working directory exists
- Verify command is available in PATH
- Check environment variables
