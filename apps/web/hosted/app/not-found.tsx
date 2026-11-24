import Link from "next/link";

export default function NotFound() {
  return (
    <main id="main" className="hosted-main">
      <section className="hosted-panel">
        <h1>Publication not found</h1>
        <p>This address has no public record.</p>
        <Link href="/cases">Browse investigations</Link>
      </section>
    </main>
  );
}
