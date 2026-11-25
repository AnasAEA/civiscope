"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  requestResolutionSchema, WorkspaceError, workspaceMessage,
  type PublicRequestContext, type WorkspaceRequest,
} from "../../lib/workspace-client";
import { ContributionForm } from "./submissions";

export function ContextualContribution({ context, request, onReceipt, writes }: {
  context: PublicRequestContext;
  request: WorkspaceRequest;
  onReceipt: (id: string) => void;
  writes: boolean;
}) {
  const [target, setTarget] = useState<ReturnType<typeof requestResolutionSchema.parse> | null>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!writes) return;
    const abort = new AbortController();
    request(`/public-requests/${context.ref}`, { signal: abort.signal })
      .then((body) => {
        if (abort.signal.aborted) return;
        const result = requestResolutionSchema.parse(body);
        setTarget(result.ref === context.ref ? result : null);
      })
      .catch((error: unknown) => {
        if (abort.signal.aborted) return;
        setTarget(null);
        if (!(error instanceof WorkspaceError && error.status === 404)) {
          setError(workspaceMessage(error));
        }
      });
    return () => abort.abort();
  }, [context.ref, request, writes]);

  if (!writes) return <p>Contributions are closed. <Link href={context.caseHref}>Return to the public dossier</Link>.</p>;
  if (target === undefined) return <p role="status">Checking this request…</p>;
  if (target?.gap === "open" && target.actions.includes("contribute")) {
    return <ContributionForm request={request} onReceipt={onReceipt}
      investigationId={target.investigation_id} requestId={target.evidence_request_id} />;
  }
  return (
    <p role={error ? "alert" : "status"}>
      {error || "This contribution request is unavailable."}{" "}
      <Link href={context.caseHref}>Return to the public dossier</Link>.
    </p>
  );
}
