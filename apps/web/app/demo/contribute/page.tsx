import { randomUUID } from "node:crypto";
import Link from "next/link";

import { DEMO_SOURCE_URL } from "@/lib/demo-api";
import { ContributionForm } from "../forms";

export default function ContributePage() {
  return (
    <>
      <nav className="page-nav" aria-label="Breadcrumb">
        <Link href="/demo" className="back-link">Local investigation</Link>
      </nav>
      <h1>Contribute a source</h1>
      <p>Add a fictional publication to the blue sludge investigation.</p>
      <section className="demo-section">
        <h2>Source submission</h2>
        <p>
          Your invitation determines the recorded contributor. Your private receipt tracks
          collection while the investigation awaits publication.
        </p>
        <ContributionForm initialKey={randomUUID()} source={DEMO_SOURCE_URL} />
      </section>
    </>
  );
}
