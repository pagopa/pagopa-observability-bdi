# pagopa-observability-bdi

Collects the performance KPIs of the pagoPA platform (mainly the *Nodo dei Pagamenti*, NDP) and sends them quarterly to Banca d'Italia (BDI).

- [Purpose](#purpose)
- [Technical description](#technical-description)
- [Run locally](#run-locally)

---

## Purpose

Every quarter pagoPA must send to BDI a set of KPIs describing the performance of the platform. This project:

1. collects the data needed to compute each KPI from the relevant data sources;
2. computes the KPIs on a **monthly** basis and stores them;
3. aggregates the three months of the last quarter and publishes them to the Data Lake through an Azure Event Hub, which takes care of producing the `csv` delivered to BDI.

The `csv` produced for BDI has one row per month and must be named `ndp_din_<year>_<quarter>.csv` (e.g. `ndp_din_2025_q4.csv`):

```
year,month,perf-01,perf-02,perf-02e,perf-03,perf-04,perf-05,perf-06
2025,01,100.00,12122327,121491,125,285,1321,330
2025,02,100.00,12333321,101462,221,290,1525,470
2025,03,100.00,13124389,111434,180,271,1827,521
```

| KPI | Description | Source |
| --- | --- | --- |
| `PERF-01` | NDP availability (%) | Better Stack status page API |
| `PERF-02` | Total messages handled by the platform | Azure Data Explorer (`re.ReEvent`) |
| `PERF-02E` | Total messages in error handled by the platform | Azure Data Explorer (`re.ReEvent`) |
| `PERF-03` | Average response time of `sendPaymentOutcome` (ms) | Azure Application Insights |
| `PERF-04` | Average response time of `nodoInviaFlussoRendicontazione` (ms) | Azure Application Insights |
| `PERF-05` | Average response time of `nodoChiediElencoFlussiRendicontazione` (ms) | Azure Application Insights |
| `PERF-06` | Average response time of `nodoChiediFlussoRendicontazione` (ms) | Azure Application Insights |

Non-functional requirements: the system exposes no public service (it is made of scheduled batches), performance is not a priority, failed tasks must be recoverable, and adding a new KPI must require little effort.

---

## Technical description

The solution is an Azure Functions app (Java 17, Maven) made of two HTTP-triggered functions, invoked by two scheduled GitHub Actions.
The OpenAPI specification is in [`openapi/openapi.yaml`](openapi/openapi.yaml).

![Architecture diagram](docs/images/architecture.png)

Legend: grey arrows are the GitHub Actions invoking the functions, blue arrows are reads and red arrows are writes. `CollectPerfData` reads from Better Stack, `ReEvent` (Azure Data Explorer) and Application Insights and writes the monthly KPIs to the `BDI_PERF_KPI` table; `PerKpiAggregator` reads `BDI_PERF_KPI` and publishes the aggregated quarter to the `bdi-kpi-ingestion-dl` Event Hub.

### `CollectPerfData` — `POST /perf-data`

Computes the KPIs for a time interval and stores them in the Azure Data Explorer table `BDI_PERF_KPI`.

Query parameters (all optional): `startDate` / `endDate` (`yyyy-MM-dd HH:mm:ss`, default: previous month), `kpiId` (`PERF-01` … `PERF-06` or `ALL`, default `ALL`), `saveData` (`true`/`false`, whether to persist the result).

How each KPI is computed:
- **`PERF-01`**: Better Stack `GET /monitors/{id}/sla?from=&to=`, reading `data.attributes.availability`.
- **`PERF-02`**: count of `ReEvent` rows with `sottoTipoEvento == 'REQ'` and `categoriaEvento == 'INTERFACCIA'` in the interval.
- **`PERF-02E`**: count of `RESP` events of category `INTERFACCIA` whose decoded payload contains `faultCode`. The query is heavy, so the interval must be small (at most ~3 hours); the nightly job therefore runs it on the previous day and the results are accumulated.
- **`PERF-03` … `PERF-06`**: average `duration` of the `requests` of the APIM operation configured in `PERF-0X_OPERATION_NAME`, queried on Application Insights.

### `PerKpiAggregator` — `POST /quarter/{quarter}`

Reads from `BDI_PERF_KPI` the monthly KPIs of the requested quarter (`Q1`…`Q4`, or `LAST` for the quarter just ended, optional `year` query parameter), aggregates them and publishes to the Event Hub a message like:

```json
[
  { "create_date": "2025-03-14T16:11:15", "year": "2025", "quarter": "Q1", "month": "01",
    "PERF_01": "100.00", "PERF_02": "1429611", "PERF_02E": "1494",
    "PERF_03": "225", "PERF_04": "78", "PERF_05": "51", "PERF_06": "111449" }
]
```

(one element per month of the quarter). The response body contains the processed quarter and the published data.

### GitHub Actions and notifications

| Workflow | Schedule | Description |
| --- | --- | --- |
| [`Collect BDI KPI Data`](.github/workflows/collect_kpi_data.yml) | every night at 01:00 | calls `CollectPerfData` (via [`collect-perf-data.py`](python/collect-bdi-kpi/collect-perf-data.py)) for the previous day |
| [`Send Quarter KPI`](.github/workflows/send_quarter_kpi_data.yml) | 08:00 on day 5 of January, April, July, October (or manual) | calls `PerKpiAggregator` (via [`send-quarter-data.py`](python/collect-bdi-kpi/send-quarter-data.py)) for the last quarter |

`Send Quarter KPI` can also be started manually with `year` and `quarter` inputs. The Slack notification contains the HTTP status and the API response: errors go to the channel configured in `SLACK_WEBHOOK_URL_REPORT`, successful runs to the one in `SLACK_WEBHOOK_URL_REPORT_CONFIRM`. Both secrets are managed by Terraform in [`.identity`](.identity).

---

## Run locally

### Prerequisites

- JDK 17 and Maven
- [Azure Functions Core Tools](https://learn.microsoft.com/azure/azure-functions/functions-run-local) v4
- [Azurite](https://learn.microsoft.com/azure/storage/common/storage-use-azurite) (or any storage emulator) for `AzureWebJobsStorage`
- Network access and credentials for the external services (ADX, Application Insights, Key Vault, Event Hub, Better Stack). Without them the functions start but the KPI calls fail.
- Python 3.12 and `pip install -r python/collect-bdi-kpi/requirements.txt` to use the scripts

### 1. Configure `local.settings.json`

Create `local.settings.json` in the project root (it is git-ignored, **never commit it**) and fill in the values:

```json
{
  "IsEncrypted": false,
  "Values": {
    "AzureWebJobsStorage": "UseDevelopmentStorage=true",
    "FUNCTIONS_WORKER_RUNTIME": "java",
    "ENVIRONMENT": "local",

    "ADX_CLUSTER_URL": "https://<cluster>.<region>.kusto.windows.net",
    "ADX_DATABASE_NAME": "re",
    "ADX_SOURCE_TABLE": "ReEvent",
    "ADX_PERF_TABLE": "BDI_PERF_KPI",
    "AZURE_AD_TENANT_ID": "<tenant-id>",
    "AZURE_AD_CLIENT_ID": "<app-id with access to ADX>",
    "AZURE_AD_CLIENT_SECRET": "<client-secret>",
    "KEYVAULT_URI": "https://<key-vault>.vault.azure.net/",

    "BETTERSTACK_API_URL": "https://uptime.betterstack.com/api/v2/monitors/<monitor-id>/sla",
    "BETTERSTACK_API_KEY": "<better-stack-token>",

    "CLOUD_ROLE_NAME": "<apim cloud role name>",
    "APP_INSIGHTS_APP_ID": "<app-insights-app-id>",
    "APP_INSIGHTS_API_URL": "https://api.applicationinsights.io/v1/apps/<app-insights-app-id>/query",
    "AZURE_AD_AI_TENANT_ID": "<tenant-id>",
    "AZURE_AD_AI_CLIENT_ID": "<app-id with access to App Insights>",
    "AZURE_AD_AI_CLIENT_SECRET": "<client-secret>",
    "PERF-03_OPERATION_NAME": "<APIM operation name>",
    "PERF-04_OPERATION_NAME": "<APIM operation name>",
    "PERF-05_OPERATION_NAME": "<APIM operation name>",
    "PERF-06_OPERATION_NAME": "<APIM operation name>",

    "EVENT_HUB_NAMESPACE": "<namespace>.servicebus.windows.net",
    "EVENT_HUB_NAME": "<event-hub>",
    "EVENT_HUB_KEY_NAME": "<shared-access-policy-name>",
    "EVENT_HUB_KEY": "<shared-access-policy-key>"
  }
}
```

Secrets and values can be retrieved from the Key Vault of the target environment. Expired client secrets show up as `AADSTS7000222` errors in the function response: renew them on the Azure AD app registration.

> Point to a non-production Event Hub and use `saveData=false` while testing, to avoid polluting real data.

### 2. Start the functions

```sh
# terminal 1 - storage emulator
azurite --silent

# terminal 2 - functions host
mvn clean package
mvn azure-functions:run
```

The host listens on `http://localhost:7071`.

Alternatively, with Docker:

```sh
docker build -t pagopa-observability-bdi .
docker run -p 8999:80 pagopa-observability-bdi
```

(the container reads its configuration from environment variables, so pass them with `--env-file` / `-e`; in this case the base URL is `http://localhost:8999`).

### 3. Try it

```sh
# health check
curl http://localhost:7071/info

# compute (without saving) all the KPIs of one day
curl -X POST "http://localhost:7071/perf-data?kpiId=ALL&startDate=2025-01-01%2000:00:00&endDate=2025-01-01%2023:59:59&saveData=false"

# compute a single KPI
curl -X POST "http://localhost:7071/perf-data?kpiId=PERF-01&saveData=false"

# aggregate the last quarter and publish it to the Event Hub
curl -X POST "http://localhost:7071/quarter/LAST"
curl -X POST "http://localhost:7071/quarter/Q1?year=2025"
```

Locally the endpoints are anonymous; on the deployed environments the calls go through APIM and require the `Ocp-Apim-Subscription-Key` header.

To run the scripts used by the workflows against the local host:

```sh
cd python/collect-bdi-kpi
API_URL=http://localhost:7071 API_KEY=dummy python collect-perf-data.py --kpi_id ALL
API_URL=http://localhost:7071 API_KEY=dummy python send-quarter-data.py --year 2025 --quarter Q1
```

`send-quarter-data.py` writes the Slack message to `payload.json` in the current directory.

### Tests

```sh
mvn test
```

### Jackson dependencies

Jackson versions are managed together through `jackson-bom` in `pom.xml`,
including transitive modules used by the Azure SDK. Update the
`jackson.version` property rather than pinning individual Jackson dependencies:
mixing versions can cause runtime errors such as `NoSuchMethodError` when
parsing floating-point JSON values.

Run `mvn -Dtest=JacksonCompatibilityTest test` to check that parsing path.
After changing dependencies, stop the local Functions host, run
`mvn clean package`, then restart it with `mvn azure-functions:run` so no
outdated JARs remain in the packaged application.
 

