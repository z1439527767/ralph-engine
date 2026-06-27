"""
diverge.py — Non-linear thinking & divergent exploration.

When stuck on a problem, don't just follow the smoothest path.
Explore MULTIPLE solution paths simultaneously, then compare.
Lateral thinking: force connections between unrelated domains.
"""
import json, random
from datetime import datetime
from src.config import STATE_DIR

LATERAL_PROMPTS = [
    "What if you couldn't use the current approach at all? What's a completely different way?",
    "How would a junior developer with fresh eyes solve this differently?",
    "What would the solution look like if performance didn't matter at all?",
    "What would the solution look like if correctness MUST be 100% guaranteed?",
    "How would this be solved in a different programming language?",
    "What if you had to explain this problem to a non-technical person?",
    "Is this a technical problem, or a design/communication problem in disguise?",
    "What constraint, if removed, would make this problem trivial?",
    "How would you solve this if you had unlimited budget and time?",
    "How would you solve this if it had to be done in 30 minutes?",
    "What pattern from nature or biology could inspire a solution here?",
    "How would an electrical engineer approach this software problem?",
    "What if the input data was always wrong? How would you design then?",
    "What's the SIMPLEST solution that could possibly work? Ignore elegance.",
    "What if you reversed the problem — instead of preventing X, how would you cause it?"
]


class DivergentExplorer:
    """Explore multiple solution paths, not just the most obvious one."""

    def __init__(self):
        self.history: list[dict] = []

    def explore(self, problem: str, num_paths: int = 3) -> dict:
        """Generate multiple divergent approaches to a problem."""
        # Select random lateral thinking prompts
        selected = random.sample(
            LATERAL_PROMPTS,
            min(num_paths, len(LATERAL_PROMPTS))
        )

        paths = {}
        for i, prompt in enumerate(selected):
            paths[f'path_{i}'] = {
                'lens': prompt,
                'approach': f"Consider this problem through the lens: '{prompt}'",
                'constraints_relaxed': self._suggest_relaxation(problem),
                'starting_point': self._suggest_start(problem, i)
            }

        self.history.append({
            'problem': problem[:200],
            'paths': len(paths),
            'ts': datetime.now().isoformat()
        })

        return {
            'problem': problem,
            'paths': paths,
            'suggestion': (
                f"Explored {len(paths)} divergent paths. "
                f"Compare approaches before converging on a solution."
            )
        }

    @staticmethod
    def _suggest_relaxation(problem: str) -> str:
        """Suggest which constraint to relax first."""
        if 'performance' in problem.lower() or 'speed' in problem.lower():
            return 'Relax: ignore performance constraints initially'
        if 'security' in problem.lower():
            return 'Relax: assume trusted environment for first iteration'
        if 'compatibility' in problem.lower():
            return 'Relax: target only the latest version first'
        return 'Relax: simplify requirements to the minimum viable solution'

    @staticmethod
    def _suggest_start(problem: str, idx: int) -> str:
        """Suggest a starting point for exploration."""
        starts = [
            'Start from the data structures — what shape should the data take?',
            'Start from the API — what does the caller want?',
            'Start from the error states — what can go wrong?',
            'Start from the test — write the test first, then make it pass',
            'Start from the simplest case — handle complexity later'
        ]
        return starts[idx % len(starts)]

    def compare(self, results: dict[str, str]) -> str:
        """Compare multiple solution paths and recommend the best."""
        if not results:
            return "No results to compare."

        # Heuristic comparison
        scores = {}
        for name, result in results.items():
            score = 0
            result_lower = result.lower()
            if 'simple' in result_lower or 'clean' in result_lower:
                score += 2
            if 'test' in result_lower or 'verify' in result_lower:
                score += 1
            if 'error' in result_lower:
                score -= 2
            if 'complex' in result_lower:
                score -= 1
            scores[name] = score

        best = max(scores, key=scores.get)
        return f"Recommended: {best} (score: {scores[best]}). All scores: {scores}"

    def stuck_detect(self, iterations: int, errors: list[str]) -> bool:
        """Detect if the engine is stuck in a loop."""
        if iterations > 10:
            return True
        if len(errors) >= 3 and len(set(errors[-3:])) == 1:
            return True
        return False

    def unstuck_prompt(self) -> str:
        """Generate an 'unstuck' prompt to break out of loops."""
        prompts = [
            "Stop. Take a completely different approach. What haven't you tried?",
            "List 3 assumptions you're making. What if one is wrong?",
            "What would the solution look like if you started from scratch?",
            "Step back. What's the REAL problem here, not the symptom?",
            "Try the opposite approach. If you were adding complexity, try removing it.",
            "Ask: what's the absolute minimum that could work? Start there.",
            "What would a different AI model suggest? Think differently."
        ]
        return random.choice(prompts)
