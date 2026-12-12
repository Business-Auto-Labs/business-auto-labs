import Head from "next/head";
import { ConfigurationWorkspace } from "../components/ConfigurationWorkspace";
import { DashboardShell } from "../components/DashboardShell";

export default function ConfigurationPage() {
  return (
    <>
      <Head>
        <title>Search configuration | Business Automation Labs CRM</title>
        <meta name="description" content="Configure niches, countries, regions, cities, and reusable workspace search settings." />
      </Head>
      <DashboardShell activePage="configuration">
        <ConfigurationWorkspace />
      </DashboardShell>
    </>
  );
}