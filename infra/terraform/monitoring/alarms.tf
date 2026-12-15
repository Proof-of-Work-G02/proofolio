# CloudWatch alarms for Proofolio queues (BE-23). Stub for KAN-10: not applied
# anywhere yet. The queues themselves are created by KAN-10; pass their names in.
#
# Docs: Failure Handling Design §5 and §9, SQS Event Contracts §2 ("Each DLQ has a
# CloudWatch alarm on ApproximateNumberOfMessagesVisible > 0").
#
# Application alarms (outbox backlog, watchdog timeouts) use the services'
# Prometheus metrics and live in infra/monitoring/alerts.yml.

variable "environment" {
  type        = string
  description = "dev or prod; part of every alarm name."
}

variable "dlq_names" {
  type        = list(string)
  description = "The six dead-letter queues."
  default = [
    "cv-extraction-dlq",
    "github-analysis-dlq",
    "linkedin-extraction-dlq",
    "website-generation-dlq",
    "website-publishing-dlq",
    "processing-results-dlq",
  ]
}

variable "processing_results_queue_name" {
  type    = string
  default = "processing-results"
}

variable "processing_results_max_age_seconds" {
  type        = number
  description = "Proposed: Core reads processing-results continuously, so 5 minutes means it is stuck."
  default     = 300
}

variable "alarm_topic_arn" {
  type        = string
  description = "SNS topic that receives alarm and OK notifications."
}

resource "aws_cloudwatch_metric_alarm" "dlq_not_empty" {
  for_each = toset(var.dlq_names)

  alarm_name          = "proofolio-${var.environment}-${each.key}-not-empty"
  alarm_description   = "A message reached ${each.key}. The Core DLQ listener marks the job failed; find it by jobId in the dlq.message log."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = each.key }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alarm_topic_arn]
  ok_actions          = [var.alarm_topic_arn]
}

resource "aws_cloudwatch_metric_alarm" "processing_results_age" {
  alarm_name          = "proofolio-${var.environment}-processing-results-age"
  alarm_description   = "Core is not consuming processing-results."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  dimensions          = { QueueName = var.processing_results_queue_name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.processing_results_max_age_seconds
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alarm_topic_arn]
  ok_actions          = [var.alarm_topic_arn]
}
