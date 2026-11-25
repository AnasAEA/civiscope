import { notFound } from "next/navigation";
import { PublicDossier } from "../../components/publication";
import { getShowcase } from "../../lib/catalog";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Fictional training showcase",
  robots: { index: false, follow: false },
};

export default async function Showcase({ searchParams }: {
  searchParams: Promise<{ version?: string | string[] }>;
}) {
  const investigation = await getShowcase();
  if (!investigation) notFound();
  const { version: requested } = await searchParams;
  const index = requested === undefined ? investigation.versions.length - 1
    : investigation.versions.findIndex(({ number }) => String(number) === requested);
  const version = investigation.versions[index];
  if (!version) notFound();
  return <PublicDossier investigation={investigation} version={version}
    previous={investigation.versions[index - 1]} fictional />;
}
