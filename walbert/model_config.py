from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class ModelConfig:
    """Model-specific configuration.

    Defaults match the Ministral-3-3B-Instruct-2512 Q3_K_M profile used by
    the install scripts (see _install_*.sh).
    """
    model_path: str = ""
    # One-shot, low-mem design: 8k server window. Continuity lives in
    # persisted awareness state, not in a long context.
    context_size: int = 8192
    output_tokens: int = -1
    temperature: float = 0.10
    top_p: float = 0.95
    top_k: int = 40
    min_p: float = 0.05
    # Server launch tuning
    batch_size: int = 512
    ubatch_size: int = 512
    cache_type_k: str = "q4_0"
    cache_type_v: str = "q4_0"
    # Sampling / behaviour extras (llama-server flags)
    repeat_penalty: float = 0.0
    reasoning: str = "off"
    reasoning_budget: int = 0
    enable_thinking: bool = False
    flash_attn: str = "on"
    model_name: str = "ministral-3-3b-instruct-2512-q3_k_m"
    display_name: str = "Ministral 3 3B Instruct 2512 Q3_K_M"
    gpu_layers: int = 999
    host: str = "127.0.0.1"

    @classmethod
    def from_dict(cls, data: Optional[Dict] = None) -> "ModelConfig":
        """Build a ModelConfig from a JSON dict, ignoring unknown keys."""
        if not data:
            return cls()
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_dict(self) -> Dict:
        from dataclasses import asdict
        return asdict(self)
