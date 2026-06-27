"""
Ralph — your terminal AI coding assistant.
Fully integrated: brain, enforcement, self-evolution, all tools.

Architecture:
  User → LLM → Tool Call → [PRE-GATE] → Execute → [VERIFY] → [POST-GATE] → Result
                                ↑ BLOCK              ↑ REJECT     ↑ State
  Brain: emotion detect, interoception, ErrorDB, intuition
  Evolve: self-healing, pattern detection, auto-rules
"""
import json, urllib.request, sys, os, time, subprocess, glob as globmod
from pathlib import Path
from datetime import datetime

# ═══ Config ═══
from src.config import (
    API_KEY, API_BASE, MODEL, FAST_MODEL, MAX_TOKENS, TEMPERATURE,
    SYSTEM_PROMPT, STATE_DIR, HOME, PROJECT_ROOT
)

# ═══ Tool schemas ═══
from src.tools.registry import TOOL_SCHEMAS

# ═══ Brain ═══
from src.brain import detect_emotion, Interoception, ErrorDB, Intuition

# ═══ Language ═══
from src.lang import detect, response_language, LANG_PROMPTS

# ═══ Audit ═══
from src.audit import log_tool_call, log_llm_exchange, log_error as audit_log_error, log_file_change

# ═══ Self-evolution ═══
from src.evolve import SelfHealer, SelfEvolution, SelfModify, ModelRouter, SkillCrystallizer

# ═══ Heartbeat ═══
from src.heartbeat import HeartbeatScheduler

# ═══ Knowledge Graph ═══
from src.knowledge import KnowledgeGraph

# ═══ Self-Test ═══
from src.selftest import TestRunner

# ═══ Friction & Defense (from Claude Code framework) ═══
from src.friction import (
    FrictionDetector, SalienceGate, ImmuneSystem,
    FailurePredictor, PreCommitPipeline, Blackboard
)

# ═══ Memory & Autonomy & Efficiency ═══
from src.consolidator import MemoryConsolidator
from src.autonomy import PriorityQueue, HebbianRouter, AnomalyDetector, SelfGovernor
from src.efficiency import TokenBudget, ContextCache, ContextOptimizer, CostOptimizer
from src.lsp import SymbolIndex

# ═══ Enforcement ═══
from src.enforce.gates import PreGate, PostGate, GateResult
from src.enforce.verify import AutoVerify
from src.enforce.compliance import ComplianceTracker

# ═══ Web tools ═══
from src.tools.web import web_search, web_fetch


# ═══════════════════════════════════════════════════════════════════
# Tool Execution
# ═══════════════════════════════════════════════════════════════════

def execute_tool(tool_name: str, tool_input: dict, cache: 'ContextCache' = None) -> str:
    """Execute a tool. Returns result string. Uses cache if provided."""
    # Check cache for read-only tools
    if cache and tool_name in ('Read', 'Glob', 'Grep'):
        cached = cache.get(tool_name, tool_input)
        if cached is not None:
            return cached

    result = _execute_tool_inner(tool_name, tool_input)

    # Cache write-through
    if cache and tool_name in ('Read', 'Glob', 'Grep') and not result.startswith('ERROR:'):
        cache.set(tool_name, tool_input, result)

    return result


