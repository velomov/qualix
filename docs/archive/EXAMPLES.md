# Example: Complete Project Setup

This example shows how to configure Qualix for a complete testing and quality workflow.

## Project Structure

```
my-project/
├── qualix.json          # Qualix configuration
├── src/                 # Source code
├── tests/               # Test files
├── build/               # Build directory
└── coverage/            # Coverage reports
```

## Configuration Walkthrough

### 1. Basic Setup with JUnit

```json
{
  "repository": "my-project",
  "description": "CI/CD testing and quality management",
  "version": "1.0",
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db"
  },
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest --junit-xml=test-results/junit.xml -v",
        "working_directory": ".",
        "output_directory": "test-results",
        "report_pattern": "junit.xml",
        "timeout": 600
      }
    }
  ]
}
```

### 2. Adding Coverage Analysis

```json
{
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest --junit-xml=test-results/junit.xml --cov=src --cov-report=json:coverage/coverage.json",
        "working_directory": ".",
        "output_directory": "test-results",
        "report_pattern": "junit.xml",
        "timeout": 600
      }
    },
    {
      "name": "gcov",
      "enabled": true,
      "config": {
        "command": "cd build && gcovr --json ../coverage/coverage.json",
        "working_directory": ".",
        "output_directory": "coverage",
        "report_pattern": "coverage.json",
        "timeout": 1200
      }
    }
  ]
}
```

### 3. C/C++ Project with CMake

```json
{
  "repository": "cpp-project",
  "database": {
    "type": "sqlite",
    "connection_string": "sqlite:///qualix.db"
  },
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "cmake --build . --target test -- ARGS='--verbose'",
        "working_directory": "build",
        "output_directory": "test-results",
        "report_pattern": "**/*.xml",
        "timeout": 1800,
        "environment": {
          "CTEST_OUTPUT_ON_FAILURE": "TRUE"
        }
      }
    },
    {
      "name": "gcov",
      "enabled": true,
      "config": {
        "command": "gcovr --root . --json --output coverage.json",
        "working_directory": "build",
        "output_directory": "coverage",
        "report_pattern": "coverage.json",
        "timeout": 3600
      }
    }
  ]
}
```

### 4. Java Project with Maven

```json
{
  "repository": "java-project",
  "database": {
    "type": "postgresql",
    "connection_string": "postgresql://user:pass@localhost:5432/qualix"
  },
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "mvn test -Dmaven.test.failure.ignore=true",
        "working_directory": ".",
        "output_directory": "target/surefire-reports",
        "report_pattern": "TEST-*.xml",
        "timeout": 1800
      }
    }
  ]
}
```

## Usage

### Validate Configuration

```bash
qualix validate --config qualix.json
```

### Run All Tests

```bash
qualix run --config qualix.json
```

### Run Specific Plugin

```bash
qualix run --config qualix.json --plugin junit
```

### Query Results

```bash
qualix query --config qualix.json --collection my-project_junit --limit 50
```

### Query Coverage

```bash
qualix query --config qualix.json --collection my-project_gcov
```

## Database Selection

### Development (SQLite)

Best for local development:
```json
"database": {
  "type": "sqlite",
  "connection_string": "sqlite:///qualix.db"
}
```

### Team Environment (PostgreSQL)

For shared team access:
```json
"database": {
  "type": "postgresql",
  "connection_string": "postgresql://user:password@db-server:5432/qualix"
}
```

### Enterprise (MongoDB)

For flexible document storage:
```json
"database": {
  "type": "mongodb",
  "connection_string": "mongodb://admin:password@mongo-server:27017/qualix_db"
}
```

## Advanced Configuration

### Custom Environment Variables

```json
{
  "config": {
    "command": "make test",
    "environment": {
      "TEST_LEVEL": "full",
      "COVERAGE_THRESHOLD": "80",
      "PARALLEL_JOBS": "4"
    }
  }
}
```

### Multiple Test Suites

```json
{
  "plugins": [
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest tests/unit --junit-xml=results/unit.xml",
        "output_directory": "results",
        "report_pattern": "unit.xml"
      }
    },
    {
      "name": "junit",
      "enabled": true,
      "config": {
        "command": "pytest tests/integration --junit-xml=results/integration.xml",
        "output_directory": "results",
        "report_pattern": "integration.xml"
      }
    }
  ]
}
```

## Integration with CI/CD

### GitHub Actions

```yaml
- name: Run Qualix Tests
  run: |
    # install Qualix from a clone of the repository (it is not on PyPI)
    qualix run --config qualix.json
```

### GitLab CI

```yaml
test:
  script:
    # install Qualix from a clone of the repository (it is not on PyPI)
    - qualix run --config qualix.json
```

### Jenkins

```groovy
stage('Quality Check') {
  steps {
    // install Qualix from a clone of the repository (it is not on PyPI)
    sh 'qualix run --config qualix.json'
  }
}
```

## Troubleshooting

### Plugin Not Executing

1. Check command manually:
   ```bash
   cd <working_directory>
   <command>
   ```

2. Verify output directory:
   ```bash
   ls -la <output_directory>
   ```

3. Check report pattern matches files

### Database Connection Issues

1. Test connection manually
2. Verify credentials
3. Check database service is running
4. Review connection string format

### Results Not Parsing

- Validate report file format
- Check report location matches pattern
- Review parser logs for errors
