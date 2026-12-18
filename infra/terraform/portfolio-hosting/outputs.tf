output "published_bucket_name" {
  description = "Value for the Website Service's S3_BUCKET_PUBLISHED_WEBSITES."
  value       = aws_s3_bucket.portfolio.id
}

output "published_object_arn" {
  description = "Resource for the Website Service task role's s3:PutObject and s3:DeleteObject permissions. It also needs s3:ListBucket on the bucket ARN."
  value       = "${aws_s3_bucket.portfolio.arn}/*/*"
}

output "public_site_domain" {
  description = "Value for the Website Service's PUBLIC_SITE_DOMAIN."
  value       = var.portfolio_domain
}

output "distribution_id" {
  description = "CloudFront distribution ID for sandbox verification and monitoring."
  value       = aws_cloudfront_distribution.portfolio.id
}

output "distribution_domain" {
  description = "CloudFront DNS target for the wildcard record when DNS is managed externally."
  value       = aws_cloudfront_distribution.portfolio.domain_name
}

output "certificate_arn" {
  description = "ACM certificate that CloudFront uses for the wildcard alias."
  value       = local.certificate_arn
}
