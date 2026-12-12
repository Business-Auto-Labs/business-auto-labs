import Head from "next/head";
import { DashboardShell } from "../components/DashboardShell";
import { LeadQualificationWorkspace } from "../components/LeadQualificationWorkspace";

export default function QualificationPage() {
  return (
    <>
      <Head>
        <title>Lead qualification | Business Automation Labs CRM</title>
        <meta name="description" content="Review explainable lead priority scores and evidence." />
      </Head>
      <DashboardShell activePage="qualification">
        <LeadQualificationWorkspace />
      </DashboardShell>
    </>
  );
}