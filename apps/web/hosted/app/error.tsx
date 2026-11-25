"use client";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <section className="hosted-panel" role="alert">
        <h1>This page could not load</h1>
        <button className="hosted-button" onClick={reset}>Try again</button>
      </section>
    </main>
  );
}
