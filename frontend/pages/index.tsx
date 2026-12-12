import Head from "next/head";
import { DashboardShell } from "../components/DashboardShell";

const workflow = [
  {
    href: "/configuration",
    title: "1. Configure your target",
    description: "Choose a country, region, city, niche, and the search terms your team wants to use.",
  },
  {
    href: "/discovery",
    title: "2. Discover businesses",
    description: "Run a bounded OpenStreetMap search or import a business list you already have.",
  },
  {
    href: "/qualification",
    title: "3. Review lead priority",
    description: "Compare explainable 1–10 scores and record evidence gathered from public sources.",
  },
  {
    href: "/sales",
    title: "4. Manage outreach",
    description: "Filter the lead list, track sales activity, assign follow-ups, and export CSVs.",
  },
];

export default function HomePage() {
  return (
    <>
      <Head>
        <title>Overview | Business Automation Labs CRM</title>
        <meta name="description" content="Start and manage the Business Automation Labs CRM lead workflow." />
      </Head>

      <DashboardShell activePage="overview">
        <section aria-labelledby="overview-title">
          <p className="text-sm font-semibold text-brand-primary">Workspace</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl" id="overview-title">
            CRM workspace overview
          </h1>
          <p className="mt-3 max-w-3xl text-base leading-7 text-slate-600">
            Move from target setup to a prioritized, exportable lead list using the tools in this workspace.
          </p>
        </section>

        <section aria-labelledby="workflow-title" className="mt-8 sm:mt-10">
          <div className="mb-4">
            <h2 className="text-lg font-semibold text-slate-950" id="workflow-title">Lead workflow</h2>
            <p className="mt-1 text-sm text-slate-600">Open the step you want to work on.</p>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            {workflow.map((step) => (
              <a
                className="group rounded-2xl border border-slate-200 bg-white p-5 transition-colors hover:border-blue-300 hover:bg-blue-50/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 sm:p-6"
                href={step.href}
                key={step.href}
              >
                <h3 className="text-base font-semibold text-slate-950 group-hover:text-blue-800">{step.title}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-600">{step.description}</p>
                <span aria-hidden="true" className="mt-4 inline-block text-sm font-semibold text-brand-primary">Open section →</span>
              </a>
            ))}
          </div>
        </section>

        <section aria-labelledby="health-shortcut-title" className="mt-6 rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-base font-semibold text-slate-950" id="health-shortcut-title">Application status</h2>
              <p className="mt-1 text-sm text-slate-600">Check whether the local frontend and backend are available.</p>
            </div>
            <a className="inline-flex min-h-11 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2" href="/system-health">
              Open system health
            </a>
          </div>
        </section>
      </DashboardShell>
    </>
  );
}