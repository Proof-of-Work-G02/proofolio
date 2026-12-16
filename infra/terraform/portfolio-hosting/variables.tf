variable "aws_region" {
  type        = string
  description = "AWS region for the published sites bucket. CloudFront uses ACM in us-east-1."
}

variable "name_prefix" {
  type        = string
  description = "Environment-specific name prefix for CloudFront resources."

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{0,31}$", var.name_prefix))
    error_message = "Use 1 to 32 lowercase letters, digits or hyphens, starting with a letter or digit."
  }
}

variable "bucket_name" {
  type        = string
  description = "Globally unique S3 bucket name for published portfolios."

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "Use 3 to 63 lowercase letters, digits or hyphens, with alphanumeric endpoints."
  }
}

variable "portfolio_domain" {
  type        = string
  description = "Bare DNS suffix for portfolio hosts, without a wildcard, scheme, port or trailing dot."

  validation {
    condition = (
      length(var.portfolio_domain) <= 189 &&
      can(regex("^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", var.portfolio_domain))
    )
    error_message = "Use a lowercase DNS suffix with at least two labels and room for a 63-character slug."
  }

  validation {
    condition     = var.certificate_arn != null || length(var.portfolio_domain) <= 62
    error_message = "Managed ACM certificates require a suffix of at most 62 characters so the wildcard fits the common name. For a longer suffix, supply an issued certificate with the wildcard in its SANs."
  }
}

variable "route53_zone_id" {
  type        = string
  description = "Existing public Route 53 hosted zone covering portfolio_domain. Null leaves DNS to its owner."
  default     = null
}

variable "certificate_arn" {
  type        = string
  description = "Optional issued ACM certificate ARN in us-east-1 covering *.portfolio_domain. Otherwise the stack requests and validates a certificate in the configured Route 53 zone."
  default     = null

  validation {
    condition = var.certificate_arn == null ? (
      var.route53_zone_id != null
    ) : can(regex("^arn:aws:acm:us-east-1:[0-9]{12}:certificate/[0-9a-f-]+$", var.certificate_arn))
    error_message = "Supply an issued us-east-1 ACM certificate ARN or configure route53_zone_id for managed DNS validation."
  }
}