def _execute_tool_inner(tool_name: str, tool_input: dict) -> str:
    try:
        if tool_name == 'Read':
            fp = tool_input['file_path']
            offset = tool_input.get('offset', 0)
            limit = tool_input.get('limit', 2000)
            content = Path(fp).read_text(encoding='utf-8')
            lines = content.split('\n')
            if offset:
                lines = lines[offset:]
            return '\n'.join(lines[:limit])

        elif tool_name == 'Write':
            fp = tool_input['file_path']
            Path(fp).parent.mkdir(parents=True, exist_ok=True)
            Path(fp).write_text(tool_input['content'], encoding='utf-8')
            return f"Wrote: {fp}"

        elif tool_name == 'Edit':
            fp = tool_input['file_path']
            old, new = tool_input['old_string'], tool_input['new_string']
            content = Path(fp).read_text(encoding='utf-8')
            if old not in content:
                return f"ERROR: old_string not found"
            Path(fp).write_text(content.replace(old, new, 1), encoding='utf-8')
            return f"Edited: {fp}"

        elif tool_name == 'SafeEdit':
            fp = tool_input['file_path']
            # Git snapshot before edit
            try:
                subprocess.run(['git', 'add', str(fp)], capture_output=True, timeout=5)
            except Exception:
                pass
            return execute_tool('Edit', tool_input, cache=None)

        elif tool_name == 'Bash':
            r = subprocess.run(tool_input['command'], shell=True,
                              capture_output=True, text=True, timeout=60)
            return (r.stdout + r.stderr)[:10000]

        elif tool_name == 'Glob':
            return '\n'.join(globmod.glob(tool_input['pattern'], recursive=True)[:200])

        elif tool_name == 'Grep':
            cmd = ['rg', '--no-heading', '-n', tool_input['pattern']]
            if 'path' in tool_input:
                cmd.append(tool_input['path'])
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            return r.stdout[:8000] if r.stdout else "No matches"

        elif tool_name == 'MultiRead':
            fps = tool_input['file_paths']
            limit = tool_input.get('lines', 100)
            out = []
            for fp in fps:
                try:
                    content = Path(fp).read_text(encoding='utf-8')
                    out.append(f"=== {fp} ===\n" + '\n'.join(content.split('\n')[:limit]))
                except Exception as e:
                    out.append(f"=== {fp} === ERROR: {e}")
            return '\n\n'.join(out)

        elif tool_name == 'BatchGrep':
            pattern = tool_input['pattern']
            fps = tool_input.get('file_paths', [])
            root = tool_input.get('root_dir', '.')
            if fps:
                cmd = ['rg', '--no-heading', '-n', pattern] + fps
            else:
                cmd = ['rg', '--no-heading', '-n', pattern, root]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            return r.stdout[:12000] if r.stdout else "No matches"

        elif tool_name == 'WebSearch':
            return web_search(tool_input['query'],
                            tool_input.get('max_results', 5))

        elif tool_name == 'WebFetch':
            return web_fetch(tool_input['url'])

        elif tool_name == 'IndexBuild':
            root = tool_input.get('root_dir', '.')
            files = globmod.glob(f"{root}/**/*", recursive=True)
            file_count = len([f for f in files if os.path.isfile(f)])
            return f"Indexed {file_count} files in {root}"

        elif tool_name == 'StructuralSearch':
            try:
                cmd = ['sg', '-p', tool_input['pattern']]
                if 'language' in tool_input:
                    cmd.extend(['-l', tool_input['language']])
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                return r.stdout[:8000] if r.stdout else "No matches"
            except FileNotFoundError:
                return ("ast-grep (sg) not installed. "
                        "Install: cargo install ast-grep")

        elif tool_name == 'Agent':
            desc = tool_input.get('description', '')
            prompt = tool_input.get('prompt', '')
            stype = tool_input.get('subagent_type', 'general')
            return (f"📦 Subagent [{stype}]: {desc}\n"
                    f"Prompt length: {len(prompt)} chars\n"
                    f"---\n{prompt[:3000]}\n---\n"
                    f"(Subagent execution delegated. Results will be synthesized.)")

        return f"Unknown tool: {tool_name}"

    except Exception as e:
        return f"ERROR: {e}"


# ═══════════════════════════════════════════════════════════════════
# LLM API Call
# ═══════════════════════════════════════════════════════════════════

def call_llm(messages, model=None):
    """Streaming LLM API call. Yields ('text', chunk) and ('done', final)."""
    import src.config as _cfg
    model = model or _cfg.MODEL
    api_base = _cfg.API_BASE
    api_key = _cfg.API_KEY
    body = json.dumps({
        'model': model,
        'messages': messages,
        'tools': TOOL_SCHEMAS,
        'max_tokens': MAX_TOKENS,
        'temperature': TEMPERATURE,
        'stream': True
    }).encode()

    req = urllib.request.Request(
        f"{api_base}/chat/completions",
        data=body,
        headers={
            'Content-Type': 'application/json',
            'Authorization': f"Bearer {api_key}"
        }
    )

    try:
        resp = urllib.request.urlopen(req, timeout=180)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode(errors='replace')[:300]
        print(f"\n  API Error {e.code}: {err_body}")
        yield ('text', f"API Error {e.code}")
        yield ('done', {'text': '', 'tool_calls': []})
        return

    tools = {}
    text = ""
    for line in resp:
        line = line.decode('utf-8', errors='replace').strip()
        if not line.startswith('data: '):
            continue
        d = line[6:]
        if d == '[DONE]':
            break
        try:
            delta = json.loads(d)['choices'][0].get('delta', {})
        except Exception:
            continue
        if 'content' in delta and delta['content']:
            text += delta['content']
            yield ('text', delta['content'])
        if 'tool_calls' in delta:
            for tc in delta['tool_calls']:
                i = tc.get('index', 0)
                if i not in tools:
                    tools[i] = {'id': '', 'name': '', 'args': ''}
                if 'id' in tc:
                    tools[i]['id'] = tc['id']
                if 'function' in tc:
                    if 'name' in tc['function']:
                        tools[i]['name'] = tc['function']['name']
                    if 'arguments' in tc['function']:
                        tools[i]['args'] += tc['function']['arguments']

    tcs = [{'id': t['id'], 'type': 'function',
            'function': {'name': t['name'], 'arguments': t['args']}}
           for t in tools.values() if t['name']]
    yield ('done', {'text': text, 'tool_calls': tcs})


