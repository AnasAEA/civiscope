import Link from "next/link";

export function Unavailable() {
  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <section className="hosted-panel" role="alert">
        <h1>Publications temporarily unavailable</h1>
        <p>The publication catalog could not be read. Please try again shortly.</p>
        <Link href="/cases">Back to investigations</Link>
      </section>
    </main>
  );
}
