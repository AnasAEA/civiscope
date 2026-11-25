import Link from "next/link";

export default function MissingVersion() {
  return (
    <section className="receipt-error">
      <h1>Version unavailable</h1>
      <p>Check the version link or return to the publications available to you.</p>
      <Link href="/demo#history" className="back-link">Publication history</Link>
    </section>
  );
}
