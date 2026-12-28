import argparse
import os
import sys
import json
import requests
from datetime import datetime

def main(year, quarter):
    # Recupera le variabili di ambiente
    api_url = os.getenv('API_URL')
    api_key = os.getenv('API_KEY')

    if not api_url or not api_key:
        print("⚠️  Error: API_URL and/or API_KEY not correctly configured")
        sys.exit(1)

    # build url
    endpoint = f"{api_url}/quarter/{quarter}?year={year}"
    headers = {
        'Ocp-Apim-Subscription-Key': api_key
    }

    try:
        # Emake the post
        response = requests.post(endpoint, headers=headers)

        print(f"ℹ️ POST {endpoint} -> {response.status_code}: {response.text[:500]}")

        # manage response payload
        success = response.status_code == 200
        if success:
            response_body = response.text[:2000]
            message = {
                "text": "✅ *DBI Observability - Send Quarter Data report*",
                "blocks": [
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"✅ *I dati del quarter {quarter} relativi all'anno {year} sono stati inviati con successo*\n*Risposta API:*\n```{response_body}```"
                        }
                    }
                ]
            }
        else:
            try:
                body = response.json()
                error_detail = body.get("details") or body.get("message") or response.text
            except ValueError:
                error_detail = response.text
            error_detail = str(error_detail)[:1500]

            message = {
                "text": "✅ *DBI Observability - Send Quarter Data report*",
                "blocks": [
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"❌ *Si sono verificati problemi durante l'invio dei dati del quarter {quarter} relativi all'anno {year}*\n*Status:* {response.status_code}\n*Dettaglio:*\n```{error_detail}```"
                        }
                    }
                ]
            }

        # write down the payload
        with open('payload.json', 'w', encoding='utf-8') as f:
            json.dump(message, f, ensure_ascii=False, indent=4)

        print("✅ Payload stored in 'payload.json'.")

        # expose the outcome to the workflow to choose the Slack channel
        github_output = os.getenv('GITHUB_OUTPUT')
        if github_output:
            with open(github_output, 'a', encoding='utf-8') as f:
                f.write(f"success={'true' if success else 'false'}\n")

    except Exception as e:
        print(f"❌ Error while invoking the API: {e}")
        sys.exit(1)

if __name__ == '__main__':
    
    print("ℹ️ Parsing arguments...")
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", default=str(datetime.now().year))
    parser.add_argument("--quarter", default="LAST")

    args = parser.parse_args()

    input_year = args.year
    input_quarter = args.quarter.upper()
    print(f"ℹ️ Input arguments: year[{input_year}] quarter[{input_quarter}]")
    
    if input_quarter not in ['Q1', 'Q2', 'Q3', 'Q4', 'LAST']:
        print("⚠️  Error: The parameter quarter must be one of 'Q1', 'Q2', 'Q3', 'Q4', 'LAST'")
        sys.exit(1)

    if input_year == "N/A":
        current_year = datetime.now().year
        input_year = str(current_year) 

    main(input_year, input_quarter)
    