# AI Development Log

Honest record of how AI tools were used. Append one entry per significant AI-assisted change.
Format: date · tool/model · what was asked · what was produced · what humans verified/changed.

---

## 2026-12-27 · Claude Code (Claude Opus 5.5) · Phase 0 planning
- **Asked:** inspect repo/environment and write planning documents; no implementation.
- **Inspection (commands actually run):** repo has no commits, no remote, only empty dirs
  (`assets backend docs frontend renderer tests`). Verified Python 3.12.3, Node 24.14.1, npm 11.11.0,
  FFmpeg/ffprobe 6.1.1 (libx264, aac, drawtext, xfade present), DejaVu fonts installed, Ollama 0.40.26
  with `qwen3:1.7b` (Q4_K_M, 4096 ctx, fully in VRAM when loaded). `tesseract` not installed.
  No Python web packages installed system-wide (venv required).
- **LLM probe:** one `/api/chat` call with `think:false` + JSON schema extracting bakery brief fields
  returned valid JSON in 8.0 s (includes model load). Output was correct for that example.
- **Produced:** AGENTS.md, CLAUDE.md, README.md, .gitignore, docs/* (10 files).
- **Human verification:** pending review by the team.
