import { EvidenceNeeded as EvidenceNeededView } from "@/components/evidence-needed";
import type { DemoVersion } from "@/lib/demo-api";
import type { EvidenceRequestsView, EvidenceSourceView } from "@/lib/evidence-requests";

import { versionHref } from "./presentation";

function artifactHref({ recordId, versionId, span }: EvidenceSourceView) {
  const href = `${versionHref(recordId)}/artifacts/${encodeURIComponent(versionId)}`;
  return span ? `${href}?start=${span.start}&end=${span.end}#evidence-highlight` : href;
}

export function EvidenceNeeded({ record, state, canPrepare = false }: {
  record: DemoVersion;
  state: EvidenceRequestsView;
  canPrepare?: boolean;
}) {
  return <EvidenceNeededView
    sequence={record.sequence}
    hasPreviousVersion={record.previousId !== null}
    state={state}
    sourceHref={artifactHref}
    contributionHref={canPrepare
      ? (requestId) => `/demo/contribute?version=${record.id}&request=${encodeURIComponent(requestId)}`
      : undefined}
  />;
}
