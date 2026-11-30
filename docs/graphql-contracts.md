# Strawberry GraphQL & DataLoader Contract (`Phase 5`)

Endpoint: `POST /graphql/` (requires `Authorization: Bearer <SimpleJWT access token>`)

## Authorization & Scoping Parity with REST
- Unauthenticated callers receive a GraphQL `PermissionError`.
- `COOP_MEMBER` and `REGIONAL_AUDITOR` are scoped strictly to their assigned `municipality_id`.
- `COOP_MEMBER` sees only their own `contributions` and receives empty lists for internal `inspections`, `anomalies`, and `agentExecutions`.
- `REGIONAL_AUDITOR` (within own municipality), `NATIONAL_ADMIN`, and `AGENT_SERVICE` can inspect `inspections`, `anomalies`, and `agentExecutions`.
- Request-scoped `BaladiyaDataLoaders` batch all nested levels to prevent N+1 SQL queries.

## Sample Nested Query (Full Chain)

```graphql
query MunicipalAuditChain {
  municipalities {
    id
    code
    name
    governorate
    budgetEnvelopes {
      fiscalYear
      totalAmountTnd
      remainingAmountTnd
    }
    fundingRounds {
      id
      title
      status
      matchingPoolTnd
      proposals {
        id
        title
        status
        qfAllocations {
          formulaVersion
          qfScore
          allocatedMatchingTnd
        }
        contributions {
          id
          contributionType
          amountTnd
          eligibilityStatus
        }
        project {
          id
          title
          status
          milestones {
            sequenceNumber
            title
            completionPercentage
            inspections {
              eventId
              withinWorksiteRadius
              reviewStatus
            }
            anomalies {
              anomalyType
              severity
              reviewStatus
            }
            tranche {
              amountTnd
              approvalStatus
              paymentStatus
              settlements {
                id
                status
                receipt {
                  transactionHash
                  blockNumber
                  confirmationStatus
                }
              }
            }
          }
          agentExecutions {
            threadId
            status
            approvalState
            steps {
              stepIndex
              nodeName
              toolOrSkillName
            }
          }
        }
      }
    }
  }
}
```

## Expected Response Shape

```json
{
  "data": {
    "municipalities": [
      {
        "id": "6f7b...",
        "code": "TN-TUN-01",
        "name": "Tunis",
        "governorate": "Tunis",
        "budgetEnvelopes": [
          { "fiscalYear": 2026, "totalAmountTnd": "100000.000", "remainingAmountTnd": "80000.000" }
        ],
        "fundingRounds": [
          {
            "id": "...",
            "title": "Tunis 2026 Round",
            "status": "OPEN",
            "matchingPoolTnd": "10000.000",
            "proposals": [
              {
                "id": "...",
                "title": "LED Streetlights",
                "status": "APPROVED",
                "qfAllocations": [
                  { "formulaVersion": "qf_standard_v1", "qfScore": "25.000000", "allocatedMatchingTnd": "4500.000" }
                ],
                "contributions": [
                  { "id": "...", "contributionType": "MONETARY_TND", "amountTnd": "25.000", "eligibilityStatus": "ELIGIBLE" }
                ],
                "project": {
                  "id": "...",
                  "title": "Tunis Solar Lighting",
                  "status": "ACTIVE",
                  "milestones": [
                    {
                      "sequenceNumber": 1,
                      "title": "Poles Installed",
                      "completionPercentage": 50,
                      "inspections": [{ "eventId": "...", "withinWorksiteRadius": true, "reviewStatus": "PENDING_REVIEW" }],
                      "anomalies": [{ "anomalyType": "GEO_DRIFT", "severity": "HIGH", "reviewStatus": "OPEN" }],
                      "tranche": {
                        "amountTnd": "5000.000",
                        "approvalStatus": "APPROVED",
                        "paymentStatus": "SETTLED",
                        "settlements": [
                          {
                            "id": "...",
                            "status": "SETTLEMENT_CONFIRMED",
                            "receipt": {
                              "transactionHash": "0x...",
                              "blockNumber": 1024,
                              "confirmationStatus": "CONFIRMED"
                            }
                          }
                        ]
                      }
                    }
                  ],
                  "agentExecutions": [
                    {
                      "threadId": "thread-tunis-1",
                      "status": "WAITING_HUMAN",
                      "approvalState": "PENDING_HUMAN",
                      "steps": [{ "stepIndex": 1, "nodeName": "anomaly_triage", "toolOrSkillName": "BaladiyaTreasuryMCP" }]
                    }
                  ]
                }
              }
            ]
          }
        ]
      }
    ]
  }
}
```
