import { CasePage } from "../../../components/case/case-page";
import { parseTab } from "../../../components/case/case-header";
import { Unavailable } from "../../../components/states";
import { getTranslator } from "../../../lib/i18n-server";
import { findCase } from "../../../lib/pages";

export const dynamic = "force-dynamic";

type Props = {
  params: Promise<{ slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Props) {
  const { slug } = await params;
  const found = await findCase(slug);
  return { title: found?.investigation.title ?? (await getTranslator()).t("states.metaUnavailable") };
}

export default async function CaseRoute({ params, searchParams }: Props) {
  const [{ slug }, query] = await Promise.all([params, searchParams]);
  const found = await findCase(slug);
  return found ? <CasePage {...found} tab={parseTab(query.tab)} /> : <Unavailable />;
}
