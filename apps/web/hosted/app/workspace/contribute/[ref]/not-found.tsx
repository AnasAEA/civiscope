import Link from "next/link";

export default function ContributionNotFound() {
  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <section className="hosted-panel">
        <h1>Contribution unavailable</h1>
        <p>This contribution link is unavailable. You can still read the public investigations.</p>
        <div className="workspace-onboarding">
          <Link href="/cases">Browse public investigations</Link>
          <Link href="/mission#participation">How participation works</Link>
        </div>
      </section>
    </main>
  );
}
