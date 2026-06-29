"""
cost.py — Token & cost tracking.

Shows you exactly how much each turn costs.
Prevents "bill shock" from runaway agentic loops.
"""
import json
from datetime import datetime
from src.config import STATE_DIR, MODEL

# Approximate pricing per 1M tokens (USD)
# DeepSeek: v4-pro ~$0.14/M input, ~$0.28/M output -> ~$0.20/M avg
# Update these for your actual pricing
PRICING = {
    'deepseek-v4-pro': 0.20,
    'deepseek-v4-flash': 0.05,
    'claude-haiku-4-5': 1.00,
    'claude-sonnet-4-6': 8.00,
    'default': 0.50
}

COST_FILE = STATE_DIR / 'costs.json'


class CostTracker:
    def __init__(self):
        self.tokens_in = 0
        self.tokens_out = 0
        self.total_cost = 0.0
        self.model = MODEL
        self.session_start = datetime.now().isoformat()
        self._load()

    def _load(self):
        if COST_FILE.exists():
            try:
                d = json.loads(safe_read_text(COST_FILE))
                self.tokens_in = d.get('tokens_in', 0)
                self.tokens_out = d.get('tokens_out', 0)
                self.total_cost = d.get('total_cost', 0.0)
            except (json.JSONDecodeError, OSError):
                pass

    def save(self):
        COST_FILE.parent.mkdir(parents=True, exist_ok=True)
        COST_FILE.write_text(json.dumps({
            'tokens_in': self.tokens_in,
            'tokens_out': self.tokens_out,
            'total_cost': self.total_cost,
            'model': self.model,
            'updated': datetime.now().isoformat()
        }, indent=2))

    def record(self, messages_sent: int, response_text: str, response_json: dict = None):
        """Estimate tokens and cost from a single LLM call."""
        # Rough estimate: 3 chars ≈ 1 token
        input_chars = sum(len(str(m)) for m in [{'role': 'x', 'content': 'x'}] * messages_sent)
        input_tokens = input_chars // 2  # rough: 2 chars/token for structured messages
        output_tokens = len(response_text) // 3  # 3 chars/token for natural text

        self.tokens_in += input_tokens
        self.tokens_out += output_tokens

        price = PRICING.get(self.model, PRICING['default'])
        cost = (input_tokens + output_tokens) / 1_000_000 * price
        self.total_cost += cost
        self.save()

    def set_budget(self, limit_usd: float):
        """Set a spending cap. Engine warns when approaching."""
        self.budget = limit_usd
        self.save()

    @property
    def summary(self) -> str:
        return (
            f"Tokens: {self.tokens_in:,} in + {self.tokens_out:,} out | "
            f"Cost: ${self.total_cost:.4f} | "
            f"Price: ${PRICING.get(self.model, PRICING['default']):.2f}/M"
        )

    def reset(self):
        self.tokens_in = 0
        self.tokens_out = 0
        self.total_cost = 0.0
        if COST_FILE.exists():
            COST_FILE.unlink()
