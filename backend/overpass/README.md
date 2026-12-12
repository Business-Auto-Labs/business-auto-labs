# Local India OSM discovery service

The CRM uses a locally hosted Overpass instance for India searches. This avoids
depending on the shared public interpreter for every search. The service binds
to `127.0.0.1:12345` only and requires no API key or paid subscription.

## First-time setup on Windows

1. Install and start Docker Desktop with its Linux engine enabled.
2. From the CRM project root, run:

   ```powershell
   .\backend\overpass\start-india.ps1
   ```

The first run downloads the latest public India OpenStreetMap extract from
Geofabrik and builds the local Overpass database. The extract is about 1.7 GB
compressed; indexing and area generation can take several hours. Keep Docker
Desktop and this terminal running until the script reports that the service is
ready. The initialized database is stored in the Docker volume
`business-auto-labs-overpass-india-data`, outside Git.

Later runs start the existing local service. It applies Geofabrik's India
updates daily. To stop it:

```powershell
docker compose -f .\backend\overpass\compose.yaml stop
```

To start it again, rerun `start-india.ps1`.

The application endpoint is `http://127.0.0.1:12345/api/interpreter`; the CRM
allows HTTP only for loopback endpoints and still requires HTTPS for remote
Overpass endpoints. The service does not use Nominatim or collect OSM
contributor metadata. OSM data is provided under the Open Database License;
retain the CRM's OpenStreetMap attribution when displaying discovery results.

Locations can use multiple comma-separated Overpass area IDs. This is useful
when a city is split across administrative boundaries. For the current Mumbai
catalog entry, the verified areas are Mumbai Suburban District (`3607964375`)
and Mumbai City District (`3607964376`). The former `3607888990` value is a
route relation rather than a generated area, so it returns no businesses.

This local setup is initially scoped to India. Additional countries can be
added later by importing their own regional extracts and assigning a local
endpoint/data profile per country.
