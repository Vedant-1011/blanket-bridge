# MissionWarmth

Gets donated blankets and warm clothes to the shelters that need them most tonight.

| Role | What they do |
|---|---|
| Donor | Registers blankets and clothes |
| Shelter | Requests items |
| Volunteer | Accepts, completes or cancels deliveries |
| Admin | Sees all donations, requests and deliveries |

Requests are ranked by **urgency = unclaimed items x coldness**, where coldness is how far
tonight's forecast low is below 20 C (Open-Meteo). Two volunteers cannot claim the same
items: the claim is a single DynamoDB transaction with conditions.

## Run on your laptop (Python 3.10+, nothing to install)

    python local_server.py          # use python3 on Mac or Linux

Open http://localhost:8000. The admin key is `local-admin`.

Run the tests with `python -m unittest discover tests`.

## Deploy to AWS

Use AWS CloudShell (in the AWS console), which already has the SAM CLI and git. Clone your
repo there, then:

    sam deploy --guided

No `sam build` step is needed, because the function has no extra libraries.

In the questions, choose a stack name (e.g. `blanket-bridge`), region `ap-south-1`, and a long
admin key. Say yes to creating IAM roles, and yes when asked whether the function may be
without authorization.

1. Paste the `ApiUrl` output into `AWS_API` in `frontend/config.js`.
2. In the Amplify console choose "Deploy without Git" and upload a zip of the **contents**
   of the `frontend` folder.

## Where AWS fits

Amplify (website), API Gateway HTTP API, Lambda (Python), DynamoDB, all defined with AWS SAM.

## Limits of this version

There is no login. Anyone can register, request or accept a delivery, and accepting shows the
phone numbers and addresses. **Use made-up data only.** Real use needs sign-in (for example
Amazon Cognito) and checking of shelters and volunteers.

## AI tools used

Claude (Anthropic) wrote the first version of the code. Add any other tools you use, and
describe what your team changed.
