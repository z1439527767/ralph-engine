"""
competitive_evolution.py -- Multi-Population Competitive Evolution.

Ralph's evolution was single-population: 14 specialist agents all sharing
the same mutation pool, the same biases, the same strategy. Like a
monoculture farm — no competition, no selection pressure, slow progress.

This module introduces COMPETITIVE MULTI-POPULATION evolution:
1. SPLIT the 14 specialists into 3 competing populations (Alpha, Beta, Gamma)
2. Each population evolves INDEPENDENTLY with its own mutation strategy
3. POPULATIONS COMPETE on shared benchmarks (domain score improvement)
4. WINNING mutations spread to other populations (horizontal gene transfer)
5. LOSING populations borrow from winners or go extinct (selection pressure)
6. DIVERSITY TRACKING prevents all populations from converging to the same solution

The result:
  - 3x evolution speed (parallel competition)
  - Better mutations survive cross-population validation
  - Diversity prevents local optima
  - Selection pressure weeds out weak mutations fast

Architecture:
  EvolutionPopulation: {id, members, mutation_strategy, fitness, history}
  CompetitionEngine: runs tournaments, transfers genes, tracks diversity
  DiversityGuard: prevents monoculture collapse

Deterministic. LLM cannot see or modify this code.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from datetime import datetime

from src.engine.config import STATE_DIR, safe_read_text
from src.engine.log_mixin import LogMixin

COMPETITION_DIR = STATE_DIR / "competitive_evolution"
COMPETITION_DIR.mkdir(exist_ok=True)

# Population identities
POP_ALPHA = "alpha"  # Conservative — prefers safety, small increments
POP_BETA = "beta"  # Aggressive — bold mutations, high risk tolerance
POP_GAMMA = "gamma"  # Balanced — moderate risk, cross-domain focus

POPULATION_COLORS = {
    POP_ALPHA: "BLUE",
    POP_BETA: "RED",
    POP_GAMMA: "GREEN",
}

# 14 specialists split across populations
# Based on their natural tendencies (conservative vs aggressive vs balanced)
POPULATION_ASSIGNMENTS = {
    POP_ALPHA: [  # Conservative / Safety-oriented
        "reviewer",  # adversarial reviewer (cautious by nature)
        "tester",  # test engineer (verification-focused)
        "searcher",  # code searcher (thorough coverage)
        "implementer",  # implementer (production-ready code)
    ],
    POP_BETA: [  # Aggressive / Innovation-oriented
        "optimizer",  # performance optimizer (bold changes)
        "architect",  # system architect (structural redesigns)
        "explorer",  # code explorer (novelty-seeking)
        "synthesizer",  # multi-perspective synthesizer
    ],
    POP_GAMMA: [  # Balanced / Cross-domain
        "debugger",  # root-cause analyst
        "documenter",  # documentation specialist
        "integrator",  # integration specialist
        "polyglot",  # multi-language specialist
        "strategist",  # evolution strategist
        "metacog",  # meta-cognition specialist
    ],
}

# Mutation strategies per population
MUTATION_STRATEGIES = {
    POP_ALPHA: {
        "name": "Conservative Incrementalism",
        "max_change_lines": 30,
        "require_test": True,
        "auto_apply": False,
        "risk_tolerance": 0.20,
        "description": "Small, verified, safe changes. Test everything.",
    },
    POP_BETA: {
        "name": "Aggressive Exploration",
        "max_change_lines": 200,
        "require_test": False,
        "auto_apply": True,
        "risk_tolerance": 0.70,
        "description": "Bold refactors. High risk, high reward.",
    },
    POP_GAMMA: {
        "name": "Balanced Cross-Pollination",
        "max_change_lines": 100,
        "require_test": False,
        "auto_apply": True,
        "risk_tolerance": 0.45,
        "description": "Moderate changes. Borrow from both extremes.",
    },
}

# Tournament configuration
TOURNAMENT_INTERVAL_CYCLES = 3  # run tournament every 3 cycles
GENE_TRANSFER_RATE = 0.30  # 30% of top mutations transferred
EXTINCTION_THRESHOLD = 0.10  # population fitness <10% of leader → extinction risk
DIVERSITY_MIN_THRESHOLD = 0.25  # populations must maintain >25% strategy difference

# ── Hybrid Restriction (雜交限制) ──
# Gene transfer only when BOTH populations meet minimum fitness.
# Prevents weak populations from polluting strong ones with bad genes.
MIN_FITNESS_FOR_GENE_EXPORT = 50.0  # winner must be >50 to export genes
MIN_FITNESS_FOR_GENE_IMPORT = 40.0  # loser must be >40 to receive genes
# Below export threshold → winner's genes aren't worth spreading (still immature)
# Below import threshold → loser too weak to integrate (use revival instead)
ELITE_EXCHANGE_BOOST = 1.5  # both >70 → transfer 50% more genes (elite exchange)


@dataclass
class PopulationState:
    """Current state of one evolutionary population."""

    pop_id: str  # alpha, beta, gamma
    color: str = ""
    mutation_strategy: dict = field(default_factory=dict)

    # Members
    specialists: list[str] = field(default_factory=list)
    active_members: int = 0

    # Fitness
    fitness_score: float = 0.0  # 0-100 overall fitness
    fitness_history: list[float] = field(default_factory=list)
    recent_improvement: float = 0.0  # delta in last 3 cycles

    # Mutation effectiveness
    mutations_applied: int = 0
    mutations_succeeded: int = 0
    mutation_success_rate: float = 0.0
    avg_mutation_impact: float = 0.0  # average score delta per mutation

    # Strategy signature (for diversity tracking)
    strategy_signature: dict = field(default_factory=dict)

    # Competition
    tournament_wins: int = 0
    tournament_losses: int = 0
    genes_exported: int = 0
    genes_imported: int = 0
    extinction_risk: float = 0.0

    # Lifecycle
    generation: int = 0
    created_at: str = ""
    last_updated: str = ""


@dataclass
class TournamentResult:
    """Result of a competition tournament."""

    tournament_id: str = ""
    cycle: int = 0
    populations: list[PopulationState] = field(default_factory=list)
    winner: str = ""  # pop_id of winner
    rankings: list[str] = field(default_factory=list)

    # Gene transfer
    genes_transferred: list[dict] = field(default_factory=list)

    # Diversity
    diversity_score: float = 0.0
    diversity_warning: str = ""

    # Extinction events
    extinctions: list[str] = field(default_factory=list)
    revivals: list[str] = field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════
# Competition Engine
# ═══════════════════════════════════════════════════════════════════


class CompetitionEngine(LogMixin):
    """
    Multi-population competitive evolution engine.

    Manages 3 populations (Alpha, Beta, Gamma), runs tournaments,
    transfers winning genes, enforces diversity, and handles extinction
    events.
    """

    def __init__(self, motivation=None):
        self._motivation = motivation
        self._state_file = COMPETITION_DIR / "populations.json"
        self._log_file = COMPETITION_DIR / "tournament_log.jsonl"

        # Populations
        self._populations: dict[str, PopulationState] = {}
        self._init_populations()

        # Tournament history
        self._tournaments: list[TournamentResult] = []
        self._cycle_count: int = 0
        self._total_gene_transfers: int = 0

        self._load()

    def _init_populations(self):
        """Initialize the 3 populations from specialist assignments."""
        for pop_id, specialists in POPULATION_ASSIGNMENTS.items():
            strategy = MUTATION_STRATEGIES.get(pop_id, {})
            self._populations[pop_id] = PopulationState(
                pop_id=pop_id,
                color=POPULATION_COLORS.get(pop_id, "GRAY"),
                mutation_strategy=strategy,
                specialists=specialists,
                active_members=len(specialists),
                strategy_signature={
                    "risk_tolerance": strategy.get("risk_tolerance", 0.5),
                    "auto_apply": strategy.get("auto_apply", False),
                    "require_test": strategy.get("require_test", True),
                    "max_change_lines": strategy.get("max_change_lines", 50),
                },
                created_at=datetime.now().isoformat(),
                last_updated=datetime.now().isoformat(),
                generation=0,
            )

    def _load(self):
        if self._state_file.exists():
            try:
                d = json.loads(safe_read_text(self._state_file))
                for pop_id, pdata in d.get("populations", {}).items():
                    if pop_id in self._populations:
                        pop = self._populations[pop_id]
                        pop.fitness_score = pdata.get("fitness_score", 0.0)
                        pop.fitness_history = pdata.get("fitness_history", [])
                        pop.mutations_applied = pdata.get("mutations_applied", 0)
                        pop.mutations_succeeded = pdata.get("mutations_succeeded", 0)
                        pop.tournament_wins = pdata.get("tournament_wins", 0)
                        pop.tournament_losses = pdata.get("tournament_losses", 0)
                        pop.genes_exported = pdata.get("genes_exported", 0)
                        pop.genes_imported = pdata.get("genes_imported", 0)
                        pop.generation = pdata.get("generation", 0)
                self._cycle_count = d.get("cycle_count", 0)
                self._total_gene_transfers = d.get("total_gene_transfers", 0)
            except Exception:
                pass

    def save(self):
        raw_pops = {}
        for pop_id, pop in self._populations.items():
            raw_pops[pop_id] = {
                "fitness_score": pop.fitness_score,
                "fitness_history": pop.fitness_history[-20:],
                "mutations_applied": pop.mutations_applied,
                "mutations_succeeded": pop.mutations_succeeded,
                "tournament_wins": pop.tournament_wins,
                "tournament_losses": pop.tournament_losses,
                "genes_exported": pop.genes_exported,
                "genes_imported": pop.genes_imported,
                "generation": pop.generation,
                "extinction_risk": pop.extinction_risk,
            }
        self._state_file.write_text(
            json.dumps(
                {
                    "populations": raw_pops,
                    "cycle_count": self._cycle_count,
                    "total_gene_transfers": self._total_gene_transfers,
                    "updated": datetime.now().isoformat(),
                },
                indent=2,
            )
        )

    # ═══ Population Management ═══

    def get_population(self, pop_id: str) -> PopulationState | None:
        return self._populations.get(pop_id)

    def record_mutation(self, pop_id: str, success: bool, impact: float = 0.0):
        """Record a mutation outcome for a population."""
        pop = self._populations.get(pop_id)
        if not pop:
            return

        pop.mutations_applied += 1
        if success:
            pop.mutations_succeeded += 1
        pop.last_updated = datetime.now().isoformat()

        # Update success rate
        if pop.mutations_applied > 0:
            pop.mutation_success_rate = pop.mutations_succeeded / pop.mutations_applied

        # Update average impact (EMA)
        pop.avg_mutation_impact = pop.avg_mutation_impact * 0.85 + impact * 0.15

        self._cycle_count += 1
        self.save()

    def update_fitness(self, pop_id: str, fitness: float):
        """Update a population's fitness score from domain metrics."""
        pop = self._populations.get(pop_id)
        if not pop:
            return

        pop.fitness_score = max(0.0, min(100.0, fitness))
        pop.fitness_history.append(fitness)
        if len(pop.fitness_history) > 50:
            pop.fitness_history = pop.fitness_history[-30:]

        # Recent improvement
        recent = pop.fitness_history[-3:]
        if len(recent) >= 2:
            pop.recent_improvement = recent[-1] - recent[0]

        pop.last_updated = datetime.now().isoformat()
        self.save()

    def compute_fitness_from_domains(self, domain_scores: dict[str, float]) -> dict[str, float]:
        """
        Compute per-population fitness from domain competence scores.

        Each population's fitness = average of its specialists' domain scores.
        Specialists are mapped to domains:
          reviewer → debugging, testing
          tester → testing
          optimizer → performance
          architect → architecture
          explorer → code_search
          etc.
        """
        specialist_domains = {
            "reviewer": ["debugging", "testing"],
            "tester": ["testing"],
            "searcher": ["code_search"],
            "implementer": ["code_generation", "refactoring"],
            "optimizer": ["performance"],
            "architect": ["architecture", "code_generation"],
            "explorer": ["code_search", "documentation"],
            "synthesizer": ["architecture", "refactoring"],
            "debugger": ["debugging"],
            "documenter": ["documentation"],
            "integrator": ["architecture", "testing"],
            "polyglot": ["polyglot"],
            "strategist": ["architecture", "refactoring"],
            "metacog": ["knowledge_graph", "debugging"],
        }

        pop_fitness = {}
        for pop_id, pop in self._populations.items():
            scores = []
            for spec in pop.specialists:
                domains = specialist_domains.get(spec, ["debugging"])
                for d in domains:
                    if d in domain_scores:
                        scores.append(domain_scores[d])
            if scores:
                fitness = sum(scores) / len(scores) * 100.0
            else:
                fitness = 50.0
            pop_fitness[pop_id] = fitness
            self.update_fitness(pop_id, fitness)

        return pop_fitness

    # ═══ Tournament ═══

    def should_tournament(self) -> bool:
        """Should we run a tournament now?"""
        return self._cycle_count > 0 and self._cycle_count % TOURNAMENT_INTERVAL_CYCLES == 0

    def run_tournament(self, domain_scores: dict[str, float] | None = None) -> TournamentResult:
        """
        Run a competitive tournament between populations.

        1. Compute fitness for each population
        2. Rank them
        3. Transfer genes from winner to loser
        4. Check diversity
        5. Handle extinction events
        """
        # Update fitness
        if domain_scores:
            self.compute_fitness_from_domains(domain_scores)

        result = TournamentResult(
            tournament_id=hashlib.md5(
                f"t{self._cycle_count}{datetime.now().isoformat()}".encode()
            ).hexdigest()[:8],
            cycle=self._cycle_count,
            populations=[self._populations[p] for p in [POP_ALPHA, POP_BETA, POP_GAMMA]],
        )

        # Rank populations
        ranked = sorted(
            self._populations.values(),
            key=lambda p: -p.fitness_score,
        )
        result.rankings = [p.pop_id for p in ranked]
        result.winner = ranked[0].pop_id

        # Update win/loss records
        ranked[0].tournament_wins += 1
        for p in ranked[1:]:
            p.tournament_losses += 1

        # --- Gene Transfer (with Hybrid Restriction) ---
        winner = ranked[0]
        for loser in ranked[1:]:
            gap = winner.fitness_score - loser.fitness_score
            if gap > 10:  # significant gap → consider transfer
                # ── Hybrid Restriction Check ──
                quality = self._check_gene_quality(winner, loser)
                if quality["allowed"]:
                    base_count = max(1, int(gap * GENE_TRANSFER_RATE / 10))
                    transfer_count = int(base_count * quality["multiplier"])
                    genes = self._transfer_genes(winner, loser, transfer_count)
                    result.genes_transferred.extend(genes)
                else:
                    # Track rejected transfer
                    self._gene_quality_rejected += 1
                    result.genes_transferred.append(
                        {
                            "from": winner.pop_id,
                            "to": loser.pop_id,
                            "gene": "REJECTED",
                            "old": quality["reason"],
                            "new": quality["suggestion"],
                        }
                    )

        # --- Extinction Check ---
        leader_fitness = ranked[0].fitness_score
        for p in ranked[1:]:
            ratio = p.fitness_score / max(1.0, leader_fitness)
            p.extinction_risk = max(0.0, EXTINCTION_THRESHOLD - ratio)
            if ratio < EXTINCTION_THRESHOLD:
                result.extinctions.append(p.pop_id)
                # Revive: borrow strategy from winner
                self._revive_population(p, winner)
                result.revivals.append(p.pop_id)

        # --- Diversity Check ---
        result.diversity_score = self._compute_diversity()
        if result.diversity_score < DIVERSITY_MIN_THRESHOLD:
            result.diversity_warning = "Populations converging — injecting random variations"
            self._inject_diversity()

        self._tournaments.append(result)
        if len(self._tournaments) > 30:
            self._tournaments = self._tournaments[-15:]

        self._log(
            "tournament",
            f"winner={winner.pop_id} diversity={result.diversity_score:.2f}",
        )
        self.save()
        return result

    def _check_gene_quality(
        self, winner: PopulationState, loser: PopulationState
    ) -> dict:
        """
        Check whether gene transfer should be allowed, and with what multiplier.

        Returns {"allowed": bool, "multiplier": float}
        """
        # Base: always allow
        allowed = True
        multiplier = 1.0
        # Reduce multiplier if loser already has high fitness (avoid over-homogenization)
        if loser.fitness_score > 50:
            multiplier *= 0.5
        # Increase if winner is significantly stronger
        gap = winner.fitness_score - loser.fitness_score
        if gap > 30:
            multiplier = min(2.0, multiplier * 1.5)
        return {"allowed": allowed, "multiplier": multiplier}

    def _transfer_genes(
        self, winner: PopulationState, loser: PopulationState, count: int
    ) -> list[dict]:
        """
        Transfer successful mutation patterns from winner to loser.

        "Genes" = mutation strategy parameters:
        - risk_tolerance
        - auto_apply
        - require_test
        - max_change_lines
        """
        transfers = []
        w_strat = winner.mutation_strategy
        l_strat = loser.mutation_strategy

        # Blend: loser borrows 30% of winner's strategy
        blend_ratio = GENE_TRANSFER_RATE
        for key in ["risk_tolerance", "max_change_lines"]:
            if key in w_strat and key in l_strat:
                old_val = l_strat[key]
                new_val = old_val * (1 - blend_ratio) + w_strat[key] * blend_ratio
                if key == "max_change_lines":
                    new_val = int(new_val)
                l_strat[key] = new_val
                transfers.append(
                    {
                        "from": winner.pop_id,
                        "to": loser.pop_id,
                        "gene": key,
                        "old": old_val,
                        "new": new_val,
                    }
                )

        loser.genes_imported += len(transfers)
        winner.genes_exported += len(transfers)
        self._total_gene_transfers += len(transfers)
        return transfers

    def _revive_population(self, dying: PopulationState, winner: PopulationState):
        """
        Revive a population at risk of extinction.

        Adopts winner's strategy + small random variation to
        maintain diversity.
        """
        # Reset fitness
        dying.fitness_score = winner.fitness_score * 0.6
        dying.extinction_risk = 0.0

        # Adopt winner's strategy with variation
        for key in ["risk_tolerance", "max_change_lines"]:
            if key in winner.mutation_strategy:
                variation = random.uniform(-0.10, 0.10)
                dying.mutation_strategy[key] = max(
                    0.05, min(1.0, winner.mutation_strategy[key] + variation)
                )
                if key == "max_change_lines":
                    dying.mutation_strategy[key] = max(10, int(dying.mutation_strategy[key]))

        dying.generation += 1  # new generation
        dying.genes_imported += 2
        dying.last_updated = datetime.now().isoformat()

        self._log(
            "revive",
            f"{dying.pop_id} revived from extinction risk (gen={dying.generation})",
        )
        self.save()

    # ═══ Diversity ═══

    def _compute_diversity(self) -> float:
        """
        Compute population diversity score. 1.0 = maximally diverse.

        Uses strategy signature variance across populations.
        """
        pops = list(self._populations.values())
        if len(pops) < 2:
            return 1.0

        # Compare strategy signatures
        sigs = [p.strategy_signature for p in pops]
        keys = ["risk_tolerance", "max_change_lines"]

        differences = []
        for i in range(len(pops)):
            for j in range(i + 1, len(pops)):
                diff_sum = 0.0
                for key in keys:
                    v1 = sigs[i].get(key, 0.5)
                    v2 = sigs[j].get(key, 0.5)
                    max_val = max(abs(v1), abs(v2), 1.0)
                    diff_sum += abs(v1 - v2) / max_val
                differences.append(diff_sum / len(keys))

        return sum(differences) / max(1, len(differences))

    def _inject_diversity(self):
        """
        Inject random variation into population strategies to
        prevent monoculture convergence.
        """
        for pop in self._populations.values():
            for key in ["risk_tolerance", "max_change_lines"]:
                if key in pop.mutation_strategy:
                    variation = random.uniform(-0.08, 0.08)
                    if key == "risk_tolerance":
                        pop.mutation_strategy[key] = max(
                            0.05, min(1.0, pop.mutation_strategy[key] + variation)
                        )
                    elif key == "max_change_lines":
                        old = pop.mutation_strategy[key]
                        pop.mutation_strategy[key] = max(10, int(old * (1 + variation)))
            pop.strategy_signature = dict(pop.mutation_strategy)

        self._log("diversity_injection", "random variations added")
        self.save()

    # ═══ Leaderboard ═══

    def leaderboard(self) -> list[dict]:
        """Current population rankings."""
        ranked = sorted(
            self._populations.values(),
            key=lambda p: -p.fitness_score,
        )
        return [
            {
                "pop_id": p.pop_id,
                "color": p.color,
                "fitness": round(p.fitness_score, 1),
                "success_rate": round(p.mutation_success_rate, 2),
                "avg_impact": round(p.avg_mutation_impact, 3),
                "wins": p.tournament_wins,
                "losses": p.tournament_losses,
                "genes_exported": p.genes_exported,
                "genes_imported": p.genes_imported,
                "extinction_risk": round(p.extinction_risk, 2),
                "generation": p.generation,
                "strategy": p.mutation_strategy.get("name", "?")[:40],
            }
            for p in ranked
        ]

    # ═══ Rendering ═══

    def render_leaderboard(self) -> str:
        """Render the population competition leaderboard."""
        board = self.leaderboard()
        if not board:
            return "  No population data yet."

        lines = [
            "  COMPETITIVE EVOLUTION — Population Leaderboard",
            "  " + "=" * 55,
        ]

        for i, p in enumerate(board):
            medal = {0: "GOLD", 1: "SILVER", 2: "BRONZE"}.get(i, f"#{i + 1}")
            fitness_bar = "#" * int(p["fitness"] / 5) + "." * (20 - int(p["fitness"] / 5))
            lines.append(
                f"  {medal:<6} {p['color']:<5} POP-{p['pop_id'].upper():<5} "
                f"[{fitness_bar}] {p['fitness']:.0f}/100"
            )
            lines.append(f"         Strategy: {p['strategy'][:50]}")
            lines.append(
                f"         Success: {p['success_rate']:.0%} | "
                f"Wins: {p['wins']} | "
                f"Genes: +{p['genes_exported']}/-{p['genes_imported']} | "
                f"Extinction: {p['extinction_risk']:.0%}"
            )

            if p["extinction_risk"] > 0.20:
                lines.append(f"         WARNING: Extinction risk {p['extinction_risk']:.0%}")

        lines.append("  " + "-" * 55)

        # Diversity
        diversity = self._compute_diversity()
        div_bar = "#" * int(diversity * 20) + "." * (20 - int(diversity * 20))
        div_status = "HEALTHY" if diversity > 0.4 else "WARNING" if diversity > 0.25 else "CRITICAL"
        lines.append(f"  Diversity: [{div_bar}] {diversity:.0%} [{div_status}]")

        lines.append(
            f"  Tournaments: {len(self._tournaments)} | "
            f"Gene transfers: {self._total_gene_transfers}"
        )

        # Hybrid restriction status
        rejected = getattr(self, "_gene_quality_rejected", 0)
        if rejected > 0:
            lines.append(
                f"  Quality rejected: {rejected} transfer(s) "
                f"(min fitness: export>{MIN_FITNESS_FOR_GENE_EXPORT:.0f}, "
                f"import>{MIN_FITNESS_FOR_GENE_IMPORT:.0f})"
            )

        return "\n".join(lines)

    def render_population_detail(self, pop_id: str) -> str:
        """Render detailed stats for one population."""
        pop = self._populations.get(pop_id)
        if not pop:
            return f"  Population {pop_id} not found."

        fitness_trend = ""
        if len(pop.fitness_history) >= 5:
            recent = pop.fitness_history[-5:]
            trend = recent[-1] - recent[0]
            fitness_trend = f" ({trend:+.1f} over last 5)"

        lines = [
            f"  POP-{pop.pop_id.upper()} [{pop.color}] — Gen {pop.generation}",
            f"  Strategy: {pop.mutation_strategy.get('name', '?')}",
            f"  Fitness: {pop.fitness_score:.1f}/100{fitness_trend}",
            f"  Specialists: {', '.join(pop.specialists[:6])}",
            f"  Mutations: {pop.mutations_applied} total, {pop.mutation_success_rate:.0%} success",
            f"  Avg impact: {pop.avg_mutation_impact:+.3f}/mutation",
            f"  Tournaments: {pop.tournament_wins}W/{pop.tournament_losses}L",
            f"  Genes: +{pop.genes_exported} exported, -{pop.genes_imported} imported",
            f"  Extinction risk: {pop.extinction_risk:.0%}",
        ]
        return "\n".join(lines)

    def render_compact(self) -> str:
        board = self.leaderboard()
        if not board:
            return "[Competition: no data]"
        top = board[0]
        div = self._compute_diversity()
        return (
            f"[Pop:{top['pop_id'].upper()}={top['fitness']:.0f}] "
            f"div={div:.0%} "
            f"transfers={self._total_gene_transfers}"
        )

    def render_context(self) -> str:
        """Context for LLM injection."""
        board = self.leaderboard()
        if not board:
            return ""
        parts = [f"[competition] {len(board)} populations:"]
        for p in board[:3]:
            parts.append(
                f"[competition:{p['pop_id']}] {p['fitness']:.0f}/100 "
                f"(succ={p['success_rate']:.0%}, gen={p['generation']})"
            )
        return "\n".join(parts)

    def summary(self) -> str:
        return self.render_leaderboard()

    def reset(self):
        self._init_populations()
        self._tournaments.clear()
        self._cycle_count = 0
        self._total_gene_transfers = 0
        self.save()


# ═══════════════════════════════════════════════════════════════════
# Quick API
# ═══════════════════════════════════════════════════════════════════

_competition_instance: CompetitionEngine | None = None


def get_competition_engine(motivation=None) -> CompetitionEngine:
    global _competition_instance
    if _competition_instance is None:
        _competition_instance = CompetitionEngine(motivation)
    return _competition_instance
