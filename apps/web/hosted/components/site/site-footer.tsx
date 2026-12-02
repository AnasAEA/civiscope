import Link from "next/link";

import { WorkspaceFooterLink } from "../primary-navigation";
import { Logo } from "./logo";

type Column = { title: string; links: { label: string; href: string }[] };

const LINK = "inline-flex py-1 text-[15px] text-fg-2 transition-colors hover:text-fg";

/** Site footer: what Civiscope is, where to go next, and the credits for every photograph and video. */
export function SiteFooter({ columns }: { columns: Column[] }) {
  return (
    <footer className="site-footer border-t border-line bg-bg">
      <div className="frame grid grid-cols-2 gap-x-6 gap-y-10 py-12 md:grid-cols-12 md:gap-8 md:py-16">
        <div className="col-span-2 grid content-start gap-4 md:col-span-6 lg:col-span-5">
          <Logo />
          <p className="max-w-[46ch] text-[15px] leading-relaxed text-fg-2">
            Civiscope is an independent student project from Grenoble INP, Ensimag. It carries no endorsement from any
            government service or public institution.
          </p>
          <p className="max-w-[46ch] text-[15px] leading-relaxed text-fg-2">
            Demo cases use fictional websites, labelled as such on every page.
          </p>
        </div>
        <nav aria-label="Footer" className="contents">
          {columns.map((column, index) => (
            <div key={column.title} className="md:col-span-3 lg:col-span-2">
              <p className="label mb-4">{column.title}</p>
              <ul className="grid gap-1.5">
                {column.links.map((link) => (
                  <li key={link.href}><Link href={link.href} className={LINK}>{link.label}</Link></li>
                ))}
                {index === columns.length - 1 ? <li><WorkspaceFooterLink className={LINK} /></li> : null}
              </ul>
            </div>
          ))}
        </nav>
      </div>
      <div className="border-t border-line">
        <div className="frame grid gap-3 py-8 text-[13px] leading-relaxed text-fg-3 md:grid-cols-12 md:gap-8">
          <p className="md:col-span-6 lg:col-span-5">
            <span className="text-fg-2">Image credits.</span> Video: International Space Station (&ldquo;Ocean Moon Glint
            and City Night Lights&rdquo;, public domain), courtesy of the Earth Science and Remote Sensing Unit, NASA
            Johnson Space Center. Earth maps: NASA Earth Observatory. NASA does not endorse Civiscope.
          </p>
          <p className="md:col-span-6 lg:col-span-7">
            Photos from Unsplash: Bank Phrom, Spencer Liao, Taylor Vick, Scott Rodgerson, Ebru Doğan, T. Selin Erkan,
            Marc Wieland, Thomas Bormans. No photo shows the fictional events in the demo cases.
          </p>
        </div>
      </div>
    </footer>
  );
}
