# Planned modules (see docs/roadmap.md, phase 2):
#
#   module "observability_host" - EC2 (private subnet, SSM only, no SSH) running the compose stack
#   module "alert_pipeline"     - SNS topic -> SQS queue (+ DLQ, redrive) -> Lambda event source mapping
#   module "agent_lambda"       - container-image Lambda running incident_agent.lambda_handler
#   module "state"              - DynamoDB table: idempotency (conditional put on fingerprint) + cooldowns
#   module "secrets"            - Secrets Manager: Discord webhook, API keys
#   module "iam"                - least privilege: bedrock:InvokeModel on var.bedrock_model_id only,
#                                 sqs:ReceiveMessage on the queue, ssm:SendCommand on tagged documents
