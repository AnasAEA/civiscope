"""Where the retrieval component plugs in (issue #16).

``RetrievalProvider`` in ``orchestration`` is the interface. ``default_retrieval_provider`` is the
single place the worker asks for one; return the real provider from it when it exists. Until then
the stub below suggests nothing and says so.
"""

from collections.abc import Sequence

from civiscope_api.contracts import ArtifactVersion, InferredRelationship, MethodRef
from civiscope_api.investigation.orchestration import RetrievalProvider

NO_RETRIEVAL_LIMITATION = (
    "No retrieval method is installed. Only hyperlinks and identical passages observed during "
    "collection are listed; related material that is paraphrased or unlinked is not suggested."
)


class NoRetrieval:
    """Stub provider: proposes no relationship. It is not a retrieval baseline."""

    method = MethodRef(name="civiscope-no-retrieval", version="0")
    limitations: tuple[str, ...] = (NO_RETRIEVAL_LIMITATION,)

    def related(self, artifacts: Sequence[ArtifactVersion]) -> Sequence[InferredRelationship]:
        return ()


def default_retrieval_provider() -> RetrievalProvider:
    return NoRetrieval()
