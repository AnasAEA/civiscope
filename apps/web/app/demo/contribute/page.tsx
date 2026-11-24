import { randomUUID } from "node:crypto";
import Link from "next/link";

import { DEMO_SOURCE_URL, getDemoCurrentEvidenceRequests, getDemoState } from "@/lib/demo-api";
import { demoRole, requireLocalDemo } from "@/lib/demo-session";
import type { EvidenceRequestView } from "@/lib/evidence-requests";
import { REQUEST_ID_RE, UUID_RE } from "@/lib/ids";

import { ContributionForm, InvitationForm } from "../forms";

export default async function ContributePage({ searchParams }: PageProps<"/demo/contribute">) {
  const config = await requireLocalDemo();
  const { request, version } = await searchParams;
  const hasContext = request !== undefined || version !== undefined;
  const canPrepare = hasContext && await demoRole(config) === "manager";
  let target: EvidenceRequestView | undefined;
  if (
    canPrepare &&
    typeof request === "string" &&
    REQUEST_ID_RE.test(request) &&
    typeof version === "string" &&
    UUID_RE.test(version)
  ) {
    const token = config.bundle.principals.manager.credential;
    const result = await getDemoState(config, token);
    if (result.ok && result.data.record?.id === version) {
      const current = await getDemoCurrentEvidenceRequests(config, token, result.data.record);
      if (current.ok && current.data.kind === "available") {
        target = current.data.requests.find((item) => item.id === request && item.gap !== "resolved");
      }
    }
  }

  return (
    <>
      <nav className="page-nav" aria-label="Breadcrumb">
        <Link href="/demo" className="back-link">Local investigation</Link>
      </nav>
      <h1>Contribute a source</h1>
      <p>Use an invitation from the manager and a URL from the investigation’s synthetic source collection.</p>
      {target ? (
        <section className="demo-section" aria-labelledby="contribution-request">
          <h2 id="contribution-request">{target.title}</h2>
          <p>{target.reason}</p>
          <p>{target.action}</p>
          <p>Share this request wording privately when you send the invitation.</p>
          <InvitationForm key={target.id} fixedRequestId={target.id} />
          <Link href="/demo#contribution-invitation" className="quote-link">Open the invitation form</Link>
        </section>
      ) : canPrepare ? (
        <p>Request details are unavailable. <Link href="/demo#evidence-needed" className="quote-link">Check the latest publication</Link>.</p>
      ) : null}
      <section className="demo-section">
        <h2>Source submission</h2>
        <p>
          Your invitation determines the recorded contributor. Your private receipt tracks collection for this submission.
          People with investigation access can check later publications for changes to the evidence.
        </p>
        <ContributionForm
          initialKey={randomUUID()}
          source={hasContext ? "" : DEMO_SOURCE_URL}
          initialNote={target ? Array.from(target.title).slice(0, 2000).join("") : ""}
          requestId={target?.id}
        />
      </section>
    </>
  );
}
