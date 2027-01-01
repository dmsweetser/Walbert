"""
Configuration classes for Walbert
"""

from dataclasses import dataclass, field, asdict
from typing import Dict, Optional


@dataclass
class AutonomousConfig:
    """Configuration for autonomous behavior."""
    loop_delay: int = 10
    max_steps_per_call: int = 200
    idle_exploration: bool = True
    reflection_interval: int = 10
    temperature: float = 0.7
    safe_mode: bool = False
    shell_command_whitelist: list = field(default_factory=lambda: [
        "ls", "cat", "grep", "find", "echo", "mkdir", "cp", "mv",
        "python", "pip", "which", "df", "du", "ps", "date", "uname",
        "head", "tail", "wc", "sort", "uniq", "diff", "tee", "chmod",
        "chown", "ln", "tar", "zip", "unzip", "curl", "wget", "git",
        "apt", "brew", "yum", "systemctl", "journalctl", "top", "htop",
        "netstat", "ss", "ping", "traceroute", "ifconfig", "ip",
        "rsync", "scp", "sftp", "ssh", "rsync", "tar", "gzip", "bzip2",
    ])
    shell_command_blacklist: list = field(default_factory=lambda: [
        "rm -rf", "dd if=/dev", "mkfs", "fdisk", "chmod 777",
        "> /dev/sd", "> /dev/xd", "mkswap", "swapoff", "swapon",
    ])


@dataclass
class Config:
    """System configuration"""
    model_configs: Dict[str, object]
    mmproj_path: str = ""
    log_level: str = "DEBUG"
    server_port: int = 8090
    server_startup_timeout: int = 600
    python_execution_timeout: int = 60
    bash_execution_timeout: int = 60
    autonomous_operation_timeout: int = 600
    conversation_log_dir: str = "instance"
    walbert_port: int = 8091
    udp_port: int = 9999
    be_presbyterian: bool = True
    peer_communication_enabled: bool = False
    user_input_timeout: int = 60
    database_path: str = "instance/walbert.db"
    llama_binary_path: str = "llama-server"
    # AI-Builder patterns: context management
    # One-shot design on low-mem hardware: keep the working window small
    # (8k tokens) and let persisted awareness state carry continuity
    # between fresh system prompts.
    max_context_tokens: int = 8192
    max_output_tokens: int = 2048
    max_tool_result_length: int = 10000
    # AI-Builder patterns: LLM endpoint
    custom_endpoint_url: str = ""
    custom_api_key: str = ""
    custom_model_name: str = ""
    custom_verify_ssl: bool = True
    timeout: int = 7200
    # Autonomous config
    autonomous: Optional[AutonomousConfig] = None
    safe_mode: bool = False

    def __post_init__(self):
        if self.autonomous is None:
            self.autonomous = AutonomousConfig()
