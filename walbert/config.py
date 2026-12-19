"""
Configuration classes for Walbert
"""

from dataclasses import dataclass
from typing import Dict, Optional

from walbert.model_config import ModelConfig


@dataclass
class Config:
    """System configuration"""
    model_configs: Dict[str, ModelConfig]
    mmproj_path: str = ""
    log_level: str = "DEBUG"
    server_port: int = 8090
    server_startup_timeout: int = 600
    python_execution_timeout: int = 60
    bash_execution_timeout: int = 60
    autonomous_operation_timeout: int = 600
    conversation_log_dir: str = "instance/conversations"
    walbert_port: int = 8091
    udp_port: int = 9999
    be_presbyterian: bool = True
    peer_communication_enabled: bool = False
    user_input_timeout: int = 60
    database_path: str = "instance/walbert.db"
    llama_binary_path: str = "llama-server"
    # AI-Builder patterns: context management
    max_context_tokens: int = 32000  # (Change #8) Enable context trimming by default
    max_output_tokens: int = 8192    # (Change #36) Limit response length
    max_tool_result_length: int = 10000
    max_steps: int = 200             # (Change #5) Increased for autonomous exploration
    # AI-Builder patterns: LLM endpoint
    custom_endpoint_url: str = ""
    custom_api_key: str = ""
    custom_model_name: str = ""
    custom_verify_ssl: bool = True
    timeout: int = 7200
