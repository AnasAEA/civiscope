import { CaseFilters, CaseGrid, filterCases, NoCases, parseMaterial } from "../../components/case/case-index";
import { Unavailable } from "../../components/states";
import { getCatalog } from "../../lib/catalog";

export const dynamic = "force-dynamic";
export const metadata = { title: "Published investigations" };

export default async function CasesPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [catalog, query] = await Promise.all([getCatalog(), searchParams]);
  if (!catalog) return <Unavailable />;
  const material = parseMaterial(query.material);
  const items = filterCases(catalog.investigations, material);
  const fictional = catalog.investigations.some((item) => item.material === "fictional");

  return (
    <main id="main" tabIndex={-1} className="frame pb-24 pt-16 md:pt-20">
      <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
        <div className="lg:col-span-7">
          <h1 className="text-h1">Published investigations</h1>
          <p className="mt-5 max-w-[56ch] text-lead text-fg-2">
            Every case starts from one link and shows the saved pages, how they connect and what is still missing.
          </p>
        </div>
        {fictional ? (
          <p className="text-[15.5px] leading-relaxed text-fg-2 lg:col-span-5">
            Demo cases run on fictional websites made for demonstration, and say so on every page.
          </p>
        ) : null}
      </div>
      <div className="mt-12 border-t border-line pt-8">
        {catalog.investigations.length === 0 ? <NoCases /> : (
          <>
            <CaseFilters items={catalog.investigations} current={material} />
            <CaseGrid items={items} className="mt-8" />
          </>
        )}
      </div>
    </main>
  );
}
