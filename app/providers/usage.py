from dataclasses import dataclass


@dataclass
class TokenUsage:
    """Filled in by a provider call: pass a fresh one per call, read it afterwards."""

    input_tokens: int = 0
    output_tokens: int = 0
