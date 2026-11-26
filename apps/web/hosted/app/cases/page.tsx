import { InvestigationDirectory } from "../../components/investigation-directory";

export const dynamic = "force-dynamic";
export const metadata = { title: "Published investigations" };

export default function CasesPage() {
  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <header className="hosted-case-header">
        <h1>Published investigations</h1>
        <p>Open an approved dossier to check its sources, evidence requests and released versions.</p>
      </header>
      <InvestigationDirectory heading="h2" />
    </main>
  );
}
