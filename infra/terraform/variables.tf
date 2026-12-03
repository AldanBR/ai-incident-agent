variable "project" {
  description = "Name prefix for every resource."
  type        = string
  default     = "ai-incident-agent"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,30}$", var.project))
    error_message = "project must be 3-31 chars of lowercase letters, digits and dashes."
  }
}

variable "aws_region" {
  description = "AWS region for all resources."
  type        = string
  default     = "us-east-1"
}

variable "bedrock_model_id" {
  description = "Bedrock model (or inference profile) the agent Lambda may invoke. Scopes the IAM policy."
  type        = string
  default     = "anthropic.claude-opus-5-5"
}

variable "agent_max_steps" {
  description = "Upper bound on LLM turns per investigation."
  type        = number
  default     = 8

  validation {
    condition     = var.agent_max_steps >= 1 && var.agent_max_steps <= 20
    error_message = "agent_max_steps must be between 1 and 20."
  }
}
