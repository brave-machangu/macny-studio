# CLAUDE.md

@AGENTS.md

## Claude Code specifics
- Read the relevant `docs/*.md` file before changing a subsystem; update the doc in the same
  change if the design moves.
- Current phase and acceptance criteria live in `docs/IMPLEMENTATION_ROADMAP.md`. Work phase by
  phase; do not start a phase whose dependencies are not green.
- Before claiming a phase is done, run `pytest -q` (and `npm test` for frontend work) and report
  the real output.
- Python must run inside `.venv` (Ubuntu's PEP 668 blocks system pip installs).
- Ollama: `http://localhost:11434`, model `qwen3:1.7b`, always `think: false`,
  `format: <JSON schema>`, `temperature: 0.2` (0 for extraction), context window is 4096 tokens:
  keep prompts small.
- Do not install new system packages, pull new models, or add paid services without asking.
- Do not commit or push unless the user asks.
- Live interview prep: keep functions short and named for what they do so a small change can be
  made quickly (e.g. a reputation delta lives in one table in `core/reputation.py`).
