# JCC Data Ingestion
A collection of scripts to index data from multiple sources into the JCC RDS database

## Requirements

1. This script is configured to run on a macOS or linux system

2. [Geckodriver](https://github.com/mozilla/geckodriver/releases) (version >=0.34.0). Once downloaded, place the executable in `data_ingestion/utils/scrapers/driver`.<br>

3. [Java](https://www.oracle.com/java/technologies/javase/jdk16-archive-downloads.html) (version=16)<br>

4. [tesseract](https://www.oracle.com/java/technologies/javase/jdk16-archive-downloads.html) (version=5.3.4)

5. Obtain the static Excel workbooks described in the `Data Sources` table below from Alison Cunningham and place these within the `documents` folder of the repository.<br>

Your `.env` file should contain the below: 

```
NASA_API (str)
RDS_USER (str)
RDS_PWD (str)
RDS_HOST (str)
RDS_PORT (int)
RDS_DB (str)
GET_FUNDED_USERNAME (str)
GET_FUNDED_PASSWORD (str)
IKG_USERNAME (str)
IKG_PWD (str)
AZURE_CLIENT_ID (str)
AZURE_TENANT_ID (str)
AZURE_CLIENT_SECRET (str)
API_ENDPOINT (str)
APIM_SUBSCRIPTION_KEY (str)
API_VERSION (str)
DEPLOYMENT_ID (str)
EMBEDDING_DEPLOYMENT_ID (str)
OPENAI_TOKEN_LIMIT (int)
MAPPING_ITERATION (str)
RESET_DEV (str)
TAG (str)
UPDATE (str)
FULL_UPDATE (str)
```

Follow the instructions [here](https://api.nasa.gov/) to generate a `NASA_API` token.<br>
Obtain RDS DB, GetFunded, IKG, and AZURE credentials from Alison Cunningham.<br>

The `TAG` switch may be set to either `DEV` or `PROD`; `RESET_DEV`, `UPDATE`, and `FULL_UPDATE` may be set to either `YES` or `NO`. The action correlated with each switch is described below.<br>
<br>

| TAG | ACTION |
| ------ | ------|
| DEV | If `RESET_DEV` is set to `YES`, all tables in the DEV database will first be truncated and populated with data copied from the corresponding PROD tables. DEV tables will then be updated according to `UPDATE` / `FULL_UPDATE` switches, described below. |
| PROD | All tables in the PROD database will be updated according to `UPDATE` / `FULL_UPDATE` switches, described below. |<br>
<br>

If `UPDATE` is set to `YES`, the the script will process all data  (`FULL_UPDATE` = `YES`) or data that does not yet exist in database (`FULL_UPDATE` = `NO`). If `UPDATE` is set to `NO`, the script will only process data that already exists in the database.
<br>

## Data Sources 
| SOURCE | LOCATION | POC |
| ------ | ------ | ------ |
| PABP (GetFunded) | [GetFunded API](https://foundry-ap.jpl.nasa.gov:8443/api/proposal/corecomp_list). | Ed Silber (319C) |
| TECHPORT | [Techport API](http://techport.nasa.gov/xml-api). | https://techport.nasa.gov/contact |
| RTD | RTD APIs - [ISC](https://soasw-dev.jpl.nasa.gov/imrportal/iscawards_v1), [Topical](https://soasw-dev.jpl.nasa.gov/imrportal/topicsawards_v1), [SI](https://soasw-dev.jpl.nasa.gov/imrportal/siawards_v1) | Lori Williams (172A) |
| SURP | [SURP API](https://soasw.jpl.nasa.gov:443/imrportal/surpawards_v1) | Lori Williams (172A) |
| JROC | [JROC API](https://soasw-dev.jpl.nasa.gov/imrportal/jrocawards_v1) | Lori Williams (172A) |
| PDRDF | [PDRDF API](https://soasw-dev.jpl.nasa.gov/imrportal/pdrdfawards_v1) | Lori Williams (172A) |
| CAP | [CAP API](https://soasw.jpl.nasa.gov:443/imrportal/capawards_v1) | Lori Williams (172A) |
| CIF | Excel workbook | Susan Jones (3000) |
| NSPO | Excel workbook | Susan Jones (3000) |
| Technology Projects | Excel workbook | Susan Jones (3000) |
| Reimbursable Watchlist | Excel workbook | Distrubuted weekly by 252F |
| CMS Suite | CMS APIs - [CMS Tasks](https://soasw-int.jpl.nasa.gov/ebis/cms/deliverableInfo?Contract=80NM0018D0004), [Deliverable Attachments](https://soasw-int.jpl.nasa.gov/ebis/cms/deliverableAttachment?attachmentID=), [Task Plan Attachments](https://soasw-int.jpl.nasa.gov/ebis/cms/taskPlanAttachment) | Merci Magallanes (2220)
| Web of Science | Web of Science Scraper | logic based on this [repo](https://github.jpl.nasa.gov/aflesch/wos-scraper/) |

