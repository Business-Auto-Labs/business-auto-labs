import Head from "next/head";
import { DiscoveryWorkspace } from "../components/DiscoveryWorkspace";

export default function DiscoveryPage() {
  return (
    <>
      <Head>
        <title>Business discovery | Business Automation Labs CRM</title>
        <meta name="description" content="Discover businesses through OpenStreetMap or import a CSV into the local CRM." />
      </Head>
      <DiscoveryWorkspace />
    </>
  );
}
