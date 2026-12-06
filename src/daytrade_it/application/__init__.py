"""Application layer: use cases that orchestrate the domain and infrastructure.

Subpackages:
- ``handlers``: the backtest handler behind the MCP ``backtest`` tool.
- ``news``: helpers for the news LLM judge (mention prefilter).
- ``signals``: live entry rules (news entry, no-chase filter).
- ``trading``: the auto trader that turns signals into orders and closes positions.
- ``replay``: day replay of the live code path for research.
- ``research``: forward-gate evaluation.
"""
