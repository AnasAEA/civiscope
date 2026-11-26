"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export default function NotFound() {
  const pathname = usePathname() ?? "";
  const evidenceMatch = pathname.match(/^\/cases\/([a-z0-9][a-z0-9-]{0,63})\/versions\/([0-9]+)\/evidence\/.+/);

  if (evidenceMatch) {
    const [, slug, version] = evidenceMatch;
    return (
      <main id="main" tabIndex={-1} className="hosted-main">
        <section className="hosted-panel">
          <h1>Evidence item not found</h1>
          <p>This evidence identifier is not part of Version {version} of this dossier.</p>
          <p>
            <Link href={`/cases/${slug}/versions/${version}`}>← Back to Version {version} dossier</Link>
            {" · "}
            <Link href="/cases">Browse investigations</Link>
          </p>
        </section>
      </main>
    );
  }

  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <section className="hosted-panel">
        <h1>Publication not found</h1>
        <p>This address has no public record.</p>
        <Link href="/cases">Browse investigations</Link>
      </section>
    </main>
  );
}
