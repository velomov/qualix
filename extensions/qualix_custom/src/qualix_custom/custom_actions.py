"""Custom extension with multiple action handlers (packaged)."""

import subprocess
from datetime import datetime
from typing import Any, Dict, List

from qualix.plugins.base import Extension


class CustomShellAction(Extension):
    """Execute arbitrary shell commands."""

    @property
    def plugin_type(self) -> str:
        return "custom:shell"

    def validate_config(self) -> bool:
        required_keys = ["command", "working_directory"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        command = self.config.get("command")
        wd = self.config.get("working_directory", working_dir)
        timeout = self.config.get("timeout", 3600)
        env_vars = self.config.get("environment", {})

        try:
            import os
            env = os.environ.copy()
            env.update(env_vars)

            result = subprocess.run(
                command,
                shell=True,
                cwd=wd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env
            )

            return {
                "status": "success" if result.returncode == 0 else "failed",
                "returncode": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "timestamp": datetime.utcnow().isoformat()
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "timeout",
                "error": f"Command timed out after {timeout} seconds",
                "timestamp": datetime.utcnow().isoformat()
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        return []


class CustomPythonAction(Extension):
    """Execute Python scripts."""

    @property
    def plugin_type(self) -> str:
        return "custom:python"

    def validate_config(self) -> bool:
        required_keys = ["script", "working_directory"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        script = self.config.get("script")
        wd = self.config.get("working_directory", working_dir)
        timeout = self.config.get("timeout", 3600)
        python_args = self.config.get("args", [])

        try:
            import sys
            command = [sys.executable, script] + python_args

            result = subprocess.run(
                command,
                cwd=wd,
                capture_output=True,
                text=True,
                timeout=timeout
            )

            return {
                "status": "success" if result.returncode == 0 else "failed",
                "returncode": result.returncode,
                "script": script,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "timestamp": datetime.utcnow().isoformat()
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "timeout",
                "error": f"Python script timed out after {timeout} seconds",
                "timestamp": datetime.utcnow().isoformat()
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        return []


class CustomDockerAction(Extension):
    """Execute commands in Docker containers."""

    @property
    def plugin_type(self) -> str:
        return "custom:docker"

    def validate_config(self) -> bool:
        required_keys = ["image", "command"]
        return all(key in self.config for key in required_keys)

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        image = self.config.get("image")
        command = self.config.get("command")
        wd = self.config.get("working_directory", working_dir)
        timeout = self.config.get("timeout", 3600)
        volumes = self.config.get("volumes", {})

        docker_cmd = ["docker", "run", "--rm"]
        for host_path, container_path in volumes.items():
            docker_cmd.extend(["-v", f"{host_path}:{container_path}"])

        docker_cmd.extend(["-w", "/workspace"])
        docker_cmd.extend(["-v", f"{wd}:/workspace"])

        docker_cmd.append(image)
        docker_cmd.extend(command.split() if isinstance(command, str) else command)

        try:
            result = subprocess.run(
                docker_cmd,
                capture_output=True,
                text=True,
                timeout=timeout
            )

            return {
                "status": "success" if result.returncode == 0 else "failed",
                "returncode": result.returncode,
                "image": image,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "timestamp": datetime.utcnow().isoformat()
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "timeout",
                "error": f"Docker command timed out after {timeout} seconds",
                "timestamp": datetime.utcnow().isoformat()
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        return []


__all__ = [
    "CustomShellAction",
    "CustomPythonAction",
    "CustomDockerAction"
]