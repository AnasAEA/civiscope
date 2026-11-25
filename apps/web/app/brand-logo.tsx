import Link from "next/link";

export function BrandLogo({ linked = false }: { linked?: boolean }) {
  const content = (
    <span className="brand-lockup">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/civiscope-mark.png"
        alt=""
        width={34}
        height={24}
        className="brand-mark"
      />
      <span className="brand-text" aria-hidden="true">
        Civi<span>scope</span>
      </span>
    </span>
  );

  return (
    <p className="wordmark">
      {linked ? (
        <Link href="/" className="wordmark-link" aria-label="Civiscope">
          {content}
        </Link>
      ) : (
        <span aria-label="Civiscope">{content}</span>
      )}
    </p>
  );
}