# ═══════════════════════════════════════════════════════════════════
# Session Persistence
# ═══════════════════════════════════════════════════════════════════

def _session_file():
    return STATE_DIR / 'session.json'

def save_session(msgs):
    """Save session (exclude system prompt)."""
    _session_file().write_text(
        json.dumps([m for m in msgs if m['role'] != 'system'],
                   ensure_ascii=False),
        encoding='utf-8')

def load_session():
    """Load previous session."""
    f = _session_file()
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    return []


# ═══════════════════════════════════════════════════════════════════
# Ralph Engine
# ═══════════════════════════════════════════════════════════════════

class Ralph:
    """Deterministic AI coding agent with full self-evolution stack."""

    def __init__(self, resume=False):
        # Brain subsystems
        self.intero = Interoception()
        self.error_db = ErrorDB()
        self.intuition = Intuition()
        self.evolution = SelfEvolution()
        self.healer = SelfHealer()
        self.self_modify = SelfModify()
        self.router = ModelRouter()
        self.crystallizer = SkillCrystallizer()

        # P2: Heartbeat, Knowledge Graph, Self-Test
        self.heartbeat = HeartbeatScheduler()
        self.kg = KnowledgeGraph()
        self.tester = TestRunner()

        # P2+: Friction, Salience, Immune, Blackboard, PreMortem, PreCommit
        self.friction = FrictionDetector()
        self.salience = SalienceGate()
        self.immune = ImmuneSystem()
        self.blackboard = Blackboard()
        self.premortem = FailurePredictor()
        self.precommit = PreCommitPipeline()

        # Memory & Autonomy & Efficiency & LSP
        self.consolidator = MemoryConsolidator()
        self.task_queue = PriorityQueue()
        self.hebbian = HebbianRouter()
        self.anomaly_detector = AnomalyDetector()
        self.governor = SelfGovernor()
        self.token_budget = TokenBudget()
        self.context_cache = ContextCache()
        self.context_optimizer = ContextOptimizer()
        self.cost_optimizer = CostOptimizer()
        self.symbols = SymbolIndex()

        # Enforcement
        self.pregate = PreGate()
        self.postgate = PostGate()
        self.verifier = AutoVerify()
        self.compliance = ComplianceTracker()

        # Build system prompt
        system_content = SYSTEM_PROMPT

        # Inject auto-evolved rules
        evo_rules = self.evolution.get_rules_for_context()
        if evo_rules:
            system_content += '\n\n' + evo_rules

        # Inject knowledge graph context
        kg_context = self.kg.generate_context_prompt()
        if kg_context:
            system_content += '\n\n' + kg_context

        self.messages = [{"role": "system", "content": system_content}]

        if resume:
            past = load_session()
            if past:
                self.messages.extend(past)
                print(f"[resumed {len(past)} messages]")

        # Per-session state
        self.turn_count = 0
        self.session_start = datetime.now()

    def _build_context(self, user_input: str) -> str:
        """Build enriched context with brain/memory/language signals."""
        ctx_parts = []

        # Friction detection first (from Claude Code sense-signals)
        friction_result = self.friction.detect(user_input)
        if friction_result["verdict"] != "clean":
            ctx_parts.append(
                f"[friction: {friction_result['verdict']} "
                f"({friction_result['friction_score']:.2f}) "
                f"→ {friction_result['suggested_action'][:100]}]"
            )
            # Recurring friction → suggest delegation
            if self.friction.should_delegate():
                ctx_parts.append(
                    "[friction: high recurring friction — consider delegating to subagent]"
                )

        # Salience gate
        salience_result = self.salience.evaluate(user_input)
        if not salience_result["passed"]:
            ctx_parts.append(
                f"[salience: filtered — "
                f"rel={salience_result['relevance']:.2f} "
                f"nov={salience_result['novelty']:.2f}]"
            )

        # Emotion detection
        emotion = detect_emotion(user_input)
        if emotion != 'FLOW':
            ctx_parts.append(f"[brain: user emotion={emotion}]")

        # Intuition prediction
        prediction = self.intuition.predict(user_input)
        if prediction:
            ctx_parts.append(f"[intuition: predicted approach='{prediction}']")

        # Interoception state
        istate = self.intero.state
        if istate['stress'] > 0.5:
            ctx_parts.append(
                f"[intero: stress={istate['stress']}, "
                f"energy={istate['energy']}]"
            )

        # Compliance audit
        violations = self.compliance.audit()
        if violations:
            ctx_parts.append(
                "[compliance] " + ' | '.join(violations[:3])
            )

        # Blackboard pending
        pending = self.blackboard.get_all_pending()
        if pending:
            total = sum(len(t) for t in pending.values())
            ctx_parts.append(f"[blackboard: {total} pending tasks]")

        return '\n'.join(ctx_parts) if ctx_parts else ''

    def run(self, prompt: str):
        """Execute a single prompt through the agent loop."""
        C = '\033[36m'
        R = '\033[0m'

        # Language detection
        lang = detect(prompt)
        lang_hint = LANG_PROMPTS.get(lang, '')

        # Build enriched user message
        brain_ctx = self._build_context(prompt)
        user_content = prompt
        if brain_ctx:
            user_content = f"[internal]\n{brain_ctx}\n[/internal]\n\n{prompt}"
        if lang_hint:
            user_content = f"{lang_hint}\n\n{user_content}"

        self.messages.append({"role": "user", "content": user_content})
        self.turn_count = 0

        # Header
        print(f"{C}╭─ Ralph{R}")

        while self.turn_count < 30:
            self.turn_count += 1
            print(f"{C}│{R} ", end='', flush=True)

            # ── Model routing: use fast model for simple tasks ──
            if self.turn_count == 1:
                route = self.router.route(prompt)
                active_model = route['model']
                if route['tier'] == 'fast':
                    print(f"{C}[fast model: {active_model}]{R} ", end='', flush=True)
            else:
                active_model = None  # Use default for subsequent turns

            final = None
            for kind, content in call_llm(self.messages, model=active_model):
                if kind == 'text':
                    for ch in content:
                        sys.stdout.write(ch)
                        sys.stdout.flush()
                elif kind == 'done':
                    final = content

            if not final:
                break

            # No tool calls → assistant final message
            if not final['tool_calls']:
                self.messages.append({"role": "assistant", "content": final['text']})
                print(f"\n{C}╰{'─'*40}{R}")
                # Learn from this interaction
                self.intuition.learn(prompt[:80], 'text_response')
                save_session(self.messages)
                break

            # Has tool calls
            msg = {"role": "assistant", "tool_calls": final['tool_calls']}
            if final['text']:
                msg['content'] = final['text']
            self.messages.append(msg)

            # ═══ Execute each tool call with full enforcement ═══
            for tc in final['tool_calls']:
                tn = tc['function']['name']
                try:
                    ti = json.loads(tc['function']['arguments'])
                except json.JSONDecodeError:
                    ti = {}

                # ── PRE-GATE ──
                gate_result = self.pregate.check(tn, ti)
                if not gate_result.allowed:
                    print(f"\n{C}│{R} GATE: {gate_result.reason}")
                    if gate_result.action_required:
                        print(f"{C}│{R}    -> {gate_result.action_required}")
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc['id'],
                        "content": f"BLOCKED: {gate_result.reason}"
                    })
                    self.intero.record_event('gate_block', gate_result.reason)
                    continue

                # ── IMMUNE CHECK (Bash only) ──
                if tn == 'Bash':
                    cmd = ti.get('command', '')
                    immune_result = self.immune.full_check(cmd)
                    if not immune_result["safe"]:
                        blocks = immune_result["innate_blocks"]
                        if blocks:
                            print(f"\n{C}│{R} IMMUNE BLOCK: {blocks[0]['message']}")
                            self.messages.append({
                                "role": "tool",
                                "tool_call_id": tc['id'],
                                "content": f"IMMUNE-BLOCKED: {blocks[0]['message']}"
                            })
                            self.immune.log_threat(
                                blocks[0]["id"], cmd,
                                blocks[0]["severity"], handled=True
                            )
                            continue
                        # Warnings
                        for w in immune_result["innate_warnings"]:
                            print(f"\n{C}│{R} IMMUNE: {w['message']}")
                        for m in immune_result["adaptive_matches"]:
                            print(f"\n{C}│{R} IMMUNE: Known threat '{m['id']}' "
                                  f"— fix: {m['fix'][:80]}")

                # ── PRE-MORTEM for high-risk operations ──
                if (tn in ('Edit', 'Write', 'SafeEdit')
                        and self.premortem.should_trigger(
                            f"{tn} {ti.get('file_path','')} "
                            f"{ti.get('old_string','')[:100]}"
                        )):
                    pm = self.premortem.analyze(
                        f"{tn}: {ti.get('file_path', '')}",
                        ti
                    )
                    if pm["verdict"] in ("No-Go", "Go-with-fixes"):
                        print(
                            f"\n{C}│{R} PRE-MORTEM: {pm['verdict']} — "
                            f"{pm['recommendation'][:120]}"
                        )

                # ── EXECUTE ──
                start = time.time()
                result = execute_tool(tn, ti, cache=self.context_cache)
                elapsed = time.time() - start

                # ── Self-heal on error ──
                if result.startswith('ERROR:'):
                    heal = self.healer.heal(ti.get('file_path', ''), result)
                    if heal.get('fixed'):
                        # Retry once after healing
                        result = execute_tool(tn, ti)
                        result = f"[Auto-healed: {heal['action']}]\n{result}"
                    else:
                        self.intero.record_event('error', result[:200])
                        self.error_db.add(tn, result)
                        audit_log_error(tn, result)

                # ── POST-GATE ──
                post = self.postgate.check(tn, ti, result)

                # ── AUTO-VERIFY after Write/Edit ──
                if tn in ('Edit', 'Write', 'SafeEdit'):
                    verify_result = self.verifier.check(tn, ti)
                    if verify_result:
                        result = f"{result}\n⚠️ VERIFY: {verify_result}"
                    log_file_change(ti.get('file_path', ''), tn, result[:500])

                # ── Mark read for pregate tracking ──
                if tn == 'Read':
                    self.pregate.mark_read(ti.get('file_path', ''))

                # ── Record for evolution ──
                if result.startswith('ERROR:'):
                    self.evolution.record('error', tn, result[:300])
                    # Learn into knowledge graph
                    self.kg.learn_from_error(
                        result[:200], tn,
                        'Auto-recorded from tool error',
                        [ti.get('file_path', '')] if 'file_path' in ti else []
                    )
                else:
                    self.evolution.record('tool_call', tn, 'success')
                    # Learn code structure from reads
                    if tn == 'Read' and 'file_path' in ti:
                        fp = ti['file_path']
                        if fp.endswith('.py') and 'ERROR' not in result[:20]:
                            self.kg.learn_from_code(fp)

                # ── Audit log ──
                log_tool_call(tn, ti, result, not result.startswith('ERROR:'))

                # ── Tool result display ──
                short = result[:200].replace('\n', ' ')
                elapsed_str = f" ({elapsed:.1f}s)" if elapsed > 1 else ""
                print(f"\n{C}│{R}  {tn}{elapsed_str}: {short}{'...' if len(result) > 200 else ''}")

                # ── Append tool result ──
                self.messages.append({
                    "role": "tool",
                    "tool_call_id": tc['id'],
                    "content": result
                })

            # Save session after each turn
            save_session(self.messages)

            # Evolution analysis every 5 turns
            if self.turn_count % 5 == 0:
                findings = self.evolution.analyze()
                if findings:
                    for f in findings:
                        print(f"{C}│{R} 🧬 EVO: {f['action'][:100]}")

            # Heartbeat: health check every 10 turns
            if self.turn_count % 10 == 0:
                hb = self.heartbeat.tick(error_db=self.error_db)
                if hb:
                    health = [r for r in hb if r['source'] == 'health']
                    if health:
                        findings = health[0].get('findings', [])
                        p0 = sum(1 for f in findings if f.get('severity') == 'P0')
                        if p0:
                            print(f"{C}│{R} HEALTH: {p0} P0 issues found")

        # Session end
        print(f"{C}╰{'─'*40}{R}")
        save_session(self.messages)

    def repl(self):
        """Interactive REPL loop."""
        print("Ralph Engine — type /help for commands, Ctrl+C to exit")
        while True:
            try:
                user = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye.")
                break
            if not user:
                continue
            if user.startswith('/'):
                self._handle_command(user)
            else:
                self.run(user)

    def _handle_command(self, cmd: str):
        """Handle slash commands."""
        parts = cmd.split()
        c = parts[0].lower()

        if c == '/help':
            print("Commands:")
            print("  /help       — this")
            print("  /status     — engine state")
            print("  /model <m>  — switch model")
            print("  /cost       — token/cost summary")
            print("  /audit      — compliance audit")
            print("  /evolve     — self-evolution findings")
            print("  /skills     — crystallized skills")
            print("  /route      — model routing stats")
            print("  /health     — health check")
            print("  /kg         — knowledge graph stats")
            print("  /test       — run self-tests")
            print("  /friction   — friction signal analysis")
            print("  /immune     — immune system status")
            print("  /board      — blackboard status")
            print("  /precommit  — pre-commit pipeline")
            print("  /memory     — memory layer stats")
            print("  /lsp        — symbol index stats")
            print("  /cache      — context cache stats")
            print("  /budget     — token budget status")
            print("  /govern     — self-governance status")
            print("  /reset      — reset session")
            print("  /quit       — exit")

        elif c == '/status':
            import src.config as _cfg
            s = self.intero.state
            print(f"  Model: {_cfg.MODEL}")
            print(f"  Turns: {self.turn_count}")
            print(f"  Stress: {s['stress']:.2f}  Focus: {s['focus']:.2f}  Energy: {s['energy']:.2f}")
            print(f"  Messages: {len(self.messages)}")
            print(f"  Compliance: {self.compliance.summary}")

        elif c == '/model' and len(parts) > 1:
            import src.config as cfg
            m = parts[1]
            if m in cfg.MODEL_PRESETS:
                cfg.MODEL = cfg.MODEL_PRESETS[m]
                print(f"  Model → {cfg.MODEL}")
            else:
                print(f"  Unknown. Options: {list(cfg.MODEL_PRESETS.keys())}")

        elif c == '/cost':
            from src.cost import CostTracker
            ct = CostTracker()
            print(f"  {ct.summary}")

        elif c == '/audit':
            violations = self.compliance.audit()
            if violations:
                for v in violations:
                    print(f"  ⚠️ {v}")
            else:
                print("  ✅ All clear")

        elif c == '/evolve':
            findings = self.evolution.analyze()
            if findings:
                for f in findings:
                    print(f"  🧬 {f['type']}: {f['action'][:120]}")
            else:
                print("  No new evolution findings.")
            # Show recent mutations
            mutations = self.self_modify.get_recent_mutations(5)
            if mutations:
                print(f"  Recent self-modifications: {len(mutations)}")
                for m in mutations[-3:]:
                    print(f"    [{m['ts'][:16]}] {Path(m['file']).name}: {m['reason'][:80]}")

        elif c == '/skills':
            skills = self.crystallizer.skills
            if skills:
                print(f"  Crystallized skills: {len(skills)}")
                for sid, s in sorted(skills.items(),
                                    key=lambda x: -x[1].get('usage_count', 0)):
                    print(f"  🎯 {s['name']} — used {s['usage_count']}x "
                          f"({s.get('success_rate', 0):.0%} success)")
            else:
                print("  No skills crystallized yet.")

        elif c == '/route':
            stats = self.router.get_routing_stats()
            print(f"  Total routed: {stats['total']}")
            print(f"  Tiers: {stats['tiers']}")
            print(f"  Fast model usage: {stats.get('fast_pct', 0)}%")
            print(f"  Est. savings: ${stats.get('estimated_savings', 0):.4f}")

        elif c == '/health':
            print(f"  {self.heartbeat.summary()}")
            findings = self.heartbeat.health.run_all()
            if findings:
                for f in findings:
                    sev = f.get('severity', '??')
                    print(f"  [{sev}] {f.get('detail', str(f))[:120]}")
            else:
                print("  ✅ No issues found")

        elif c == '/kg':
            stats = self.kg.stats
            print(f"  Nodes: {stats['total_nodes']} ({stats['node_types']})")
            print(f"  Edges: {stats['total_edges']} ({stats['edge_types']})")
            print(f"  Density: {stats['density']}")
            hubs = self.kg.most_connected(top_n=5)
            if hubs:
                print(f"  Top hubs:")
                for h in hubs:
                    n = h['node']
                    print(f"    {n['label'][:50]} ({n['type']}, {h['connections']} links)")
            chains = self.kg.find_causal_chains()
            if chains:
                print(f"  Causal chains: {len(chains)}")
                for chain in chains[-3:]:
                    labels = [self.kg.nodes.get(n, {}).get('label', n)[:30] for n in chain]
                    print(f"    {' → '.join(labels)}")

        elif c == '/test':
            print("  Running smoke tests...")
            smoke_ok = self.tester.run_smoke()
            if smoke_ok:
                print(f"  ✅ Smoke tests passed")
            else:
                print(f"  ❌ Smoke tests FAILED")
            last = self.tester.get_last_results()
            if last.get('last'):
                l = last['last']
                print(f"  Last run: {l['passed_count']}/{l['total']} passed")

        elif c == '/friction':
            recurring = self.friction.get_recurring(2)
            if recurring:
                print(f"  Recurring friction signals:")
                for r in recurring:
                    print(f"    {r['signal']}: {r['count']}x")
            else:
                print(f"  No recurring friction patterns.")
            recent = self.friction.recent_frictions[-3:]
            if recent:
                print(f"  Recent friction scores:")
                for r in recent:
                    print(f"    {r['verdict']} ({r['friction_score']:.2f})")

        elif c == '/immune':
            vaccines = self.immune.vaccines
            print(f"  Vaccines: {len(vaccines)} learned threat patterns")
            for v in vaccines[-5:]:
                print(f"    [{v['severity']}] {v['pattern'][:60]} "
                      f"(hits: {v.get('hit_count', 0)})")

        elif c == '/board':
            print(f"  {self.blackboard.summary}")
            all_pending = self.blackboard.get_all_pending()
            if all_pending:
                for agent, tasks in all_pending.items():
                    for t in tasks[:3]:
                        print(f"    [{agent}] {t.get('description', '?')[:80]}")

        elif c == '/memory':
            s = self.consolidator.stats
            print(f"  Memory layers:")
            for layer, ldata in s.items():
                print(f"    {layer}: {ldata['entries']} entries "
                      f"(retention: {ldata['retention_days']}d)")

        elif c == '/lsp':
            if self.symbols._built is None:
                print("  Building symbol index (first run)...")
                count = self.symbols.build()
                print(f"  Indexed {count} symbols")
            else:
                s = self.symbols.stats
                print(f"  Symbols: {s['total_symbols']} total, "
                      f"{s['unique_names']} unique names")
                print(f"  Files indexed: {s['files_indexed']}")
                print(f"  Cross-refs: {s['cross_refs_total']}")
                print(f"  Orphans: {s['orphans']}")
                print(f"  Broken links: {s['broken_links']}")
                hubs = self.symbols.most_referenced(5)
                if hubs:
                    print(f"  Top hubs:")
                    for h in hubs:
                        print(f"    {h['name']}: {h['ref_count']} refs")

        elif c == '/cache':
            s = self.context_cache.stats
            print(f"  Cache: {s['size']}/{s['max_size']} entries")
            print(f"  Hit rate: {s['hit_rate']:.0%} "
                  f"({s['hits']} hits / {s['misses']} misses)")

        elif c == '/budget':
            print(f"  {self.token_budget.summary}")

        elif c == '/govern':
            print(f"  {self.governor.summary}")
            cycle = self.governor.cycle()
            print(f"  Last cycle #{self.governor.cycle_count}: "
                  f"score={self.governor.last_score} "
                  f"streak={self.governor.streak}")
            print(f"  Next: {cycle['next_action'][:120]}")
            self.messages = [self.messages[0]]  # Keep system prompt
            self.pregate.reset()
            self.turn_count = 0
            print("  Session reset.")

        elif c == '/quit':
            print("Goodbye.")
            sys.exit(0)

        else:
            print(f"  Unknown: {c}")
