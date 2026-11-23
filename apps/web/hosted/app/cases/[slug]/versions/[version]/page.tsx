import { PublicDossier } from "../../../../../components/publication";
import { Unavailable } from "../../../../../components/states";
import { findCase } from "../../../../../lib/pages";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ slug: string; version: string }> };

export async function generateMetadata({ params }: Props) {
  const { slug, version } = await params;
  const found = await findCase(slug, version);
  return { title: found ? `${found.investigation.title} · V${found.version.number}` : "Publications unavailable" };
}

export default async function VersionPage({ params }: Props) {
  const { slug, version } = await params;
  const found = await findCase(slug, version);
  return found ? <PublicDossier {...found} /> : <Unavailable />;
}
