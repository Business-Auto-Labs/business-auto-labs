import Head from "next/head";
import { DashboardShell } from "../components/DashboardShell";
import { SalesCRMWorkspace } from "../components/SalesCRMWorkspace";

export default function SalesPage() {
  return (
    <>
      <Head>
        <title>Sales CRM | Business Automation Labs</title>
        <meta name="description" content="Manage lead status, team assignments, follow-ups, and sales activity." />
      </Head>
      <DashboardShell activePage="sales">
        <SalesCRMWorkspace />
      </DashboardShell>
    </>
  );
}
