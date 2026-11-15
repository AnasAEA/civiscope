"""Thin orchestration boundary: acquire evidence, analyse it, assemble a machine version.

Each step is a plain function with typed input and output, so durable execution (the worker),
retrieval (the analysis component) and evaluation can be supplied independently.
"""

from civiscope_api.investigation.orchestration import (
    RetrievalProvider,
    acquire_evidence,
    analyze_evidence,
    assemble_investigation,
)

__all__ = ["RetrievalProvider", "acquire_evidence", "analyze_evidence", "assemble_investigation"]
